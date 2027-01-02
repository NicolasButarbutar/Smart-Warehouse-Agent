"""Pengujian AgentRuntime: koneksi MCP dan retriever dimuat sekali, sambung ulang, status, dan galat.

Tanpa jaringan dan tanpa model: FakeLLM, server MCP in-memory, dan satu tes dengan mcp_server.py
stdio sungguhan (basis data sementara). Retriever diganti objek palsu.
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastmcp import Client, FastMCP
from fastmcp.client.transports import PythonStdioTransport

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import agent_core  # noqa: E402
import agent_runtime  # noqa: E402
from agent_runtime import AgentRuntime  # noqa: E402
from llm_client import FakeLLM, LLMResponse, ToolCall  # noqa: E402


def _server() -> FastMCP:
    mcp = FastMCP("test-runtime")

    @mcp.tool()
    def cek_stok(sku: str) -> Dict[str, Any]:
        """Cek stok SKU."""
        if sku == "INVALID":
            return {"ok": False, "kode": "TIDAK_DITEMUKAN", "pesan": "SKU tidak ada", "saran": "Pakai SKU-001"}
        return {"ok": True, "sku": sku, "nama": "Barang uji", "stok": 42, "stok_minimum": 10,
                "lokasi_rak": "R01", "cold": False, "di_bawah_minimum": False}

    return mcp


class _Koleksi:
    def get(self, include=None):
        return {"metadatas": [{"doc_id": "SOP-01"}, {"doc_id": "SOP-01"}, {"doc_id": "KEB-01"}]}


class _Indeks:
    collection = _Koleksi()

    def count(self):
        return 3


class _Retriever:
    index = _Indeks()
    model_name = "model-palsu"


POTONGAN = {"doc_id": "SOP-03", "judul": "SOP Rantai Dingin", "bab": "Bab 2", "chunk_id": "SOP-03_0",
            "teks": "Suhu ruang pendingin wajib 2-8 derajat Celsius. Pintu ditutup rapat.", "similarity": 0.8}


class Dunia:
    """Penghitung pemuatan dan konstruksi supaya tes dapat membuktikan 'sekali saja'."""

    def __init__(self) -> None:
        self.kb = 0
        self.target = 0
        self.rag: List[str] = []

    def kb_loader(self):
        self.kb += 1
        return _Retriever()

    def target_server(self):
        self.target += 1
        return _server()

    def rag_fn(self, kueri: str, **_kw: Any) -> Dict[str, Any]:
        self.rag.append(kueri)
        return {"kueri": kueri, "top_similarity": 0.8, "di_bawah_ambang": False, "potongan": [dict(POTONGAN)]}


@pytest.fixture
def dunia() -> Dunia:
    return Dunia()


@pytest.fixture
def buat(dunia, tmp_path):
    dibuat: List[AgentRuntime] = []

    def _buat(**opsi) -> AgentRuntime:
        opsi.setdefault("mode", "demo")
        opsi.setdefault("mcp_target", dunia.target_server)
        opsi.setdefault("rag_fn", dunia.rag_fn)
        opsi.setdefault("kb_loader", dunia.kb_loader)
        opsi.setdefault("transcripts_dir", tmp_path / "dashboard")
        rt = AgentRuntime(**opsi)
        dibuat.append(rt)
        return rt

    yield _buat
    for rt in dibuat:
        rt.shutdown()


def _jawab(teks: str = "Stok 42.") -> FakeLLM:
    return FakeLLM([LLMResponse(text=teks)])


def _pakai_stok(sku: str = "SKU-001") -> FakeLLM:
    return FakeLLM([LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"alasan": "Perlu stok.", "sku": sku})]),
                    LLMResponse(text="Stok 42.")])


# --- koneksi dan pemuatan sekali ------------------------------------------------

def test_dua_ask_berturut_turut_memakai_koneksi_retriever_dan_daftar_alat_yang_sama(buat, dunia, monkeypatch):
    jumlah_list_tools = []
    asli = Client.list_tools

    async def hitung(self, *a, **k):
        jumlah_list_tools.append(1)
        return await asli(self, *a, **k)

    monkeypatch.setattr(Client, "list_tools", hitung)
    rt = buat()
    rt.start()
    klien_awal = rt._klien
    a = rt.ask("Q1", llm=_pakai_stok("SKU-001"))
    b = rt.ask("Q2", llm=_pakai_stok("SKU-002"))
    assert [a.stopped_reason, b.stopped_reason] == ["final_answer", "final_answer"]
    assert [x.trace[0].observation["sku"] for x in (a, b)] == ["SKU-001", "SKU-002"]
    assert rt._klien is klien_awal and klien_awal.is_connected()
    assert dunia.target == 1                 # server tidak di-spawn ulang
    assert len(jumlah_list_tools) == 1       # list_tools sekali (saat start)
    assert dunia.kb == 1                     # retriever dimuat sekali
    assert dunia.rag == ["pemanasan"]        # hanya pemanasan; dua pertanyaan tidak mencari dokumen


def test_start_idempoten_tidak_memuat_ulang(buat, dunia):
    rt = buat()
    rt.start()
    rt.start()
    assert dunia.kb == 1 and dunia.target == 1


# --- status ----------------------------------------------------------------------

def test_status_sebelum_dan_sesudah_start(buat):
    rt = buat()
    sebelum = rt.status()
    assert sebelum["runtime"]["status"] == "belum_mulai"
    assert sebelum["mcp"]["status"] == "belum_mulai" and sebelum["kb"]["status"] == "belum_mulai"
    assert sebelum["llm"] == {"mode": "demo", "model": agent_runtime.MODEL_DEMO, "kunci_tersedia": sebelum["llm"]["kunci_tersedia"]}

    rt.start()
    s = rt.status()
    assert s["runtime"]["status"] == "berjalan" and s["runtime"]["sejak"]
    assert s["mcp"]["status"] == "connected" and s["mcp"]["tools"] == ["cek_stok"] and s["mcp"]["count"] == 1
    assert s["mcp"]["sejak"] and s["mcp"]["galat_terakhir"] is None
    assert s["kb"] == {"status": "siap", "jumlah_dokumen": 2, "jumlah_chunk": 3,
                       "model_embedding": "model-palsu", "galat_terakhir": None}
    assert set(s["startup_ms"]) >= {"thread_loop_ms", "mcp_ms", "kb_muat_ms", "kb_pemanasan_ms", "total_ms"}
    assert all(isinstance(v, int) and v >= 0 for v in s["startup_ms"].values())
    assert set(s["alat"]) == {"cari_dokumen", "cek_stok"}
    assert s["alat"]["cek_stok"] == {"dipanggil": 0, "gagal": 0, "durasi_terakhir_ms": None, "rata2_ms": None}


def test_status_adalah_salinan_yang_aman_diubah(buat):
    rt = buat()
    rt.start()
    s = rt.status()
    s["mcp"]["status"] = "diubah"
    s["alat"].clear()
    assert rt.status()["mcp"]["status"] == "connected" and rt.status()["alat"]


def test_kb_gagal_dimuat_tercermin_di_status_dan_agen_tetap_menjawab(buat):
    def rusak():
        raise RuntimeError("indeks tidak ada")

    rt = buat(kb_loader=rusak)
    s = rt.start()
    assert s["kb"]["status"] == "error" and "indeks tidak ada" in s["kb"]["galat_terakhir"]
    assert s["mcp"]["status"] == "connected"
    assert rt.ask("Q", llm=_pakai_stok()).stopped_reason == "final_answer"


# --- sambung ulang dan galat MCP ----------------------------------------------------

def test_koneksi_diputus_paksa_ask_berikutnya_menyambung_ulang_dan_berhasil(buat, dunia):
    rt = buat()
    rt.start()
    assert rt.ask("Q1", llm=_pakai_stok()).stopped_reason == "final_answer"
    rt.putuskan_koneksi()
    peristiwa: List[Dict[str, Any]] = []
    hasil = rt.ask("Q2", llm=_pakai_stok("SKU-002"), on_event=peristiwa.append)
    assert hasil.stopped_reason == "final_answer" and hasil.trace[0].observation["sku"] == "SKU-002"
    status = [e["status"] for e in peristiwa if e["type"] == "mcp_status"]
    assert status == ["reconnecting", "connected"]
    assert dunia.target == 2 and rt.status()["mcp"]["status"] == "connected"
    assert rt.ask("Q3", llm=_pakai_stok()).stopped_reason == "final_answer" and dunia.target == 2


def test_server_mati_di_tengah_pertanyaan_menghasilkan_galat_mcp_lalu_pulih(buat, dunia):
    rt = buat()
    rt.start()
    giliran = {"n": 0}

    def skrip(contents, tools, system_prompt):
        giliran["n"] += 1
        if giliran["n"] == 1:
            rt.putuskan_koneksi()  # server "mati" tepat sebelum alat dipanggil
            return LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})])
        return LLMResponse(text="tidak tercapai")

    hasil = rt.ask("Q", llm=FakeLLM(skrip))
    assert hasil.stopped_reason == "GALAT_MCP" and hasil.answer == agent_core.PESAN_GALAT["GALAT_MCP"]
    s = rt.status()["mcp"]
    assert s["status"] == "error" and s["galat_terakhir"]
    pulih = rt.ask("Q2", llm=_pakai_stok())
    assert pulih.stopped_reason == "final_answer" and rt.status()["mcp"]["status"] == "connected"
    assert dunia.target == 2


def test_path_server_salah_status_error_dan_ask_mengembalikan_galat_mcp(buat, dunia):
    rt = buat(mcp_target=Path("tidak_ada_server.py"))
    s = rt.start()
    assert s["mcp"]["status"] == "error" and "tidak ditemukan" in s["mcp"]["galat_terakhir"]
    assert s["kb"]["status"] == "siap"  # bagian lain tetap hidup
    peristiwa: List[Dict[str, Any]] = []
    hasil = rt.ask("Q", llm=FakeLLM([]), on_event=peristiwa.append)
    assert hasil.stopped_reason == "GALAT_MCP" and hasil.answer == agent_core.PESAN_GALAT["GALAT_MCP"]
    assert hasil.trace[0].observation["ok"] is False
    jenis = [e["type"] for e in peristiwa]
    assert jenis[-2:] == ["answer_final", "run_end"]
    assert [e["status"] for e in peristiwa if e["type"] == "mcp_status"] == ["reconnecting", "error"]


# --- konkurensi dan pembatalan -------------------------------------------------------

def test_dua_thread_ask_bersamaan_berjalan_berurutan_dan_keduanya_selesai(buat):
    rt = buat()
    rt.start()
    catatan: List[str] = []

    def skrip_untuk(nama: str):
        def skrip(contents, tools, system_prompt):
            catatan.append(f"mulai-{nama}")
            time.sleep(0.25)
            catatan.append(f"selesai-{nama}")
            return LLMResponse(text=f"Jawaban {nama}.")

        return skrip

    hasil: Dict[str, Any] = {}

    def kerja(nama: str):
        hasil[nama] = rt.ask(f"Q {nama}", llm=FakeLLM(skrip_untuk(nama)))

    t1, t2 = threading.Thread(target=kerja, args=("A",)), threading.Thread(target=kerja, args=("B",))
    t1.start()
    time.sleep(0.05)
    t2.start()
    t1.join(15)
    t2.join(15)
    assert {k: v.answer for k, v in hasil.items()} == {"A": "Jawaban A.", "B": "Jawaban B."}
    assert catatan in (["mulai-A", "selesai-A", "mulai-B", "selesai-B"],
                       ["mulai-B", "selesai-B", "mulai-A", "selesai-A"])  # tidak pernah tumpang tindih


def test_status_menandai_sedang_menjawab_dan_tetap_dapat_dibaca_saat_ask_berjalan(buat):
    rt = buat()
    rt.start()
    mulai, lanjut = threading.Event(), threading.Event()

    def skrip(contents, tools, system_prompt):
        mulai.set()
        lanjut.wait(10)
        return LLMResponse(text="Selesai.")

    t = threading.Thread(target=lambda: rt.ask("Q", llm=FakeLLM(skrip)))
    t.start()
    assert mulai.wait(10)
    assert rt.status()["runtime"]["sedang_menjawab"] is True  # status() tidak ikut menunggu
    lanjut.set()
    t.join(15)
    assert rt.status()["runtime"]["sedang_menjawab"] is False


def test_cancel_event_lewat_runtime_menghasilkan_dibatalkan(buat):
    rt = buat()
    rt.start()
    batal = threading.Event()
    batal.set()
    hasil = rt.ask("Q", llm=FakeLLM([]), cancel_event=batal)
    assert hasil.stopped_reason == "DIBATALKAN" and hasil.answer == agent_core.PESAN_GALAT["DIBATALKAN"]
    assert rt.ask("Q2", llm=_pakai_stok()).stopped_reason == "final_answer"  # runtime tetap sehat


def test_pertanyaan_melewati_batas_waktu_dihentikan_dan_runtime_tetap_bisa_dipakai(buat):
    rt = buat(batas_giliran_detik=0.3)
    rt.start()

    def lambat(contents, tools, system_prompt):
        time.sleep(1.2)
        return LLMResponse(text="Terlambat.")

    hasil = rt.ask("Q", llm=FakeLLM(lambat))
    assert hasil.stopped_reason == "GALAT_RUNTIME" and "batas waktu" in hasil.answer
    assert rt.ask("Q2", llm=_pakai_stok()).stopped_reason == "final_answer"


# --- statistik alat dan event -----------------------------------------------------------

def test_statistik_alat_bertambah_sesuai_event_tool_end(buat):
    rt = buat()
    rt.start()
    rt.ask("Q1", llm=_pakai_stok("SKU-001"))
    rt.ask("Q2", llm=FakeLLM([LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "INVALID"})]),
                              LLMResponse(text="SKU tidak ada.")]))
    rt.ask("Q3", llm=FakeLLM([LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu"})]),
                              LLMResponse(text="Suhu 2-8 derajat Celsius [SOP-03, Bab 2].")]))
    alat = rt.status()["alat"]
    assert alat["cek_stok"]["dipanggil"] == 2 and alat["cek_stok"]["gagal"] == 1
    assert isinstance(alat["cek_stok"]["durasi_terakhir_ms"], int) and alat["cek_stok"]["rata2_ms"] >= 0
    assert alat["cari_dokumen"]["dipanggil"] == 1 and alat["cari_dokumen"]["gagal"] == 0


def test_event_diteruskan_ke_on_event_dan_galatnya_tidak_menjatuhkan_ask(buat):
    rt = buat()
    rt.start()
    peristiwa: List[str] = []
    hasil = rt.ask("Q", llm=_pakai_stok(), on_event=lambda e: peristiwa.append(e["type"]))
    assert hasil.stopped_reason == "final_answer"
    assert peristiwa[0] == "run_start" and "tool_end" in peristiwa and peristiwa[-1] == "run_end"

    def rusak(_e):
        raise RuntimeError("tampilan rusak")

    assert rt.ask("Q", llm=_pakai_stok("SKU-002"), on_event=rusak).stopped_reason == "final_answer"


def test_history_dan_prior_chunks_diteruskan_lewat_runtime(buat):
    rt = buat()
    rt.start()
    dilihat: Dict[str, Any] = {}

    def skrip(contents, tools, system_prompt):
        dilihat["peran"] = [c.role for c in contents]
        return LLMResponse(text="Suhu 2-8 derajat Celsius [SOP-03, Bab 2].")

    hasil = rt.ask("Lanjutan?", history=[{"role": "user", "content": "Q1"}, {"role": "assistant", "content": "A1"}],
                   prior_chunks=[dict(POTONGAN)], llm=FakeLLM(skrip))
    assert dilihat["peran"] == ["user", "model", "user"]
    assert hasil.citations_valid is True and [c["chunk_id"] for c in hasil.retrieved_chunks] == ["SOP-03_0"]


# --- shutdown ------------------------------------------------------------------------------

def test_shutdown_bersih_dan_ask_sesudahnya_mengembalikan_galat_terbaca(buat):
    rt = buat()
    rt.start()
    klien = rt._klien
    rt.shutdown()
    rt.shutdown()  # idempoten
    assert rt._thread is not None and not rt._thread.is_alive()
    assert not klien.is_connected() and rt._klien is None
    s = rt.status()
    assert s["runtime"]["status"] == "berhenti" and s["mcp"]["status"] == "berhenti"
    peristiwa: List[str] = []
    hasil = rt.ask("Q", on_event=lambda e: peristiwa.append(e["type"]))
    assert hasil.stopped_reason == "GALAT_RUNTIME" and "dihentikan" in hasil.answer
    assert peristiwa[-2:] == ["answer_final", "run_end"]


def test_ask_sebelum_start_mengembalikan_galat_terbaca(buat):
    hasil = buat().ask("Q")
    assert hasil.stopped_reason == "GALAT_RUNTIME" and hasil.trace[0].observation["ok"] is False


def test_shutdown_saat_pertanyaan_berjalan_tidak_menggantung(buat):
    rt = buat()
    rt.start()
    mulai = threading.Event()

    def lambat(contents, tools, system_prompt):
        mulai.set()
        time.sleep(1.0)
        return LLMResponse(text="Terlambat.")

    hasil: Dict[str, Any] = {}
    t = threading.Thread(target=lambda: hasil.update(r=rt.ask("Q", llm=FakeLLM(lambat))))
    t.start()
    assert mulai.wait(10)
    rt.shutdown()
    t.join(15)
    assert not t.is_alive() and hasil["r"].stopped_reason == "GALAT_RUNTIME"


# --- pemilihan LLM ---------------------------------------------------------------------------

@pytest.fixture
def tanpa_dotenv(monkeypatch):
    monkeypatch.setattr(agent_runtime, "load_dotenv", lambda *a, **k: None)
    for nama in ("GEMINI_API_KEY", "GEMINI_MODEL", "SWA_MODE"):
        monkeypatch.delenv(nama, raising=False)


def test_mode_demo_aktif_bila_kunci_api_tidak_ada(buat, tanpa_dotenv):
    rt = buat(mode=None)
    assert rt.status()["llm"] == {"mode": "demo", "model": agent_runtime.MODEL_DEMO, "kunci_tersedia": False}
    rt.start()
    hasil = rt.ask("Berapa stok SKU-E001?")  # tanpa llm: memakai skrip demo + alat sungguhan
    assert hasil.stopped_reason == "final_answer" and hasil.model == agent_runtime.MODEL_DEMO
    assert hasil.tools_used == ["cek_stok"] and "42 unit" in hasil.answer


def test_mode_gemini_bila_kunci_ada_dan_swa_mode_demo_memaksa_demo(buat, tanpa_dotenv, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "kunci-uji")
    monkeypatch.setenv("GEMINI_MODEL", "model-uji")
    monkeypatch.delenv("GEMINI_STREAM", raising=False)
    rt = buat(mode=None)
    rt.start()
    assert rt.status()["llm"] == {"mode": "gemini", "model": "model-uji", "kunci_tersedia": True,
                                  "cadangan": 0, "stream": "auto"}
    rt._llm_default.jumlah_cadangan = 3
    assert rt.status()["llm"]["cadangan"] == 3
    monkeypatch.setenv("SWA_MODE", "demo")
    assert buat(mode=None).status()["llm"]["mode"] == "demo"
    assert buat(mode="demo").status()["llm"]["kunci_tersedia"] is True


def test_demo_menolak_pertanyaan_di_luar_domain_dengan_kalimat_baku(buat):
    rt = buat()
    rt.start()
    hasil = rt.ask("Tips menurunkan berat badan dengan cepat")
    assert hasil.answer == agent_core.REFUSAL_SENTENCE and hasil.citations_valid is True


def test_demo_menjawab_dokumen_dengan_sitasi_dari_potongan_yang_diambil(buat, dunia):
    rt = buat()
    rt.start()
    hasil = rt.ask("Bagaimana aturan suhu ruang pendingin?")
    assert hasil.citations_valid is True and "[SOP-03, Bab 2]" in hasil.answer
    assert "Suhu ruang pendingin wajib 2-8 derajat Celsius." in hasil.answer
    assert [s["dikutip"] for s in agent_core.kumpulkan_sumber(hasil)] == [True]


def test_demo_mengoreksi_diri_saat_jadwal_tidak_layak(buat):
    server = FastMCP("jadwal")

    @server.tool()
    def buat_jadwal_shift(n_hari: int = 5, slot_per_shift: int = 1) -> Dict[str, Any]:
        """Jadwal."""
        if slot_per_shift > 2:
            return {"ok": False, "kode": "TIDAK_LAYAK", "pesan": "Sen butuh 9 staf berbeda, hanya 7 tersedia.",
                    "saran": "Kurangi slot_per_shift."}
        return {"ok": True, "jadwal": [{"hari": 0, "shift": "M", "staf": ["A"]}] * 3}

    @server.tool()
    def periksa_aturan_forklift(jadwal: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Periksa."""
        return {"ok": True, "patuh": False, "jumlah_shift_diperiksa": 3, "jumlah_melanggar": 3}

    rt = buat(mcp_target=lambda: server)
    rt.start()
    hasil = rt.ask("Buatkan jadwal shift 5 hari dengan 3 staf per shift.")
    assert [s.action_input.get("slot_per_shift") for s in hasil.trace if s.action == "buat_jadwal_shift"] == [3, 2]
    assert "3 staf per shift tidak layak" in hasil.answer and "3 dari 3 shift belum memiliki operator forklift" in hasil.answer


