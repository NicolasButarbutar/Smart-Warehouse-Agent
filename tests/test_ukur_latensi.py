"""Pengujian scripts/ukur_latensi.py dengan data tiruan: persentil, biaya, agregasi, resume, dan henti saat kuota habis.
Skrip tidak dijalankan terhadap Gemini; tidak ada panggilan jaringan."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import ukur_latensi as ul  # noqa: E402

import agent_core  # noqa: E402

TARIF = {"masuk": 0.30, "keluar": 2.50}


# --- persentil dan ringkasan --------------------------------------------------------------------

def test_persentil_interpolasi_linear_seperti_numpy():
    nilai = list(range(1, 11))
    assert ul.persentil(nilai, 50) == pytest.approx(5.5)
    assert ul.persentil(nilai, 95) == pytest.approx(9.55)
    assert ul.persentil(nilai, 0) == 1 and ul.persentil(nilai, 100) == 10
    assert ul.persentil([7], 95) == 7
    assert ul.persentil([30, 10, 20], 50) == 20            # urutan masukan tidak berpengaruh
    assert ul.persentil([], 50) is None
    assert ul.persentil([100, 200], 95) == pytest.approx(195)


@pytest.mark.parametrize("p", [-1, 100.5])
def test_persentil_di_luar_rentang_ditolak(p):
    with pytest.raises(ValueError):
        ul.persentil([1, 2, 3], p)


def test_ringkas_durasi():
    s = ul.ringkas_durasi([100, 200, 300, 400, 1000])
    assert (s["n"], s["rata2"], s["p50"], s["maks"]) == (5, 400, 300, 1000)
    assert s["p95"] == pytest.approx(880)
    assert ul.ringkas_durasi([]) == {"n": 0, "rata2": None, "p50": None, "p95": None, "maks": None}


# --- biaya ---------------------------------------------------------------------------------------

def test_biaya_menghitung_token_berpikir_sebagai_keluaran_per_juta_token():
    # 1.000.000 masuk x 0,30 + (400.000 keluar + 100.000 berpikir) x 2,50 = 0,30 + 1,25
    assert ul.hitung_biaya(1_000_000, 400_000, 100_000, TARIF) == pytest.approx(1.55)
    assert ul.hitung_biaya(2_000, 500, 300, TARIF) == pytest.approx((2000 * 0.30 + 800 * 2.50) / 1e6)
    assert ul.hitung_biaya(None, None, None, TARIF) == 0.0


@pytest.mark.parametrize("tarif", [None, {}, {"masuk": None, "keluar": None}, {"masuk": 0.3, "keluar": None}])
def test_biaya_tidak_dihitung_bila_tarif_tidak_lengkap(tarif):
    assert ul.hitung_biaya(1000, 1000, 1000, tarif) is None


def test_tarif_flash_lite_bersumber_dan_flash_biasa_dibiarkan_kosong():
    assert ul.TARIF_PER_JUTA_TOKEN["gemini-3.5-flash-lite"] == {"masuk": 0.30, "keluar": 2.50}
    assert ul.TARIF_PER_JUTA_TOKEN["gemini-3.5-flash"] == {"masuk": None, "keluar": None}
    assert ul.SUMBER_TARIF.startswith("https://ai.google.dev/gemini-api/docs/pricing") and ul.TANGGAL_TARIF
    sumber = (ROOT / "scripts" / "ukur_latensi.py").read_text(encoding="utf-8")
    assert "https://ai.google.dev/gemini-api/docs/pricing" in sumber.split("TARIF_PER_JUTA_TOKEN")[0]


def test_opsi_tarif_menimpa_konstanta_dan_model_asing_tanpa_tarif():
    assert ul.pilih_tarif("gemini-3.5-flash-lite", None, None) == {"masuk": 0.30, "keluar": 2.50}
    assert ul.pilih_tarif("gemini-3.5-flash-lite", 0.1, None) == {"masuk": 0.1, "keluar": 2.50}
    assert ul.pilih_tarif("gemini-3.5-flash", 1.0, 5.0) == {"masuk": 1.0, "keluar": 5.0}
    assert ul.pilih_tarif("model-lain", None, None) == {"masuk": None, "keluar": None}


# --- agregasi --------------------------------------------------------------------------------------

def _catatan(id_: str, e2e: int, llm: List[int], retrieval: List[int] = (), mcp: Dict[str, int] = None,
             status: str = ul.STATUS_SELESAI, masuk: int = 1000, keluar: int = 100, berpikir: int = 50) -> Dict[str, Any]:
    komponen = [{"komponen": "llm", "nama": "m", "durasi_ms": d, "status": "ok"} for d in llm]
    komponen += [{"komponen": "retrieval", "nama": "cari_dokumen", "durasi_ms": d, "status": "ok"} for d in retrieval]
    komponen += [{"komponen": "mcp", "nama": n, "durasi_ms": d, "status": "ok"} for n, d in (mcp or {}).items()]
    return {"id": id_, "status": status, "durasi_total_ms": e2e, "komponen": komponen, "alat": [],
            "token_masuk": masuk, "token_keluar": keluar, "token_berpikir": berpikir}


def test_agregasi_menghitung_p50_p95_per_komponen_end_to_end_token_dan_biaya():
    hasil = [
        _catatan("A", 1000, [400, 500], retrieval=[100], mcp={"cek_stok": 20}),
        _catatan("B", 2000, [800], mcp={"cek_stok": 40, "hitung_rute": 10}),
        _catatan("C", 3000, [1200, 1000, 900]),
        _catatan("D", 9999, [9999], status=ul.STATUS_GALAT),        # tidak ikut statistik
        _catatan("E", 8888, [8888], status=ul.STATUS_KUOTA),
    ]
    r = ul.agregasi(hasil, TARIF)
    assert (r["kueri_selesai"], r["kueri_galat"], r["kueri_kuota_habis"]) == (3, 1, 1)
    assert (r["end_to_end"]["n"], r["end_to_end"]["p50"], r["end_to_end"]["rata2"]) == (3, 2000, 2000)
    assert r["end_to_end"]["p95"] == pytest.approx(2900)
    llm = r["komponen"]["llm"]
    assert llm["n"] == 6 and llm["p50"] == pytest.approx(850) and llm["maks"] == 1200
    assert llm["p95"] == pytest.approx(ul.persentil([400, 500, 800, 1200, 1000, 900], 95))
    assert r["komponen"]["retrieval"]["n"] == 1 and r["komponen"]["mcp"]["n"] == 3
    assert r["komponen"]["mcp:cek_stok"]["rata2"] == 30 and r["komponen"]["mcp:hitung_rute"]["n"] == 1
    assert list(r["komponen"])[:3] == ["llm", "retrieval", "mcp"]
    assert r["token_rata2"] == {"masuk": 1000, "keluar": 100, "berpikir": 50}
    satu = (1000 * 0.30 + 150 * 2.50) / 1e6
    assert r["biaya_usd"]["per_kueri_rata2"] == pytest.approx(satu) and r["biaya_usd"]["total"] == pytest.approx(3 * satu)


def test_agregasi_tanpa_tarif_tidak_menghitung_biaya_dan_tanpa_data_tidak_error():
    r = ul.agregasi([_catatan("A", 1000, [500])], {"masuk": None, "keluar": None})
    assert r["biaya_usd"] == {"per_kueri_rata2": None, "total": None, "dihitung": False}
    kosong = ul.agregasi([])
    assert kosong["kueri_selesai"] == 0 and kosong["end_to_end"]["n"] == 0 and kosong["komponen"] == {}


def test_susun_hasil_dari_agent_result_dan_rekaman_log():
    kueri = {"id": "L01", "kategori": "stok", "pertanyaan": "Q"}
    hasil = agent_core.AgentResult(question="Q", answer="jawaban", tools_used=["cek_stok"], model="m",
                                   token_masuk=10, token_keluar=2, token_berpikir=1, durasi_ms=999)
    rekaman = [{"komponen": "llm", "nama": "m", "durasi_ms": 300, "status": "ok"},
               {"komponen": "mcp", "nama": "cek_stok", "durasi_ms": 25, "status": "ok"},
               {"komponen": "giliran", "nama": "end_to_end", "durasi_ms": 410, "langkah": 2, "status": "ok"}]
    c = ul.susun_hasil(kueri, hasil, rekaman)
    assert (c["status"], c["durasi_total_ms"], c["langkah"], c["alat"]) == ("selesai", 410, 2, ["cek_stok"])
    assert [(k["komponen"], k["durasi_ms"]) for k in c["komponen"]] == [("llm", 300), ("mcp", 25)]   # giliran bukan komponen
    assert (c["token_masuk"], c["token_keluar"], c["token_berpikir"], c["jawaban_panjang"]) == (10, 2, 1, len("jawaban"))


def test_susun_hasil_membedakan_galat_biasa_dan_kuota_habis():
    kueri = {"id": "L01", "pertanyaan": "Q"}
    galat = agent_core.AgentResult(question="Q", answer="x", stopped_reason="GALAT_MCP")
    assert ul.susun_hasil(kueri, galat, [])["status"] == ul.STATUS_GALAT
    kuota = agent_core.AgentResult(question="Q", answer="x", stopped_reason="GALAT_LLM", trace=[
        agent_core.TraceStep(step=1, thought=None, observation={"ok": False, "kode": "GALAT_LLM", "kode_detail": "KUOTA_HABIS"})])
    assert ul.susun_hasil(kueri, kuota, [])["status"] == ul.STATUS_KUOTA
    lain = agent_core.AgentResult(question="Q", answer="x", stopped_reason="GALAT_LLM", trace=[
        agent_core.TraceStep(step=1, thought=None, observation={"ok": False, "kode_detail": "KONEKSI_BERMASALAH"})])
    assert ul.susun_hasil(kueri, lain, [])["status"] == ul.STATUS_GALAT


# --- dataset kueri -----------------------------------------------------------------------------------

def test_dataset_kueri_latensi_berisi_12_sampai_15_kueri_campuran():
    daftar = ul.muat_kueri(ul.DATA_KUERI)
    assert 12 <= len(daftar) <= 15
    assert len({k["id"] for k in daftar}) == len(daftar)
    kategori = {k["kategori"] for k in daftar}
    assert {"stok", "rute", "sop", "ood"} <= kategori
    assert all(k["pertanyaan"].strip().endswith(("?", ".")) for k in daftar)


def test_muat_kueri_menolak_data_tidak_lengkap_atau_id_ganda(tmp_path: Path):
    berkas = tmp_path / "k.json"
    berkas.write_text(json.dumps({"kueri": [{"id": "A", "pertanyaan": " "}]}), encoding="utf-8")
    with pytest.raises(ValueError):
        ul.muat_kueri(berkas)
    berkas.write_text(json.dumps([{"id": "A", "pertanyaan": "x"}, {"id": "A", "pertanyaan": "y"}]), encoding="utf-8")
    with pytest.raises(ValueError):
        ul.muat_kueri(berkas)


# --- jalannya pengukuran: simpan, resume, kuota ---------------------------------------------------------

KUERI = [{"id": f"L0{i}", "kategori": "stok", "pertanyaan": f"Pertanyaan {i}?"} for i in range(1, 5)]


class AskTiruan:
    """ask() tiruan: mengisi `rekaman` seperti pendengar JejakLog dan mengembalikan AgentResult."""

    def __init__(self, rekaman: List[Dict[str, Any]], gagal: Dict[str, str] = None) -> None:
        self.rekaman, self.gagal, self.dipanggil = rekaman, gagal or {}, []

    def __call__(self, pertanyaan: str, sesi_id: str = "") -> agent_core.AgentResult:
        self.dipanggil.append(sesi_id)
        kode = self.gagal.get(sesi_id.removeprefix("ukur-"))
        self.rekaman.append({"komponen": "llm", "nama": "m", "durasi_ms": 100, "status": "ok"})
        self.rekaman.append({"komponen": "giliran", "nama": "end_to_end", "durasi_ms": 150, "langkah": 1})
        if kode == "kuota":
            return agent_core.AgentResult(question=pertanyaan, answer="x", stopped_reason="GALAT_LLM", trace=[
                agent_core.TraceStep(step=1, thought=None, observation={"kode_detail": "KUOTA_HABIS"})])
        if kode == "galat":
            return agent_core.AgentResult(question=pertanyaan, answer="x", stopped_reason="GALAT_MCP")
        return agent_core.AgentResult(question=pertanyaan, answer="jawaban", token_masuk=1000, token_keluar=100,
                                      token_berpikir=0, durasi_ms=150)


def _jalan(tmp_path: Path, ask: AskTiruan, rekaman, hasil_awal=(), kueri=KUERI):
    pesan: List[str] = []
    jeda: List[float] = []
    hasil, status = ul.jalankan_pengukuran(kueri, ask, rekaman, {"model": "gemini-3.5-flash-lite"}, tmp_path / "eval", TARIF,
                                           hasil_awal=hasil_awal, jeda_detik=3, tidur=jeda.append, cetak=pesan.append)
    return hasil, status, jeda, pesan


def test_semua_kueri_selesai_disimpan_ke_json_dan_md_dengan_p50_p95(tmp_path: Path):
    rekaman: List[Dict[str, Any]] = []
    hasil, status, jeda, _ = _jalan(tmp_path, AskTiruan(rekaman), rekaman)
    assert status == "selesai" and [h["id"] for h in hasil] == ["L01", "L02", "L03", "L04"]
    assert jeda == [3, 3, 3]                               # jeda di antara kueri, bukan sebelum yang pertama
    data = json.loads((tmp_path / "eval" / "latensi.json").read_text(encoding="utf-8"))
    assert data["meta"]["status"] == "selesai" and data["meta"]["jumlah_kueri"] == 4
    assert data["meta"]["tarif"]["masuk"] == 0.30 and data["meta"]["tarif"]["tanggal"] == ul.TANGGAL_TARIF
    assert data["ringkasan"]["end_to_end"]["p50"] == 150 and data["ringkasan"]["komponen"]["llm"]["n"] == 4
    assert data["ringkasan"]["biaya_usd"]["dihitung"] is True
    md = (tmp_path / "eval" / "latensi.md").read_text(encoding="utf-8")
    assert "# Hasil Pengukuran Latensi" in md and "| **end-to-end** | 4 |" in md and "p95" in md and "Estimasi biaya" in md


def test_kuota_habis_menghentikan_dengan_rapi_dan_resume_melanjutkan_tanpa_mengulang(tmp_path: Path):
    rekaman: List[Dict[str, Any]] = []
    ask = AskTiruan(rekaman, gagal={"L03": "kuota"})
    hasil, status, _, pesan = _jalan(tmp_path, ask, rekaman)
    assert status == "berhenti_kuota" and ask.dipanggil == ["ukur-L01", "ukur-L02", "ukur-L03"]   # L04 tidak dicoba
    assert [h["status"] for h in hasil] == ["selesai", "selesai", "kuota_habis"]
    assert any("--resume" in p for p in pesan)
    data = json.loads((tmp_path / "eval" / "latensi.json").read_text(encoding="utf-8"))
    assert data["meta"]["status"] == "berhenti_kuota" and data["ringkasan"]["kueri_selesai"] == 2

    ask2 = AskTiruan(rekaman)                                       # kuota pulih
    hasil2, status2, jeda2, _ = _jalan(tmp_path, ask2, rekaman, hasil_awal=data["hasil"])
    assert status2 == "selesai" and ask2.dipanggil == ["ukur-L03", "ukur-L04"]    # L01 dan L02 dilewati
    assert [h["status"] for h in hasil2] == ["selesai"] * 4 and jeda2 == [3]


def test_kueri_galat_biasa_diulang_saat_resume_dan_tidak_ikut_statistik(tmp_path: Path):
    rekaman: List[Dict[str, Any]] = []
    hasil, status, _, _ = _jalan(tmp_path, AskTiruan(rekaman, gagal={"L02": "galat"}), rekaman)
    assert status == "selesai_dengan_galat" and [h["status"] for h in hasil][1] == "galat"
    assert ul.agregasi(hasil, TARIF)["kueri_selesai"] == 3
    ask = AskTiruan(rekaman)
    hasil2, status2, _, _ = _jalan(tmp_path, ask, rekaman, hasil_awal=hasil)
    assert ask.dipanggil == ["ukur-L02"] and status2 == "selesai"


def test_ctrl_c_menyimpan_hasil_dan_menandai_terhenti(tmp_path: Path):
    rekaman: List[Dict[str, Any]] = []

    def ask(pertanyaan: str, sesi_id: str = ""):
        if sesi_id.endswith("L02"):
            raise KeyboardInterrupt
        return AskTiruan(rekaman)(pertanyaan, sesi_id)

    hasil, status, _, _ = _jalan(tmp_path, ask, rekaman)
    assert status == "terhenti" and [h["id"] for h in hasil] == ["L01"]
    assert json.loads((tmp_path / "eval" / "latensi.json").read_text(encoding="utf-8"))["meta"]["status"] == "terhenti"


def test_rekaman_dikosongkan_sebelum_tiap_kueri_agar_komponen_tidak_bercampur(tmp_path: Path):
    rekaman: List[Dict[str, Any]] = []
    hasil, _, _, _ = _jalan(tmp_path, AskTiruan(rekaman), rekaman)
    assert all(len(h["komponen"]) == 1 for h in hasil)


def test_laporan_tanpa_tarif_menyatakan_biaya_tidak_dihitung(tmp_path: Path):
    ul.tulis_hasil(tmp_path, {"model": "gemini-3.5-flash", "status": "selesai"}, [_catatan("A", 1000, [500])],
                   {"masuk": None, "keluar": None})
    md = (tmp_path / "latensi.md").read_text(encoding="utf-8")
    assert "Biaya tidak dihitung" in md and "Estimasi biaya" not in md


# --- baris perintah ------------------------------------------------------------------------------------

def test_main_tanpa_kunci_api_berhenti_tanpa_menulis_apa_pun(capsys, tmp_path: Path):
    assert ul.main(["--keluaran", str(tmp_path)]) == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err and not list(tmp_path.iterdir())
