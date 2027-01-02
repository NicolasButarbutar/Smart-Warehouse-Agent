"""Pengujian log terstruktur (src/observabilitas.py) dan pencatatannya oleh agen. Tanpa jaringan."""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastmcp import FastMCP

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import agent_core  # noqa: E402
import observabilitas  # noqa: E402
from llm_client import FakeLLM, LLMResponse, ToolCall  # noqa: E402
from observabilitas import DISAMARKAN, JejakLog, bersihkan  # noqa: E402

WAKTU = observabilitas.ZONA_LOG
PERTANYAAN = "Berapa stok SKU-001 dan apa aturan suhunya? (rahasia-uji-8841)"


def _baca(berkas: Path) -> List[Dict[str, Any]]:
    return [json.loads(b) for b in berkas.read_text(encoding="utf-8").splitlines()]


# --- penulis log -----------------------------------------------------------------------

def test_satu_baris_json_per_kejadian_dengan_nama_berkas_menurut_tanggal(tmp_path: Path):
    jam = [datetime(2026, 12, 31, 23, 59, 58, 123000, tzinfo=WAKTU)]
    jejak = JejakLog(tmp_path / "logs", sekarang=lambda: jam[0])
    jejak.catat(sesi="s1", komponen="mcp", nama="cek_stok", durasi_ms=12, status="ok", kode=None)
    jejak.catat(sesi="s1", komponen="llm", nama="gemini", durasi_ms=800, status="galat", kode="KUOTA_HABIS")
    berkas = tmp_path / "logs" / "trace-2026-12-31.jsonl"
    assert jejak.jalur() == berkas and berkas.exists()
    baris = berkas.read_text(encoding="utf-8").splitlines()
    assert len(baris) == 2 and all("\n" not in b for b in baris)
    pertama, kedua = (json.loads(b) for b in baris)
    assert pertama["ts"] == "2026-12-31T23:59:58.123+07:00"
    assert pertama["komponen"] == "mcp" and pertama["durasi_ms"] == 12 and "kode" not in pertama  # None dihilangkan
    assert kedua["status"] == "galat" and kedua["kode"] == "KUOTA_HABIS"


def test_berganti_hari_menulis_ke_berkas_baru(tmp_path: Path):
    jam = [datetime(2026, 12, 31, 23, 59, tzinfo=WAKTU)]
    jejak = JejakLog(tmp_path, sekarang=lambda: jam[0])
    jejak.catat(komponen="giliran")
    jam[0] = datetime(2027, 1, 1, 0, 1, tzinfo=WAKTU)
    jejak.catat(komponen="giliran")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["trace-2026-12-31.jsonl", "trace-2027-01-01.jsonl"]


def test_penulisan_serentak_dari_banyak_thread_tidak_menyatu(tmp_path: Path):
    jejak = JejakLog(tmp_path)

    def tulis(nomor: int) -> None:
        for i in range(25):
            jejak.catat(sesi=f"s{nomor}", langkah=i, komponen="mcp", nama="cek_stok", catatan="x" * 200)

    utas = [threading.Thread(target=tulis, args=(n,)) for n in range(8)]
    for t in utas:
        t.start()
    for t in utas:
        t.join(30)
    rekaman = _baca(jejak.jalur())
    assert len(rekaman) == 200
    assert {(r["sesi"], r["langkah"]) for r in rekaman} == {(f"s{n}", i) for n in range(8) for i in range(25)}


def test_rahasia_disamarkan_teks_panjang_dipotong_dan_tipe_asing_menjadi_teks():
    kunci = "AIzaSyD-1234567890abcdefghijklmnopqrstuv"
    hasil = bersihkan({"a": f"kunci {kunci} bocor", "b": "GEMINI_API_KEY=rahasia-sekali lagi", "c": "y" * 1000,
                       "d": [Path("x"), {1, }], "e": 5, "f": None, "g": True})
    assert kunci not in json.dumps(hasil) and DISAMARKAN in hasil["a"]
    assert "rahasia-sekali" not in hasil["b"] and DISAMARKAN in hasil["b"]
    assert len(hasil["c"]) == observabilitas.MAKS_PANJANG_TEKS and hasil["c"].endswith("...")
    assert hasil["d"] == ["x", [1]]  # Path menjadi teks, himpunan menjadi daftar
    assert (hasil["e"], hasil["f"], hasil["g"]) == (5, None, True)