# --- transkrip dan server stdio sungguhan --------------------------------------------------------

def test_simpan_transkrip_memakai_nama_unik_per_sesi_dan_giliran(buat, tmp_path):
    rt = buat()
    rt.start()
    hasil = rt.ask("Q", llm=_pakai_stok())
    pertama = rt.simpan_transkrip(hasil, "sesi/abc 1")
    kedua = rt.simpan_transkrip(hasil, "sesi/abc 1")
    lain = rt.simpan_transkrip(hasil, "sesi-lain")
    nama = [p[0].name for p in (pertama, kedua, lain)]
    assert nama == ["sesi_abc_1_g001.json", "sesi_abc_1_g002.json", "sesi-lain_g001.json"]
    assert all(p.exists() for pasangan in (pertama, kedua, lain) for p in pasangan)
    assert pertama[0].parent == tmp_path / "dashboard"


def test_server_stdio_sungguhan_dipakai_ulang_oleh_dua_pertanyaan_demo(buat, dunia, tmp_path):
    db = tmp_path / "gudang.db"

    def transport():
        dunia.target += 1
        return PythonStdioTransport(agent_core.DEFAULT_MCP_SERVER_PATH, args=["--db", str(db)], keep_alive=False)

    rt = buat(mcp_target=transport)
    s = rt.start()
    assert s["mcp"]["status"] == "connected" and s["mcp"]["count"] == 9
    stok = rt.ask("Berapa stok SKU-M003?")
    rute = rt.ask("Berapa jarak rute dari DOCK_IN ke R15?")
    assert stok.stopped_reason == rute.stopped_reason == "final_answer"
    assert "100 unit" in stok.answer and "22.5 meter" in rute.answer
    assert dunia.target == 1  # satu proses server untuk dua pertanyaan
    alat = rt.status()["alat"]
    assert alat["cek_stok"]["dipanggil"] == 1 and alat["hitung_rute"]["dipanggil"] == 1


