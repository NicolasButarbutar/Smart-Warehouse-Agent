"""CLI REPL dan mode satu pertanyaan untuk agen Smart Warehouse + penyimpan transkrip."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

from agent_core import AgentResult, run_agent
from llm_client import GeminiClient
from observabilitas import JejakLog

DEFAULT_TRANSCRIPTS_DIR = (
    Path(__file__).resolve().parent.parent / "results" / "transcripts"
)


def _truncate(text: str, max_chars: int = 400) -> str:
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + f"... [dipotong, total {len(text)} karakter]"


def format_transcript_md(result: AgentResult, max_obs_chars: int = 400) -> str:
    """Memformat AgentResult menjadi Markdown yang rapi untuk laporan."""
    lines = [
        "# Transkrip Agen Smart Warehouse",
        "",
        f"- **Waktu**: {result.timestamp}",
        f"- **Model**: {result.model or '-'}",
        *([f"- **Durasi total**: {result.durasi_ms} ms"] if result.durasi_ms is not None else []),
        f"- **Status Berhenti**: `{result.stopped_reason}`",
        f"- **Validasi Sitasi**: {'Lolos' if result.citations_valid else 'Gagal'}",
        "",
        "## Pertanyaan",
        "",
        result.question,
        "",
        "## Langkah Penalaran",
        "",
    ]
    for step in result.trace:
        lines.append(f"### Langkah {step.step}")
        if step.thought:
            lines.append(f"- **Thought**: {step.thought}")
        if step.action:
            args_str = json.dumps(step.action_input or {}, ensure_ascii=False)
            lines.append(f"- **Action**: `{step.action}({args_str})`")
            if step.durasi_ms is not None:
                lines.append(f"- **Durasi**: {step.durasi_ms} ms")
        if step.observation is not None:
            obs_str = (
                json.dumps(step.observation, ensure_ascii=False)
                if not isinstance(step.observation, str)
                else step.observation
            )
            lines.append(f"- **Observation**: {_truncate(obs_str, max_obs_chars)}")
        lines.append("")

    lines.extend(["## Jawaban Akhir", "", result.answer, ""])
    if result.citation_issues:
        lines.append("### Catatan Validasi Sitasi")
        for issue in result.citation_issues:
            lines.append(f"- {issue}")
        lines.append("")

    tools_summary = ", ".join(f"`{t}`" for t in result.tools_used) if result.tools_used else "_tidak ada_"
    lines.extend(["## Ringkasan Alat yang Dipakai", "", tools_summary, ""])
    return "\n".join(lines)


def save_transcript(
    result: AgentResult,
    output_dir: Path = DEFAULT_TRANSCRIPTS_DIR,
    prefix: Optional[str] = None,
) -> Tuple[Path, Path]:
    """Menyimpan transkrip ke berkas .json (utuh) dan .md (ringkas)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = prefix or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    json_path = output_dir / f"{stamp}.json"
    md_path = output_dir / f"{stamp}.md"

    json_path.write_text(
        json.dumps(result.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(format_transcript_md(result), encoding="utf-8")
    return json_path, md_path


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?", help="Pertanyaan tunggal untuk agen")
    parser.add_argument(
        "--transcripts-dir",
        type=Path,
        default=DEFAULT_TRANSCRIPTS_DIR,
        help="Direktori penyimpanan transkrip (.json dan .md)",
    )
    args = parser.parse_args()

    llm = GeminiClient()
    jejak, sesi = JejakLog(), uuid.uuid4().hex[:12]  # log JSON per kejadian di results/logs/

    if args.question:
        result = run_agent(args.question, llm, jejak_log=jejak, sesi_id=sesi)
        json_path, md_path = save_transcript(result, args.transcripts_dir)
        print(result.answer)
        print(f"\n[Transkrip disimpan: {md_path} & {json_path}]")
        return 0

    print("Smart Warehouse Agent REPL (ketik 'exit' atau 'quit' untuk keluar)")
    while True:
        try:
            q = input("\nAnda> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not q or q.lower() in {"exit", "quit", "keluar"}:
            break
        result = run_agent(q, llm, jejak_log=jejak, sesi_id=sesi)
        json_path, md_path = save_transcript(result, args.transcripts_dir)
        print(f"\nAgen> {result.answer}")
        print(f"[Transkrip: {md_path.name}]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