def test_catat_menyamarkan_kunci_di_berkas(tmp_path: Path):
    jejak = JejakLog(tmp_path)
    jejak.catat(komponen="llm", pesan="gagal dengan kunci AIzaSyD-1234567890abcdefghijklmnopqrstuv")
    isi = jejak.jalur().read_text(encoding="utf-8")
    assert "AIzaSy" not in isi and DISAMARKAN in isi


def test_gagal_menulis_tidak_melempar_dan_pendengar_tetap_dipanggil(tmp_path: Path, caplog):
    berkas_biasa = tmp_path / "bukan_folder"
    berkas_biasa.write_text("x", encoding="utf-8")        # mkdir pada jalur ini pasti gagal
    diterima: List[Dict[str, Any]] = []
    jejak = JejakLog(berkas_biasa / "logs", pendengar=diterima.append)
    with caplog.at_level("WARNING", logger="gudang.jejak"):
        jejak.catat(komponen="mcp", nama="a")
        jejak.catat(komponen="mcp", nama="b")
    assert [r["nama"] for r in diterima] == ["a", "b"]
    assert len([r for r in caplog.records if "Menulis log jejak gagal" in r.getMessage()]) == 1  # peringatan sekali


def test_tanpa_direktori_hanya_pendengar_yang_menerima():
    diterima: List[Dict[str, Any]] = []
    jejak = JejakLog(None, pendengar=diterima.append)
    assert jejak.jalur() is None
    assert jejak.catat(komponen="llm")["komponen"] == "llm" and len(diterima) == 1


# --- pencatatan oleh agen ----------------------------------------------------------------

def _mcp() -> FastMCP:
    mcp = FastMCP("test-observabilitas")

    @mcp.tool()
    def cek_stok(sku: str) -> Dict[str, Any]:
        """Cek stok SKU."""
        if sku == "INVALID":
            return {"ok": False, "kode": "TIDAK_DITEMUKAN", "pesan": "SKU tidak ada", "saran": "Pakai SKU-001"}
        return {"ok": True, "sku": sku, "stok": 42}

    return mcp


def _rag(kueri: str, **_kw: Any) -> Dict[str, Any]:
    return {"kueri": kueri, "top_similarity": 0.9, "di_bawah_ambang": False, "potongan": [{
        "doc_id": "SOP-03", "judul": "SOP", "bab": "Bab 2", "chunk_id": "SOP-03_0", "teks": "Suhu 2-8 C.", "similarity": 0.9}]}


def _jalankan(script, tmp_path: Path, pertanyaan: str = PERTANYAAN, **opsi):
    jejak = JejakLog(tmp_path / "logs")
    opsi.setdefault("mcp_target", _mcp())
    opsi.setdefault("rag_fn", _rag)
    llm = FakeLLM(script)
    llm.model = "model-uji"
    hasil = agent_core.run_agent(pertanyaan, llm, jejak_log=jejak, sesi_id="sesi-uji", **opsi)
    berkas = jejak.jalur()
    return hasil, (_baca(berkas) if berkas.exists() else [])