# --- start tanpa menunggu --------------------------------------------------------------------

def test_start_tanpa_menunggu_langsung_kembali_status_memuat_dan_ask_dini_dijawab_pesan_jelas(buat, dunia):
    lepas = threading.Event()

    def kb_lambat():
        lepas.wait(15)
        return dunia.kb_loader()

    rt = buat(kb_loader=kb_lambat)
    mulai = time.perf_counter()
    s = rt.start(tunggu=False)
    assert time.perf_counter() - mulai < 3          # tidak menunggu pemuatan KB
    assert s["runtime"]["status"] == "berjalan" and s["runtime"]["siap"] is False
    assert s["kb"]["status"] == "memuat"
    assert rt.tunggu_siap(0.1) is False

    dini = rt.ask("Berapa stok SKU-E001?")          # datang sebelum siap: tidak menggantung dan tidak melempar
    assert dini.stopped_reason == "GALAT_RUNTIME" and "masih disiapkan" in dini.answer

    lepas.set()
    assert rt.tunggu_siap(20) is True
    akhir = rt.status()
    assert akhir["runtime"]["siap"] is True and akhir["kb"]["status"] == "siap" and akhir["mcp"]["status"] == "connected"
    assert akhir["startup_ms"]["total_ms"] >= akhir["startup_ms"]["kb_muat_ms"]
    assert rt.ask("Berapa stok SKU-E001?").stopped_reason == "final_answer"
    assert dunia.kb == 1


