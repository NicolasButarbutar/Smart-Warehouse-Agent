"""Pengujian server alat MCP melalui klien fastmcp (tanpa jaringan)."""

import asyncio
import subprocess
import sys
from pathlib import Path

import pytest
from fastmcp import Client
from fastmcp.client.transports import PythonStdioTransport

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))

import mcp_server  # noqa: E402
from data_loader import load_inventory, load_orders  # noqa: E402

NAMA_ALAT = {"cari_sku", "cek_stok", "daftar_item_rak", "status_pesanan", "daftar_pesanan",
             "hitung_rute", "usulkan_rak", "buat_jadwal_shift", "periksa_aturan_forklift"}
OPERATOR = "Galih Wibowo Tambunan"


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    return tmp_path_factory.mktemp("mcp") / "gudang.db"


@pytest.fixture(scope="module")
def server(db):
    return mcp_server.buat_server(db)


def panggil(server, alat, argumen=None):
    async def jalan():
        async with Client(server) as klien:
            hasil = await klien.call_tool(alat, argumen or {}, raise_on_error=False)
            assert not hasil.is_error, hasil.content  # galat harus berupa data, bukan exception
            return hasil.structured_content

    return asyncio.run(jalan())


def daftar_alat(server):
    async def jalan():
        async with Client(server) as klien:
            return await klien.list_tools()

    return {a.name: a for a in asyncio.run(jalan())}


# --- Skema -------------------------------------------------------------------

def test_semua_alat_terdaftar_dengan_deskripsi_dan_skema(server):
    alat = daftar_alat(server)
    assert set(alat) == NAMA_ALAT
    assert all(a.description for a in alat.values())
    assert alat["cek_stok"].inputSchema["properties"]["sku"]["pattern"] == r"^SKU-[A-Z]\d{3}$"
    assert alat["hitung_rute"].inputSchema["properties"]["algoritma"]["enum"] == ["astar", "ucs"]
    assert alat["buat_jadwal_shift"].inputSchema["properties"]["n_hari"]["maximum"] == 7


def test_pilihan_kategori_sama_dengan_data():
    assert set(mcp_server.KATEGORI.__args__) == {i["kategori"] for i in load_inventory()}


# --- Pemanggilan sukses ------------------------------------------------------

def test_cek_stok(server):
    hasil = panggil(server, "cek_stok", {"sku": "SKU-M003"})
    assert hasil["ok"] and hasil["lokasi_rak"] == "R15" and hasil["cold"] is True


def test_cari_sku_dengan_filter(server):
    hasil = panggil(server, "cari_sku", {"cold": True})
    assert hasil["jumlah"] == 5 and all(b["cold"] for b in hasil["barang"])
    assert panggil(server, "cari_sku", {"kata_kunci": "susu"})["jumlah"] >= 1
    assert panggil(server, "cari_sku")["jumlah"] == 30


@pytest.mark.parametrize("kata", ["%", "_", "' OR 1=1 --"])
def test_cari_sku_karakter_khusus_dibaca_harfiah(server, kata):
    hasil = panggil(server, "cari_sku", {"kata_kunci": kata})
    assert hasil["ok"] and hasil["jumlah"] == 0 and hasil["saran"]


def test_daftar_item_rak(server):
    hasil = panggil(server, "daftar_item_rak", {"rak_id": "R15"})
    assert hasil["rak_dingin"] and "SKU-M003" in {b["sku"] for b in hasil["barang"]}


def test_pesanan(server):
    menunggu = panggil(server, "daftar_pesanan", {"status": "menunggu"})
    assert menunggu["jumlah"] == sum(o["status"] == "menunggu" for o in load_orders())
    satu = panggil(server, "status_pesanan", {"id_pesanan": menunggu["pesanan"][0]["id_pesanan"]})
    assert satu["ok"] and satu["status"] == "menunggu"
    assert not {"biaya_rute", "biaya_rute_tercatat", "rute_rekomendasi"} & set(satu)


def test_hitung_rute_memakai_graf_bukan_biaya_tercatat(server):
    argumen = {"start": "DOCK_IN", "goal": "R16"}
    astar = panggil(server, "hitung_rute", argumen)
    ucs = panggil(server, "hitung_rute", argumen | {"algoritma": "ucs"})
    assert astar["biaya_meter"] == ucs["biaya_meter"] == 23.0  # dataset mencatat 27.5
    assert astar["path"][0] == "DOCK_IN" and astar["path"][-1] == "R16"
    assert astar["nodes_expanded"] < ucs["nodes_expanded"]