def test_satu_giliran_mencatat_llm_retrieval_mcp_dan_ringkasan_dengan_token(tmp_path: Path):
    hasil, baris = _jalankan([
        LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu"}),
                                ToolCall(name="cek_stok", args={"sku": "SKU-001"})],
                    token_masuk=100, token_keluar=20, token_berpikir=5),
        LLMResponse(text="Suhu 2-8 C [SOP-03, Bab 2]. Stok 42.", token_masuk=150, token_keluar=30, token_berpikir=10),
    ], tmp_path)

    assert [(r["komponen"], r["nama"]) for r in baris] == [
        ("llm", "model-uji"), ("retrieval", "cari_dokumen"), ("mcp", "cek_stok"),
        ("llm", "model-uji"), ("giliran", "end_to_end")]
    assert len({r["giliran"] for r in baris}) == 1 and {r["sesi"] for r in baris} == {"sesi-uji"}
    llm1, retrieval, mcp, llm2, akhir = baris
    assert (llm1["langkah"], llm1["token_masuk"], llm1["token_keluar"], llm1["token_berpikir"]) == (1, 100, 20, 5)
    assert llm2["langkah"] == 2 and llm2["token_masuk"] == 150 and llm2["status"] == "ok"
    assert retrieval["jumlah_potongan"] == 1 and retrieval["di_bawah_ambang"] is False and retrieval["status"] == "ok"
    assert mcp["langkah"] == 1 and isinstance(mcp["durasi_ms"], int) and mcp["status"] == "ok"
    assert akhir["status"] == "ok" and akhir["alat"] == ["cari_dokumen", "cek_stok"] and akhir["langkah"] == 2
    assert (akhir["token_masuk"], akhir["token_keluar"], akhir["token_berpikir"]) == (250, 50, 15)
    assert akhir["durasi_ms"] == hasil.durasi_ms and akhir["sitasi_valid"] is True
    assert (hasil.token_masuk, hasil.token_keluar, hasil.token_berpikir) == (250, 50, 15)


def test_isi_pertanyaan_dan_jawaban_tidak_dicatat_hanya_panjangnya(tmp_path: Path):
    hasil, baris = _jalankan([LLMResponse(text="Jawaban rahasia-jawaban-9921.")], tmp_path)
    isi = (tmp_path / "logs").glob("*.jsonl").__next__().read_text(encoding="utf-8")
    assert "rahasia-uji-8841" not in isi and "rahasia-jawaban-9921" not in isi
    akhir = baris[-1]
    assert akhir["pertanyaan_panjang"] == len(PERTANYAAN) and akhir["jawaban_panjang"] == len(hasil.answer)


def test_alat_mcp_yang_ditolak_dicatat_galat_beserta_kodenya(tmp_path: Path):
    _, baris = _jalankan([
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "INVALID"})]),
        LLMResponse(text="SKU tidak ditemukan."),
    ], tmp_path)
    mcp = next(r for r in baris if r["komponen"] == "mcp")
    assert mcp["status"] == "galat" and mcp["kode"] == "TIDAK_DITEMUKAN" and mcp["nama"] == "cek_stok"
    assert baris[-1]["status"] == "ok"           # giliran tetap berhasil menjawab


def test_pencarian_dokumen_di_bawah_ambang_dan_galatnya_dicatat(tmp_path: Path):
    def rag_samar(kueri: str, **_kw: Any) -> Dict[str, Any]:
        return {"kueri": kueri, "top_similarity": 0.1, "di_bawah_ambang": True, "potongan": []}

    _, baris = _jalankan([LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "x"})]),
                          LLMResponse(text=agent_core.REFUSAL_SENTENCE)], tmp_path, rag_fn=rag_samar)
    retrieval = next(r for r in baris if r["komponen"] == "retrieval")
    assert retrieval["jumlah_potongan"] == 0 and retrieval["di_bawah_ambang"] is True

    def rag_rusak(**_kw: Any):
        raise RuntimeError("indeks rusak")

    _, baris = _jalankan([LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "x"})]),
                          LLMResponse(text=agent_core.REFUSAL_SENTENCE)], tmp_path / "lain", rag_fn=rag_rusak)
    retrieval = next(r for r in baris if r["komponen"] == "retrieval")
    assert retrieval["status"] == "galat" and retrieval["kode"] == "KESALAHAN_INTERNAL"


def test_galat_model_dicatat_dengan_kode_detail_dan_giliran_berstatus_galat(tmp_path: Path):
    _, baris = _jalankan([], tmp_path)           # skrip kosong: FakeLLM kehabisan skrip -> GALAT_LLM
    llm, akhir = baris[0], baris[-1]
    assert llm["komponen"] == "llm" and llm["status"] == "galat" and llm["kode"] == "GALAT_LAIN"
    assert akhir["komponen"] == "giliran" and akhir["status"] == "galat" and akhir["kode"] == "GALAT_LLM"


