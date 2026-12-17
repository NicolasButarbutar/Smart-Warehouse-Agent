"""Pengujian dukungan dashboard pada agen: riwayat, potongan lintas giliran, event, dan pembatalan.

Semua tanpa jaringan: FakeLLM berskrip dan server MCP in-memory.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import agent_core  # noqa: E402
from llm_client import FakeLLM, LLMResponse, ToolCall  # noqa: E402


def _mcp() -> FastMCP:
    mcp = FastMCP("test-dashboard")

    @mcp.tool()
    def cek_stok(sku: str) -> Dict[str, Any]:
        """Cek stok SKU."""
        if sku == "INVALID":
            return {"ok": False, "kode": "TIDAK_DITEMUKAN", "pesan": "SKU tidak ada", "saran": "Pakai SKU-001"}
        return {"ok": True, "sku": sku, "stok": 42}

    return mcp


def _potongan(i: int, doc: str = "SOP-03", bab: str = "Bab 2", sim: float = 0.8) -> Dict[str, Any]:
    return {"doc_id": doc, "judul": f"Judul {doc}", "bab": bab, "chunk_id": f"{doc}_{i}",
            "teks": f"Isi potongan {i}.", "similarity": sim}


def _rag(*potongan: Dict[str, Any]):
    def rag(kueri: str, **_kw: Any) -> Dict[str, Any]:
        return {"kueri": kueri, "top_similarity": 0.8, "di_bawah_ambang": False, "potongan": list(potongan)}

    return rag


def _rag_terlarang(**_kw: Any) -> Dict[str, Any]:
    raise AssertionError("cari_dokumen tidak boleh dipanggil")


def _jalankan(script, **opsi):
    opsi.setdefault("mcp_target", _mcp())
    opsi.setdefault("rag_fn", _rag(_potongan(0)))
    llm = FakeLLM(script)
    return agent_core.run_agent("Pertanyaan?", llm, **opsi), llm


# --- potongan lintas giliran --------------------------------------------------

def test_giliran_dua_mengutip_potongan_giliran_satu_tanpa_cari_dokumen():
    res, llm = _jalankan(
        [LLMResponse(text="Suhu wajib 2-8 derajat Celsius [SOP-03, Bab 2].")],
        rag_fn=_rag_terlarang, prior_chunks=[_potongan(0)],
    )
    assert res.citations_valid is True and res.stopped_reason == "final_answer"
    assert res.answer == "Suhu wajib 2-8 derajat Celsius [SOP-03, Bab 2]."
    assert res.tools_used == []
    assert [c["chunk_id"] for c in res.retrieved_chunks] == ["SOP-03_0"]
    assert len(llm.calls) == 1  # tidak perlu perbaikan sitasi


def test_tanpa_prior_chunks_sitasi_itu_tetap_ditolak():
    jawab = LLMResponse(text="Suhu wajib 2-8 derajat Celsius [SOP-03, Bab 2].")
    res, _ = _jalankan([jawab, jawab], rag_fn=_rag_terlarang)
    assert res.citations_valid is False
    assert res.answer == agent_core.REFUSAL_SENTENCE
    assert res.retrieved_chunks == []


def test_potongan_lama_dan_baru_digabung_tanpa_duplikat_chunk_id():
    baru0 = _potongan(0, sim=0.95)
    res, _ = _jalankan(
        [LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu"})]),
         LLMResponse(text="Suhu 2-8 derajat [SOP-03, Bab 2].")],
        rag_fn=_rag(baru0, _potongan(2)), prior_chunks=[_potongan(0), _potongan(1)],
    )
    # SOP-03_0 muncul lagi: dipindah ke posisi terbaru dan memakai data terbaru; tidak ganda.
    assert [c["chunk_id"] for c in res.retrieved_chunks] == ["SOP-03_1", "SOP-03_0", "SOP-03_2"]
    assert res.retrieved_chunks[1]["similarity"] == 0.95


def test_potongan_lama_dibatasi_max_prior_chunks_yang_terbaru():
    prior = [_potongan(i) for i in range(20)]
    res, _ = _jalankan([LLMResponse(text="Tidak ada sitasi.")], rag_fn=_rag_terlarang, prior_chunks=prior)
    ids = [c["chunk_id"] for c in res.retrieved_chunks]
    assert agent_core.MAX_PRIOR_CHUNKS == 15
    assert ids == [f"SOP-03_{i}" for i in range(5, 20)]


def test_prior_chunks_duplikat_dihitung_sekali():
    res, _ = _jalankan([LLMResponse(text="Ok.")], rag_fn=_rag_terlarang,
                       prior_chunks=[_potongan(0), _potongan(1), _potongan(0)])
    assert [c["chunk_id"] for c in res.retrieved_chunks] == ["SOP-03_1", "SOP-03_0"]


def test_gabung_potongan_tanpa_chunk_id_memakai_isi():
    a = {"doc_id": "SOP-01", "bab": "Bab 1", "teks": "Isi  sama"}
    b = {"doc_id": "sop-01", "bab": "bab 1", "teks": "isi sama"}
    assert len(agent_core.gabung_potongan([a], [b])) == 1


# --- kumpulkan_sumber ---------------------------------------------------------

def test_kumpulkan_sumber_menandai_dikutip_termasuk_potongan_lama():
    res, _ = _jalankan(
        [LLMResponse(text="Suhu 2-8 derajat [sop-03,  bab 2].")],
        rag_fn=_rag_terlarang, prior_chunks=[_potongan(0), _potongan(1, doc="SOP-05", bab="Bab 1")],
    )
    sumber = {s["chunk_id"]: s for s in agent_core.kumpulkan_sumber(res)}
    assert set(sumber) == {"SOP-03_0", "SOP-05_1"}
    assert sumber["SOP-03_0"]["dikutip"] is True and sumber["SOP-05_1"]["dikutip"] is False
    assert sumber["SOP-03_0"]["sitasi"] == "[SOP-03, Bab 2]"
    assert sumber["SOP-03_0"]["teks"] == "Isi potongan 0."


def test_kumpulkan_sumber_kosong_bila_tidak_ada_potongan():
    res, _ = _jalankan([LLMResponse(text="Stok 42.")], rag_fn=_rag_terlarang)
    assert agent_core.kumpulkan_sumber(res) == []


# --- riwayat percakapan -------------------------------------------------------

def _teks_dan_peran(contents):
    return [(c.role, c.parts[0].text) for c in contents]


def test_riwayat_dikirim_ke_model_sebelum_pertanyaan_baru():
    ditangkap = {}

    def skrip(contents, tools, system_prompt):
        ditangkap.update(contents=list(contents), system=system_prompt)
        return LLMResponse(text="Ok.")

    riwayat = [
        {"role": "assistant", "content": "Halo, ada yang bisa dibantu?"},  # diawali model: dibuang
        {"role": "user", "content": "Q1"},
        {"role": "assistant", "content": "A1 [SOP-03, Bab 2]"},
        {"role": "system", "content": "diabaikan"},
        {"role": "user", "content": "   "},
        {"role": "user", "content": ["bukan", "teks"]},
    ]
    agent_core.run_agent("Q2", FakeLLM(skrip), mcp_target=_mcp(), rag_fn=_rag_terlarang, history=riwayat)
    assert _teks_dan_peran(ditangkap["contents"]) == [("user", "Q1"), ("model", "A1 [SOP-03, Bab 2]"), ("user", "Q2")]
    assert "RIWAYAT PERCAKAPAN" in ditangkap["system"]


def test_tanpa_riwayat_prompt_dan_percakapan_seperti_semula():
    ditangkap = {}

    def skrip(contents, tools, system_prompt):
        ditangkap.update(contents=list(contents), system=system_prompt)
        return LLMResponse(text="Ok.")

    agent_core.run_agent("Q", FakeLLM(skrip), mcp_target=_mcp(), rag_fn=_rag_terlarang)
    assert _teks_dan_peran(ditangkap["contents"]) == [("user", "Q")]
    assert ditangkap["system"] == agent_core.build_system_prompt()
    assert "RIWAYAT PERCAKAPAN" not in ditangkap["system"]


def test_riwayat_dibatasi_pesan_terakhir():
    ditangkap = {}

    def skrip(contents, tools, system_prompt):
        ditangkap["n"] = len(contents)
        return LLMResponse(text="Ok.")

    riwayat = [{"role": "user" if i % 2 == 0 else "assistant", "content": f"pesan {i}"} for i in range(40)]
    agent_core.run_agent("Q", FakeLLM(skrip), mcp_target=_mcp(), rag_fn=_rag_terlarang, history=riwayat)
    assert ditangkap["n"] <= agent_core.MAX_HISTORY_MESSAGES + 1


# --- event --------------------------------------------------------------------

def _rekam():
    peristiwa: List[Dict[str, Any]] = []
    return peristiwa, peristiwa.append


def test_urutan_event_satu_sesi_dengan_alat():
    peristiwa, on_event = _rekam()
    res, _ = _jalankan(
        [LLMResponse(thought="Ringkasan bawaan.",
                     tool_calls=[ToolCall(name="cek_stok", args={"alasan": "Perlu stok.", "sku": "SKU-001"})]),
         LLMResponse(text="Stok 42.")],
        on_event=on_event,
    )
    jenis = [e["type"] for e in peristiwa]
    assert jenis[0] == "run_start" and jenis[-2:] == ["answer_final", "run_end"]
    assert jenis.index("mcp_status") < jenis.index("step_start")
    assert jenis == ["run_start", "mcp_status", "mcp_status", "step_start", "thought", "tool_start",
                     "tool_end", "step_start", "answer_delta", "answer_delta", "answer_checking",
                     "answer_final", "run_end"]
    status = [e for e in peristiwa if e["type"] == "mcp_status"]
    assert [s["status"] for s in status] == ["connecting", "connected"]
    assert status[1]["tools"] == ["cek_stok"] and status[1]["count"] == 1
    mulai = next(e for e in peristiwa if e["type"] == "tool_start")
    assert mulai["action"] == "cek_stok" and mulai["action_input"] == {"sku": "SKU-001"} and mulai["reason"] == "Perlu stok."
    selesai = next(e for e in peristiwa if e["type"] == "tool_end")
    assert selesai["ok"] is True and selesai["observation"]["stok"] == 42 and selesai["duration_ms"] >= 0
    akhir = next(e for e in peristiwa if e["type"] == "answer_final")
    assert akhir["text"] == res.answer == "Stok 42." and akhir["stopped_reason"] == "final_answer"


def test_tool_end_menandai_galat_alat_sebagai_tidak_ok():
    peristiwa, on_event = _rekam()
    _jalankan([LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "INVALID"})]),
               LLMResponse(text="SKU tidak ada.")], on_event=on_event)
    assert [e["ok"] for e in peristiwa if e["type"] == "tool_end"] == [False]


def test_galat_pada_on_event_tidak_menjatuhkan_agen():
    def rusak(_e):
        raise RuntimeError("tampilan rusak")

    res, _ = _jalankan([LLMResponse(text="Stok 42.")], on_event=rusak)
    assert res.stopped_reason == "final_answer" and res.answer == "Stok 42."


def test_event_answer_final_juga_dikirim_saat_galat_server():
    peristiwa, on_event = _rekam()
    res = agent_core.run_agent("Q", FakeLLM([]), mcp_target=Path("tidak_ada.py"), rag_fn=_rag_terlarang,
                               on_event=on_event)
    assert res.stopped_reason == "GALAT_MCP"
    assert [e["status"] for e in peristiwa if e["type"] == "mcp_status"][-1] == "error"
    akhir = next(e for e in peristiwa if e["type"] == "answer_final")
    assert akhir["stopped_reason"] == "GALAT_MCP" and akhir["text"] == res.answer


# --- pembatalan ---------------------------------------------------------------

def test_dibatalkan_sebelum_mulai_tidak_memanggil_llm():
    berhenti = threading.Event()
    berhenti.set()
    peristiwa, on_event = _rekam()
    res, llm = _jalankan([], cancel_event=berhenti, on_event=on_event)
    assert llm.calls == []
    assert res.stopped_reason == "DIBATALKAN" and res.answer == agent_core.PESAN_GALAT["DIBATALKAN"]
    assert res.citations_valid is True
    assert next(e for e in peristiwa if e["type"] == "answer_final")["stopped_reason"] == "DIBATALKAN"


def test_dibatalkan_di_antara_dua_alat_pada_putaran_yang_sama():
    berhenti = threading.Event()
    dipanggil = []

    def on_event(e):
        if e["type"] == "tool_end":
            dipanggil.append(e["action_input"]["sku"])
            berhenti.set()

    res, llm = _jalankan(
        [LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"}),
                                 ToolCall(name="cek_stok", args={"sku": "SKU-002"})])],
        cancel_event=berhenti, on_event=on_event,
    )
    assert dipanggil == ["SKU-001"]
    assert [s.action_input["sku"] for s in res.trace if s.action] == ["SKU-001"]
    assert res.stopped_reason == "DIBATALKAN" and len(llm.calls) == 1


def test_klien_llm_yang_menolak_karena_dibatalkan_dicatat_di_transkrip():
    berhenti = threading.Event()

    def on_event(e):
        if e["type"] == "step_start":
            berhenti.set()  # diminta berhenti setelah putaran dimulai, sebelum LLM dipanggil

    res, llm = _jalankan([LLMResponse(text="tidak akan dipakai")], cancel_event=berhenti, on_event=on_event)
    assert res.stopped_reason == "DIBATALKAN" and llm.calls == []
    assert res.trace[-1].observation["kode"] == "DIBATALKAN"


@pytest.mark.parametrize("nilai", [None])
def test_tanpa_parameter_baru_perilaku_lama_tetap(nilai):
    res, _ = _jalankan([LLMResponse(text="Stok 42.")], history=nilai, prior_chunks=nilai,
                       on_event=nilai, cancel_event=nilai)
    assert res.stopped_reason == "final_answer" and res.retrieved_chunks == []


# --- streaming jawaban --------------------------------------------------------

def _delta(peristiwa):
    return "".join(e["text"] for e in peristiwa if e["type"] == "answer_delta")


def test_delta_jawaban_dialirkan_lalu_diperiksa_lalu_final():
    peristiwa, on_event = _rekam()
    res, _ = _jalankan([LLMResponse(text="Stok SKU-001 adalah 42 unit.")], on_event=on_event)
    jenis = [e["type"] for e in peristiwa]
    assert jenis.count("answer_delta") > 1  # benar-benar dialirkan potong demi potong
    assert _delta(peristiwa) == res.answer == "Stok SKU-001 adalah 42 unit."
    assert jenis.index("answer_checking") > max(i for i, t in enumerate(jenis) if t == "answer_delta")
    assert jenis.index("answer_final") > jenis.index("answer_checking")
    assert "answer_reset" not in jenis


def test_teks_pendamping_alat_dialirkan_lalu_di_reset_dan_menjadi_thought():
    peristiwa, on_event = _rekam()
    res, _ = _jalankan(
        [LLMResponse(text="Saya cek stok dulu.",
                     tool_calls=[ToolCall(name="cek_stok", args={"alasan": "Perlu stok.", "sku": "SKU-001"})]),
         LLMResponse(text="Stoknya 42.")],
        on_event=on_event,
    )
    jenis = [e["type"] for e in peristiwa]
    reset = peristiwa[jenis.index("answer_reset")]
    assert reset["reason"] == "tool_call"
    assert jenis.index("answer_reset") < jenis.index("tool_start")
    assert jenis.index("answer_delta") < jenis.index("answer_reset")
    assert "Saya cek stok dulu." in res.trace[0].thought
    assert res.answer == "Stoknya 42." and jenis.count("answer_reset") == 1


def test_draf_penolakan_karena_galat_alat_di_reset_sebelum_revisi():
    peristiwa, on_event = _rekam()
    res, _ = _jalankan(
        [LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "INVALID"})]),
         LLMResponse(text=agent_core.REFUSAL_SENTENCE),
         LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
         LLMResponse(text="SKU awal tidak ada; SKU-001 stoknya 42.")],
        on_event=on_event,
    )
    alasan = [e["reason"] for e in peristiwa if e["type"] == "answer_reset"]
    assert alasan == ["revisi"]
    assert res.answer == "SKU awal tidak ada; SKU-001 stoknya 42."
    assert agent_core.REFUSAL_SENTENCE not in res.answer


def test_draf_dengan_sitasi_palsu_diganti_jawaban_final_penolakan():
    peristiwa, on_event = _rekam()
    palsu = LLMResponse(text="Suhu wajib 2-8 derajat Celsius [KEB-99, Bab 9].")
    res, _ = _jalankan([palsu, palsu], rag_fn=_rag_terlarang, on_event=on_event)
    assert _delta(peristiwa) == "Suhu wajib 2-8 derajat Celsius [KEB-99, Bab 9]."  # draf yang sempat tampil
    akhir = next(e for e in peristiwa if e["type"] == "answer_final")
    assert akhir["text"] == agent_core.REFUSAL_SENTENCE == res.answer
    assert akhir["citations_valid"] is False and akhir["citation_issues"]
    jenis = [e["type"] for e in peristiwa]
    assert jenis.index("answer_checking") < jenis.index("answer_final")


def test_dibatalkan_di_tengah_streaming_membuang_draf():
    berhenti = threading.Event()
    peristiwa, rekam = _rekam()

    def on_event(e):
        rekam(e)
        if e["type"] == "answer_delta" and len([x for x in peristiwa if x["type"] == "answer_delta"]) == 2:
            berhenti.set()

    res, _ = _jalankan([LLMResponse(text="Ini jawaban yang cukup panjang untuk dialirkan.")],
                       cancel_event=berhenti, on_event=on_event)
    assert res.stopped_reason == "DIBATALKAN" and res.answer == agent_core.PESAN_GALAT["DIBATALKAN"]
    jenis = [e["type"] for e in peristiwa]
    assert [e["reason"] for e in peristiwa if e["type"] == "answer_reset"] == ["dibatalkan"]
    assert jenis.count("answer_delta") == 2
    assert "answer_checking" not in jenis and jenis[-2:] == ["answer_final", "run_end"]


def test_klien_lama_tanpa_dukungan_streaming_tetap_bisa_dipakai_tanpa_on_event():
    class KlienLama:
        def generate(self, contents, tools, system_instruction, temperature=0.0):
            return LLMResponse(text="Stok 42.")

    res = agent_core.run_agent("Q", KlienLama(), mcp_target=_mcp(), rag_fn=_rag_terlarang)
    assert res.stopped_reason == "final_answer" and res.answer == "Stok 42."