def test_usulkan_rak(server):
    dingin = panggil(server, "usulkan_rak", {"sku": "SKU-C001"})
    assert dingin["rak_usulan"] == "R16" and not dingin["perlu_pindah"]
    cepat = panggil(server, "usulkan_rak", {"sku": "SKU-E002"})
    assert cepat["rak_usulan"] == "R07" and cepat["biaya_ke_dock_out_usulan"] == 7.0
    lambat = panggil(server, "usulkan_rak", {"sku": "SKU-E001"})
    assert lambat["rak_usulan"] == lambat["rak_saat_ini"]


def test_usulkan_rak_memisahkan_rak_dingin(server):
    for barang in load_inventory():
        hasil = panggil(server, "usulkan_rak", {"sku": barang["sku"]})
        assert (hasil["rak_usulan"] in ("R15", "R16")) == barang["membutuhkan_cold_storage"]


# --- Galat terstruktur -------------------------------------------------------

@pytest.mark.parametrize("alat,argumen,kode,saran", [
    ("cek_stok", {"sku": "sku-e001"}, "FORMAT_SALAH", "SKU-E001"),
    ("cek_stok", {"sku": "SKU-E01"}, "FORMAT_SALAH", "SKU-E001"),
    ("cek_stok", {"sku": "SKU-E999"}, "TIDAK_DITEMUKAN", ""),
    ("usulkan_rak", {"sku": "SKU-Z001"}, "TIDAK_DITEMUKAN", ""),
    ("daftar_item_rak", {"rak_id": "RO5"}, "FORMAT_SALAH", "maksud Anda: R05."),
    ("daftar_item_rak", {"rak_id": "R17"}, "FORMAT_SALAH", ""),
    ("hitung_rute", {"start": "DOCK_IN", "goal": "RO5"}, "TIDAK_DITEMUKAN", "maksud Anda: R05."),
    ("hitung_rute", {"start": "dock in", "goal": "R05"}, "TIDAK_DITEMUKAN", "DOCK_IN"),
    ("status_pesanan", {"id_pesanan": "ORD-1"}, "FORMAT_SALAH", ""),
    ("status_pesanan", {"id_pesanan": "ORD-20261001-009"}, "TIDAK_DITEMUKAN", "ORD-2026"),
    ("cek_stok", {"sku": 123}, "TIPE_SALAH", ""),
    ("cari_sku", {"cold": "ya"}, "TIPE_SALAH", ""),
    ("buat_jadwal_shift", {"n_hari": "5"}, "TIPE_SALAH", ""),
    ("buat_jadwal_shift", {"n_hari": 8}, "DI_LUAR_BATAS", ""),
    ("buat_jadwal_shift", {"maks_jam": 7}, "DI_LUAR_BATAS", ""),
    ("buat_jadwal_shift", {"slot_per_shift": 4}, "DI_LUAR_BATAS", ""),
    ("cari_sku", {"turnover": "cepat"}, "NILAI_TIDAK_VALID", "fast"),
    ("cek_stok", {}, "ARGUMEN_KURANG", "sku"),
    ("cek_stok", {"sku": "SKU-E001", "gudang": "A"}, "ARGUMEN_TIDAK_DIKENAL", "gudang"),
    ("periksa_aturan_forklift", {"jadwal": []}, "DI_LUAR_BATAS", ""),
    ("periksa_aturan_forklift", {"jadwal": "semua"}, "TIPE_SALAH", ""),
    ("hapus_stok", {}, "ALAT_TIDAK_DIKENAL", ""),
])
def test_galat_terstruktur(server, alat, argumen, kode, saran):
    hasil = panggil(server, alat, argumen)
    assert set(hasil) == {"ok", "kode", "pesan", "saran"}
    assert hasil["ok"] is False and hasil["kode"] == kode
    assert saran in hasil["saran"] and hasil["saran"]


def test_kesalahan_internal_tidak_membocorkan_rincian(server, monkeypatch):
    def meledak(*_args):
        raise RuntimeError("rahasia-internal")

    monkeypatch.setattr(mcp_server, "a_star_search", meledak)
    hasil = panggil(server, "hitung_rute", {"start": "DOCK_IN", "goal": "R01"})
    assert hasil["kode"] == "KESALAHAN_INTERNAL" and "rahasia-internal" not in str(hasil)


# --- Penjadwalan -------------------------------------------------------------