def test_pembatalan_dicatat_sebagai_dibatalkan(tmp_path: Path):
    berhenti = threading.Event()
    berhenti.set()
    _, baris = _jalankan([LLMResponse(text="tidak sampai")], tmp_path, cancel_event=berhenti)
    assert baris[-1]["status"] == "dibatalkan" and baris[-1]["kode"] == "DIBATALKAN"


def test_perbaikan_sitasi_dicatat_sebagai_panggilan_model_terpisah(tmp_path: Path):
    hasil, baris = _jalankan([
        LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu"})], token_masuk=10, token_keluar=1),
        LLMResponse(text="Suhu 2-8 C [SOP-99, Bab 9].", token_masuk=20, token_keluar=2),
        LLMResponse(text="Suhu 2-8 C [SOP-03, Bab 2].", token_masuk=30, token_keluar=3),
    ], tmp_path)
    perbaikan = [r for r in baris if r["komponen"] == "llm" and r["langkah"] == "perbaikan_sitasi"]
    assert len(perbaikan) == 1 and perbaikan[0]["token_masuk"] == 30
    assert hasil.citations_valid is True and (hasil.token_masuk, hasil.token_keluar) == (60, 6)


def test_tanpa_jejak_log_tidak_ada_berkas_dan_agen_berjalan_seperti_biasa(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    hasil = agent_core.run_agent("Q", FakeLLM([LLMResponse(text="Ok.")]), mcp_target=_mcp(), rag_fn=_rag)
    assert hasil.stopped_reason == "final_answer" and list(tmp_path.iterdir()) == []


def test_log_yang_rusak_tidak_menjatuhkan_agen():
    class LogRusak:
        def catat(self, **_kolom: Any) -> None:
            raise OSError("disk penuh")

    hasil = agent_core.run_agent("Q", FakeLLM([LLMResponse(text="Ok.")]), mcp_target=_mcp(), rag_fn=_rag,
                                 jejak_log=LogRusak())
    assert hasil.stopped_reason == "final_answer" and hasil.answer == "Ok."


def test_nilai_token_yang_dilaporkan_model_ikut_ke_transkrip_dan_default_nol():
    hasil = agent_core.run_agent("Q", FakeLLM([LLMResponse(text="Ok.")]), mcp_target=_mcp(), rag_fn=_rag)
    data = hasil.to_dict()
    assert (data["token_masuk"], data["token_keluar"], data["token_berpikir"]) == (0, 0, 0)
    lama = {k: v for k, v in data.items() if not k.startswith("token_")}
    assert agent_core.AgentResult.from_dict(lama).token_masuk == 0     # transkrip lama tetap terbaca


@pytest.mark.parametrize("kolom", ["ts", "sesi", "giliran", "komponen", "nama", "durasi_ms", "status"])
def test_setiap_baris_agen_memuat_kolom_wajib(tmp_path: Path, kolom: str):
    _, baris = _jalankan([LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
                          LLMResponse(text="Stok 42.")], tmp_path)
    assert baris and all(kolom in r for r in baris)


def test_dashboard_meneruskan_id_sesi_ke_runtime_yang_mendukungnya():
    from test_app import _FakeRuntime
    from ui.app_builder import chat_handler

    ditangkap: Dict[str, Any] = {}

    class RuntimeSesi(_FakeRuntime):
        def ask(self, question, *, history=None, prior_chunks=None, on_event=None, cancel_event=None, llm=None,
                sesi_id=None):
            ditangkap["sesi_id"] = sesi_id
            return agent_core.AgentResult(question=question, answer="Ok.")

    list(chat_handler("Halo", [], [], [], "sesi-dashboard", RuntimeSesi(), threading.Event()))
    assert ditangkap["sesi_id"] == "sesi-dashboard"