def test_shutdown_saat_masih_memuat_tidak_menggantung(buat, dunia):
    lepas = threading.Event()
    rt = buat(kb_loader=lambda: (lepas.wait(15), dunia.kb_loader())[1])
    rt.start(tunggu=False)
    t0 = time.perf_counter()
    lepas.set()
    rt.shutdown()
    assert time.perf_counter() - t0 < 5  # sebelumnya tertutup oleh batas join; kini harus segera
    assert rt.status()["runtime"]["status"] == "berhenti"


# --- log jejak ------------------------------------------------------------------------------------

def test_runtime_mencatat_log_jejak_dengan_id_sesi_dari_pemanggil(buat, tmp_path):
    from observabilitas import JejakLog

    rekaman: List[Dict[str, Any]] = []
    rt = buat(jejak_log=JejakLog(tmp_path / "log", pendengar=rekaman.append))
    rt.start()
    rt.ask("Q1", llm=_pakai_stok("SKU-001"), sesi_id="sesi-A")
    rt.ask("Q2", llm=_jawab(), sesi_id="sesi-B")
    per_sesi = {s: [r for r in rekaman if r["sesi"] == s] for s in ("sesi-A", "sesi-B")}
    assert [r["komponen"] for r in per_sesi["sesi-A"]] == ["llm", "mcp", "llm", "giliran"]
    assert [r["komponen"] for r in per_sesi["sesi-B"]] == ["llm", "giliran"]
    assert len({r["giliran"] for r in per_sesi["sesi-A"]}) == 1 and len(rekaman) == 6
    assert next(tmp_path.joinpath("log").glob("trace-*.jsonl")).read_text(encoding="utf-8").count("\n") == 6


def test_runtime_tanpa_jejak_log_tidak_menulis_apa_pun(buat, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rt = buat()
    rt.start()
    assert rt.ask("Q", llm=_jawab()).stopped_reason == "final_answer"
    assert not (tmp_path / "results").exists()