@pytest.mark.parametrize("slot", [1, 2])
def test_jadwal_valid_dan_terurut(server, slot):
    hasil = panggil(server, "buat_jadwal_shift", {"slot_per_shift": slot})
    assert hasil["ok"] and hasil["verifikasi"] == {"valid": True, "pelanggaran": {}}
    assert [(e["hari"], e["shift"]) for e in hasil["jadwal"]] == [
        (h, s) for h in range(5) for s in "MAN"]
    assert all(len(e["staf"]) == slot and e["staf"] == sorted(e["staf"]) for e in hasil["jadwal"])


@pytest.mark.parametrize("argumen", [
    {"n_hari": 7, "slot_per_shift": 2, "maks_jam": 40},  # kapasitas jam kurang
    {"slot_per_shift": 3},                               # kurang staf berbeda per hari
])
def test_jadwal_mustahil_ditolak_oleh_pra_cek(server, monkeypatch, argumen):
    monkeypatch.setattr(mcp_server, "build_shift_scheduling_csp",
                        lambda **_: pytest.fail("solver tidak boleh dijalankan"))
    assert panggil(server, "buat_jadwal_shift", argumen)["kode"] == "TIDAK_LAYAK"


def test_tenggat_solver(server, monkeypatch):
    monkeypatch.setattr(mcp_server, "BATAS_WAKTU_SOLVER", -1.0)
    hasil = panggil(server, "buat_jadwal_shift")
    assert hasil["kode"] == "WAKTU_HABIS" and "BUKAN" in hasil["saran"]


# --- Aturan forklift ---------------------------------------------------------

def test_forklift_mendeteksi_pelanggaran(server):
    jadwal = [{"hari": 0, "shift": "M", "staf": ["S07"]},
              {"hari": 0, "shift": "A", "staf": ["Andi Kurniawan"]}]
    hasil = panggil(server, "periksa_aturan_forklift", {"jadwal": jadwal})
    assert not hasil["patuh"] and hasil["jumlah_shift_diperiksa"] == 2
    assert [(s["hari"], s["shift"]) for s in hasil["shift_melanggar"]] == [(0, "A")]


def test_forklift_patuh_dan_slot_terpisah_digabung(server):
    jadwal = [{"hari": 0, "shift": "M", "staf": ["Andi Kurniawan"]},
              {"hari": 0, "shift": "M", "staf": [OPERATOR]}]
    hasil = panggil(server, "periksa_aturan_forklift", {"jadwal": jadwal})
    assert hasil["patuh"] and hasil["jumlah_shift_diperiksa"] == 1


def test_forklift_menerima_keluaran_penjadwal(server):
    jadwal = panggil(server, "buat_jadwal_shift")["jadwal"]
    hasil = panggil(server, "periksa_aturan_forklift", {"jadwal": jadwal})
    # Satu operator hanya bisa mengisi 5 dari 15 shift, jadi aturan mustahil terpenuhi.
    assert not hasil["patuh"] and hasil["jumlah_melanggar"] >= 10


def test_forklift_staf_tidak_dikenal(server):
    jadwal = [{"hari": 0, "shift": "M", "staf": ["Galih Wibowo"]}]
    hasil = panggil(server, "periksa_aturan_forklift", {"jadwal": jadwal})
    assert hasil["kode"] == "TIDAK_DITEMUKAN" and OPERATOR in hasil["saran"]


# --- Proses server -----------------------------------------------------------

def test_server_tidak_memuat_pustaka_berat(db):
    kode = (f"import sys; sys.path.insert(0, {str(SRC)!r}); import mcp_server; "
            f"mcp_server.buat_server({str(db)!r}); "
            "print(sorted({'torch', 'sentence_transformers', 'chromadb'} & set(sys.modules)))")
    # timeout: anak proses yang menggantung gagal dan dimatikan, bukan menahan seluruh rangkaian tes
    keluaran = subprocess.run([sys.executable, "-c", kode], capture_output=True, text=True,
                              check=True, timeout=45).stdout
    assert keluaran.strip() == "[]"


def test_transport_stdio(db):
    # keep_alive=False: proses server ikut berhenti saat klien ditutup (bawaannya dibiarkan hidup)
    transport = PythonStdioTransport(SRC / "mcp_server.py", args=["--db", str(db)], keep_alive=False)

    async def jalan():
        async with Client(transport) as klien:
            return (await klien.call_tool("cek_stok", {"sku": "SKU-E001"})).structured_content

    async def dengan_batas():
        return await asyncio.wait_for(jalan(), timeout=45)

    assert asyncio.run(dengan_batas())["ok"] is True
