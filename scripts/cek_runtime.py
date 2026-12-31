"""Uji kinerja lokal AgentRuntime TANPA Gemini: server MCP stdio dan ChromaDB sungguhan, mode demo.

    uv run python scripts/cek_runtime.py [--putaran 2]

Mencetak durasi tiap tahap startup dan durasi setiap pertanyaan (total serta per alat), untuk
bagian stabilitas pada laporan. Tidak memanggil API apa pun dan tidak menyimpan transkrip.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agent_runtime import AgentRuntime  # noqa: E402

PERTANYAAN = [
    "Berapa stok SKU-M003?",
    "Berapa jarak rute dari DOCK_IN ke R15?",
    "Apa aturan suhu penyimpanan di rantai dingin?",
]


def main() -> int:
    for aliran in (sys.stdout, sys.stderr):
        if hasattr(aliran, "reconfigure"):
            aliran.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--putaran", type=int, default=1, help="berapa kali daftar pertanyaan diulang (default 1)")
    args = parser.parse_args()

    runtime = AgentRuntime(mode="demo")
    mulai = time.perf_counter()
    status = runtime.start()
    print("== Startup ==")
    for tahap, ms in status["startup_ms"].items():
        print(f"  {tahap:<18}{ms:>7} ms")
    print(f"  (diukur dari luar: {round((time.perf_counter() - mulai) * 1000)} ms)")
    print(f"  MCP: {status['mcp']['status']} ({status['mcp']['count']} alat) | "
          f"KB: {status['kb']['status']} ({status['kb']['jumlah_dokumen']} dokumen, "
          f"{status['kb']['jumlah_chunk']} chunk, {status['kb']['model_embedding']}) | "
          f"LLM: {status['llm']['mode']}")

    try:
        for putaran in range(1, args.putaran + 1):
            print(f"\n== Pertanyaan (putaran {putaran}) ==")
            for no, pertanyaan in enumerate(PERTANYAAN, start=1):
                awal = time.perf_counter()
                hasil = runtime.ask(pertanyaan)
                luar = round((time.perf_counter() - awal) * 1000)
                alat = ", ".join(f"{s.action} {s.durasi_ms} ms" for s in hasil.trace if s.action) or "-"
                print(f"  {no}. {pertanyaan}")
                print(f"     total {hasil.durasi_ms} ms (diukur dari luar {luar} ms) | berhenti: {hasil.stopped_reason} "
                      f"| sitasi valid: {hasil.citations_valid}")
                print(f"     alat: {alat}")
                print(f"     jawaban: {hasil.answer.splitlines()[0][:150]}")
        print("\n== Statistik alat ==")
        for nama, s in runtime.status()["alat"].items():
            if s["dipanggil"]:
                print(f"  {nama:<14} dipanggil {s['dipanggil']}  gagal {s['gagal']}  "
                      f"terakhir {s['durasi_terakhir_ms']} ms  rata-rata {s['rata2_ms']} ms")
    finally:
        runtime.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
