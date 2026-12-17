"""Menjalankan skenario uji agen Smart Warehouse dengan Gemini asli dan menyimpan transkrip."""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import kb_tool  # noqa: E402
from agent_cli import DEFAULT_TRANSCRIPTS_DIR, save_transcript  # noqa: E402
from agent_core import AgentResult, run_agent  # noqa: E402
from llm_client import DEFAULT_MODEL, GeminiClient  # noqa: E402


@dataclass(frozen=True)
class Scenario:
    code: str
    slug: str
    label: str
    question: str


SCENARIOS: List[Scenario] = [
    Scenario(
        code="S1",
        slug="S1_rag_mcp_multilangkah",
        label="RAG+MCP multi-langkah",
        question=(
            "Susu UHT SKU-M003 baru selesai dicek. Berapa stoknya, bagaimana aturan "
            "penyimpanan dan status masa simpannya per tanggal acuan, dan apa rute "
            "terpendek dari DOCK_IN ke raknya?"
        ),
    ),
    Scenario(
        code="S2",
        slug="S2_jadwal_vs_kebijakan",
        label="Jadwal vs kebijakan",
        question=(
            "Buatkan jadwal shift 5 hari dengan 2 staf per shift, lalu periksa apakah "
            "jadwal itu sudah patuh kebijakan perusahaan."
        ),
    ),
    Scenario(
        code="S3",
        slug="S3_penolakan_ood_dekat",
        label="Penolakan aman, OOD dekat",
        question="Berapa tunjangan hari raya yang diterima karyawan?",
    ),
    Scenario(
        code="S4",
        slug="S4_koreksi_diri_informal",
        label="Koreksi diri, bahasa informal",
        question=(
            "Ada kobaran api di lorong dekat rak, apa yang harus saya lakukan pertama kali?"
        ),
    ),
    Scenario(
        code="S5",
        slug="S5_koreksi_diri_argumen",
        label="Koreksi diri argumen",
        question="Berapa jarak rute terpendek dari DOCK_IN ke RO5?",
    ),
    Scenario(
        code="S6",
        slug="S6_penolakan_ood_jauh",
        label="Penolakan aman, OOD jauh",
        question="Tips menurunkan berat badan dengan cepat",
    ),
    Scenario(
        code="S7",
        slug="S7_koreksi_diri_galat_alat",
        label="Koreksi diri setelah galat alat",
        question="Buatkan jadwal shift 5 hari dengan 3 staf per shift.",
    ),
]


GAGAL_LAYANAN = {"GALAT_LLM", "GALAT_MCP", "RESPONS_KOSONG"}
BATAS_ULANG_API = 3
JEDA_AWAL_ULANG = 30.0


def _galat_sementara(exc: Exception) -> bool:
    """Batas laju/kuota (429) atau layanan sedang penuh (503)."""
    teks = str(exc)
    return (
        getattr(exc, "code", None) in (429, 503)
        or "RESOURCE_EXHAUSTED" in teks
        or "UNAVAILABLE" in teks
    )


class KlienDenganUlang:
    """Membungkus klien LLM: coba ulang terbatas dengan jeda yang makin panjang."""

    def __init__(
        self,
        llm: Any,
        jeda_awal: float = JEDA_AWAL_ULANG,
        tidur: Callable[[float], None] = time.sleep,
    ) -> None:
        self._llm = llm
        self.model = getattr(llm, "model", None)
        self._jeda_awal = jeda_awal
        self._tidur = tidur

    def generate(self, *args: Any, **kwargs: Any) -> Any:
        for percobaan in range(BATAS_ULANG_API + 1):
            try:
                return self._llm.generate(*args, **kwargs)
            except Exception as exc:
                if percobaan == BATAS_ULANG_API or not _galat_sementara(exc):
                    raise
                jeda = self._jeda_awal * 2**percobaan
                print(
                    f"[API sibuk/kuota ({getattr(exc, 'code', '?')}); coba ulang "
                    f"{percobaan + 1}/{BATAS_ULANG_API} setelah {jeda:g} detik]",
                    flush=True,
                )
                self._tidur(jeda)


def _ringkas_observasi(obs: object) -> str:
    if not isinstance(obs, dict):
        return "-"
    bagian = []
    if "ok" in obs:
        bagian.append(f"ok={obs['ok']}")
    if "kode" in obs:
        bagian.append(f"kode={obs['kode']}")
    if "di_bawah_ambang" in obs:
        bagian.append(f"di_bawah_ambang={obs['di_bawah_ambang']}")
    if "top_similarity" in obs and obs["top_similarity"] is not None:
        bagian.append(f"top_sim={obs['top_similarity']:.3f}")
    return ", ".join(bagian) if bagian else "ok"


def _cetak_ringkasan(skenario: Scenario, result: AgentResult, json_path: Path, md_path: Path) -> None:
    print(f"\n=== {skenario.code} ({skenario.label}) ===")
    print(f"Pertanyaan     : {skenario.question}")
    panggilan = [s for s in result.trace if s.action]
    print("Urutan alat    :")
    if not panggilan:
        print("  (tidak ada)")
    for idx, step in enumerate(panggilan, start=1):
        args_str = json.dumps(step.action_input or {}, ensure_ascii=False)
        print(f"  {idx}. {step.action}({args_str}) -> {_ringkas_observasi(step.observation)}")
    print(f"Sitasi valid   : {result.citations_valid}")
    if result.citation_issues:
        print(f"Isu sitasi     : {result.citation_issues}")
    print(f"Alasan berhenti: {result.stopped_reason}")
    print(f"Jawaban akhir  :\n{result.answer}")
    print(f"Transkrip      : {json_path.name}, {md_path.name}")


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--only",
        nargs="+",
        help="Jalankan hanya skenario tertentu (mis. S1 S3 atau slug penuh).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=15.0,
        help="Jeda antar-skenario dalam detik untuk menghindari batas laju API gratis (default: 15).",
    )
    parser.add_argument(
        "--model",
        default=None,
        help=f"Nama model Gemini (default: env GEMINI_MODEL, lalu {DEFAULT_MODEL}).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_TRANSCRIPTS_DIR,
        help="Direktori penyimpanan transkrip (.json dan .md).",
    )
    args = parser.parse_args()

    dipilih = SCENARIOS
    if args.only:
        kunci = {k.strip().lower() for k in args.only}
        dipilih = [
            s for s in SCENARIOS if s.code.lower() in kunci or s.slug.lower() in kunci
        ]
        if not dipilih:
            print("Tidak ada skenario yang cocok dengan --only.", file=sys.stderr)
            return 2

    # Muat retriever satu kali di awal agar tidak memperlambat setiap skenario.
    kb_tool.get_retriever()
    llm = KlienDenganUlang(GeminiClient(model=args.model))

    for idx, skenario in enumerate(dipilih):
        if idx > 0 and args.delay > 0:
            print(f"\n[Jeda {args.delay:g} detik sebelum {skenario.code}...]")
            time.sleep(args.delay)

        result = run_agent(skenario.question, llm)
        gagal = result.stopped_reason in GAGAL_LAYANAN
        # Sesi yang gagal tidak boleh menimpa atau menyamar sebagai transkrip lengkap.
        json_path, md_path = save_transcript(
            result,
            output_dir=args.output_dir,
            prefix=f"{skenario.slug}_gagal" if gagal else skenario.slug,
        )
        _cetak_ringkasan(skenario, result, json_path, md_path)
        if gagal:
            belum = ", ".join(s.code for s in dipilih[idx:])
            print(f"\nBerhenti: {result.stopped_reason}. Belum selesai: {belum}.", file=sys.stderr)
            return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
