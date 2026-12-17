"""Uji asap Gemini ASLI lewat AgentRuntime: satu pertanyaan, streaming, thought_signature, dan alat.

    uv run python scripts/asap_gemini.py ["pertanyaan"]

PERHATIAN: memakai kuota API (sekitar 3-5 permintaan untuk pertanyaan bawaan; paket gratis sekitar 20
per hari). Tidak mengulang otomatis bila gagal (mis. 429) dan tidak menyimpan transkrip. Butuh
GEMINI_API_KEY di environment atau .env. Memuat basis pengetahuan dapat memakan beberapa menit.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import agent_core  # noqa: E402
import agent_runtime  # noqa: E402

PERTANYAAN = "Berapa stok SKU-M003 dan bagaimana aturan penyimpanannya di ruang dingin?"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    pertanyaan = sys.argv[1] if len(sys.argv) > 1 else PERTANYAAN
    runtime = agent_runtime.AgentRuntime(mode="gemini")
    status = runtime.start()
    print("STATUS:", json.dumps({k: status[k] for k in ("llm", "kb", "startup_ms")}, ensure_ascii=False, default=str), flush=True)
    if status["llm"]["mode"] != "gemini":
        print("Dibatalkan: kunci API tidak tersedia (mode demo).")
        runtime.shutdown()
        return 2

    llm = runtime._llm_default
    asli = llm._client.models.generate_content_stream
    permintaan = []

    def hitung(**kw):  # menghitung permintaan nyata ke API, memeriksa tanda tangan pemikiran, dan mengukur waktu
        bagian_model = [p for c in kw["contents"] if c.role == "model" for p in c.parts]
        catatan = {"contents": len(kw["contents"]), "function_call": sum(1 for p in bagian_model if p.function_call),
                   "thought_signature": sum(1 for p in bagian_model if p.thought_signature),
                   "mulai_ms": round((time.perf_counter() - mulai) * 1000), "chunk_pertama_ms": None, "hasil": "?"}
        permintaan.append(catatan)
        awal = time.perf_counter()

        def amati(aliran):
            try:
                for potongan in aliran:
                    if catatan["chunk_pertama_ms"] is None:
                        catatan["chunk_pertama_ms"] = round((time.perf_counter() - awal) * 1000)
                    yield potongan
                catatan["hasil"] = "berhasil"
            except BaseException as exc:  # dicatat lalu dilempar ulang agar perilaku klien tidak berubah
                catatan["hasil"] = f"GAGAL {type(exc).__name__} {getattr(exc, 'code', '')}".strip()
                raise
            finally:
                catatan["selesai_ms"] = round((time.perf_counter() - awal) * 1000)
                getattr(aliran, "close", lambda: None)()

        return amati(asli(**kw))

    llm._client.models.generate_content_stream = hitung
    peristiwa = []
    mulai = time.perf_counter()  # semua waktu relatif terhadap awal ask()
    hasil = runtime.ask(pertanyaan, on_event=lambda e: peristiwa.append((round((time.perf_counter() - mulai) * 1000), e)))
    urut = []
    for _, e in peristiwa:
        jenis = e["type"] + (f"({e['action']})" if e["type"] in ("tool_start", "tool_end") else "")
        if urut and urut[-1][0] == jenis:
            urut[-1][1] += 1
        else:
            urut.append([jenis, 1])
    delta = [t for t, e in peristiwa if e["type"] == "answer_delta"]
    print("\nURUTAN EVENT:", " -> ".join(j if n == 1 else f"{j} x{n}" for j, n in urut))
    print("LINI MASA EVENT:")
    for t_ms, e in peristiwa:
        if e["type"] != "answer_delta":
            print(f"  {t_ms:6d} ms | {e['type']}" + (f" ({e['action']})" if e.get("action") else ""))
    print(f"PERMINTAAN KE API: {len(permintaan)}")
    for i, r in enumerate(permintaan, 1):
        print(f"  #{i}: mulai +{r['mulai_ms']} ms | chunk pertama setelah {r['chunk_pertama_ms']} ms | "
              f"lama permintaan {r.get('selesai_ms')} ms | {r['hasil']} | contents={r['contents']} "
              f"function_call={r['function_call']} thought_signature_dikirim_balik={r['thought_signature']}")
    print("LINI MASA EVENT (ms sejak ask dimulai):")
    for t, e in peristiwa:
        if e["type"] == "answer_delta":
            continue
        rinci = {k: e[k] for k in ("action", "step", "duration_ms", "status") if k in e}
        print(f"  +{t:>6}  {e['type']:<16} {rinci if rinci else ''}")
    print(f"answer_delta: {len(delta)} potongan; pertama pada {delta[0] if delta else None} ms; total {hasil.durasi_ms} ms")
    print("stopped_reason:", hasil.stopped_reason, "| model:", hasil.model, "| citations_valid:", hasil.citations_valid)
    print("alat:", hasil.tools_used, "| thought terisi per aksi:", [bool(s.thought) for s in hasil.trace if s.action])
    print("\nJAWABAN:\n" + hasil.answer)
    for s in agent_core.kumpulkan_sumber(hasil):
        print(f"  [{s['nomor']}] dikutip={s['dikutip']} {s['sitasi']}")
    runtime.shutdown()
    return 0 if hasil.stopped_reason == "final_answer" else 1


if __name__ == "__main__":
    raise SystemExit(main())
