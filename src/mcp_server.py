"""Server alat MCP gudang (fastmcp 2.x, transport stdio).

    uv run python src/mcp_server.py

Seluruh alat hanya membaca data. Hasil sukses berbentuk {"ok": true, ...}; galat
selalu berbentuk {"ok": false, "kode": ..., "pesan": ..., "saran": ...} agar agen
dapat memperbaiki argumennya sendiri. Modul ini sengaja tidak mengimpor basis
pengetahuan M3, sehingga server ringan (tanpa torch/sentence-transformers).
"""

from __future__ import annotations

import argparse
import difflib
import json
import logging
import re
import time
from pathlib import Path
from typing import Annotated, Any, Dict, Iterable, List, Literal, Optional

from fastmcp import FastMCP
from fastmcp.exceptions import NotFoundError
from fastmcp.server.middleware import Middleware, MiddlewareContext
from fastmcp.tools.tool import ToolResult
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError

from data_loader import LAYOUT_FILE, load_warehouse_graph
from solver import DAY_NAMES, ShiftType, build_shift_scheduling_csp
from warehouse_db import DB_PATH, bangun_db, kueri
from warehouse_search import a_star_search, uniform_cost_search

log = logging.getLogger("gudang.mcp")

BATAS_WAKTU_SOLVER = 10.0  # detik
JAM_PER_SHIFT = 8
URUTAN_SHIFT = ("M", "A", "N")
DOCK_KIRIM = "DOCK_OUT"
JABATAN_FORKLIFT = "Operator Forklift"

KATEGORI = Literal["Elektronik", "Makanan & Minuman", "Pakaian", "Perlengkapan RT"]

Sku = Annotated[str, Field(pattern=r"^SKU-[A-Z]\d{3}$", description="Kode barang, mis. SKU-E001")]
RakId = Annotated[str, Field(pattern=r"^R(0[1-9]|1[0-6])$", description="ID rak R01 sampai R16")]
IdPesanan = Annotated[str, Field(pattern=r"^ORD-\d{8}-\d{3}$",
                                 description="ID pesanan, mis. ORD-20261001-001")]
Node = Annotated[str, Field(min_length=1, max_length=20,
                            description="ID node denah: DOCK_IN, DOCK_OUT, STAGING, J1-J8, R01-R16")]


class EntriShift(BaseModel):
    """Satu shift pada jadwal, sama bentuknya dengan keluaran buat_jadwal_shift."""

    model_config = ConfigDict(extra="forbid")

    hari: Annotated[StrictInt, Field(ge=0, le=6, description="Indeks hari, 0 = Senin")]
    shift: Literal["M", "A", "N"]
    staf: Annotated[List[str], Field(description="Nama lengkap atau ID staf, mis. S07")]
    nama_hari: Optional[str] = None


# ---------------------------------------------------------------------------
# Galat terstruktur
# ---------------------------------------------------------------------------

def galat(kode: str, pesan: str, saran: str) -> Dict[str, Any]:
    return {"ok": False, "kode": kode, "pesan": pesan, "saran": saran}


def id_terdekat(nilai: str, kandidat: Iterable[str]) -> List[str]:
    """Menebak ID yang dimaksud dari salah ketik.

    Kekeliruan yang pola ID-nya jelas (huruf O untuk angka 0, nol di depan hilang,
    huruf kecil) diperbaiki langsung; sisanya memakai kemiripan teks.
    """
    daftar = sorted(kandidat)
    atas = re.sub(r"\s+", "_", nilai.strip().upper())
    rak = re.fullmatch(r"R[-_]?([0-9O]{1,3})", atas)
    sku = re.fullmatch(r"SKU[-_]?([A-Z])[-_]?([0-9O]{1,3})", atas)
    if rak:
        atas = f"R{int(rak[1].replace('O', '0')):02d}"
    elif sku:
        atas = f"SKU-{sku[1]}{int(sku[2].replace('O', '0')):03d}"
    if atas in daftar:
        return [atas]
    return difflib.get_close_matches(atas, daftar, n=3, cutoff=0.6)


def _saran_id(nilai: Any, kandidat: Iterable[str], cadangan: str) -> str:
    mirip = id_terdekat(str(nilai), kandidat)
    if mirip:
        return f"Mungkin maksud Anda: {', '.join(mirip)}. Panggil ulang dengan ID yang benar."
    return cadangan


class PenerjemahGalat(Middleware):
    """Mengubah semua kegagalan pemanggilan alat menjadi {ok: false, ...}."""

    def __init__(self, kandidat: Dict[str, Any]) -> None:
        # nama argumen -> (fungsi pengambil ID yang sah, saran bila tidak ada yang mirip)
        self.kandidat = kandidat

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        try:
            return await call_next(context)
        except ValidationError as exc:
            hasil = self._dari_validasi(exc)
        except NotFoundError:
            hasil = galat("ALAT_TIDAK_DIKENAL", f"Alat {context.message.name!r} tidak ada.",
                          "Pakai salah satu alat yang terdaftar pada daftar alat server.")
        except Exception as exc:  # jejak galat hanya masuk log server, tidak ke klien
            log.exception("Alat %s gagal", context.message.name)
            hasil = galat("KESALAHAN_INTERNAL",
                          f"Alat gagal dijalankan ({type(exc.__cause__ or exc).__name__}).",
                          "Jangan ulangi panggilan yang sama; sampaikan kegagalan ini kepada pengguna.")
        return ToolResult(structured_content=hasil)

    def _dari_validasi(self, exc: ValidationError) -> Dict[str, Any]:
        rincian = exc.errors()
        pertama = rincian[0]
        lokasi, jenis = pertama["loc"], pertama["type"]
        argumen = str(lokasi[0]) if lokasi else "?"
        pesan = "; ".join(f"{_nama_lokasi(e['loc'])}: {e['msg']}" for e in rincian[:3])

        if jenis == "string_pattern_mismatch" and argumen in self.kandidat:
            ambil, cadangan = self.kandidat[argumen]
            return galat("FORMAT_SALAH", f"Format {argumen} salah: {pertama['input']!r}.",
                         _saran_id(pertama["input"], ambil(), cadangan))
        if jenis in ("missing_argument", "missing"):
            return galat("ARGUMEN_KURANG", pesan, f"Sertakan argumen {_nama_lokasi(lokasi)}.")
        if jenis in ("unexpected_keyword_argument", "extra_forbidden"):
            return galat("ARGUMEN_TIDAK_DIKENAL", pesan,
                         f"Hapus {_nama_lokasi(lokasi)}; lihat skema alat.")
        if jenis in ("greater_than_equal", "less_than_equal", "too_short", "too_long",
                     "string_too_short", "string_too_long"):
            return galat("DI_LUAR_BATAS", pesan, "Gunakan nilai dalam batas pada skema alat.")
        if jenis == "literal_error":
            return galat("NILAI_TIDAK_VALID", pesan,
                         f"Pilih salah satu: {pertama['ctx']['expected']}.")
        if jenis.endswith("_type"):
            return galat("TIPE_SALAH", pesan,
                         "Kirim tipe JSON sesuai skema (angka tanpa tanda kutip, boolean true/false).")
        return galat("ARGUMEN_TIDAK_VALID", pesan, "Periksa kembali argumen sesuai skema alat.")


def _nama_lokasi(lokasi: tuple) -> str:
    nama = ""
    for bagian in lokasi:
        nama += f"[{bagian}]" if isinstance(bagian, int) else (f".{bagian}" if nama else str(bagian))
    return nama or "argumen"


class _TenggatHabis(Exception):
    pass


# ---------------------------------------------------------------------------
# Server dan alat
# ---------------------------------------------------------------------------

def buat_server(db_path: Path = DB_PATH) -> FastMCP:
    """Menyusun server beserta seluruh alat; basis data dibangun bila belum ada."""
    db_path = Path(db_path)
    if not db_path.exists():
        bangun_db(db_path)

    graf, koordinat = load_warehouse_graph()
    denah = json.loads(Path(LAYOUT_FILE).read_text(encoding="utf-8"))
    tipe_node = {n["id"]: n["tipe"] for n in denah["nodes"]}
    semua_rak = sorted(n for n, t in tipe_node.items() if t.startswith("rack"))
    rak_dingin = [r for r in semua_rak if tipe_node[r] == "rack_cold"]

    def daftar_id(tabel: str, kolom: str) -> List[str]:
        return [b[kolom] for b in kueri(db_path, f"SELECT {kolom} FROM {tabel}")]

    petunjuk_node = "Node yang sah: DOCK_IN, DOCK_OUT, STAGING, J1-J8, R01-R16."
    mcp = FastMCP("gudang-nusantara")
    mcp.add_middleware(PenerjemahGalat({
        "sku": (lambda: daftar_id("items", "sku"), "Cari kode yang benar dengan cari_sku."),
        "rak_id": (lambda: semua_rak, "Rak yang sah: R01 sampai R16."),
        "id_pesanan": (lambda: daftar_id("orders", "id_pesanan"),
                       "Lihat ID yang ada dengan daftar_pesanan."),
    }))

    def ambil_barang(sku: str) -> Optional[Dict[str, Any]]:
        baris = kueri(db_path, "SELECT * FROM items WHERE sku = ?", [sku])
        if not baris:
            return None
        barang = baris[0]
        barang["cold"], barang["fragile"] = bool(barang["cold"]), bool(barang["fragile"])
        return barang

    def sku_tidak_ada(sku: str) -> Dict[str, Any]:
        return galat("TIDAK_DITEMUKAN", f"SKU {sku} tidak ada di data inventori.",
                     _saran_id(sku, daftar_id("items", "sku"), "Cari kode yang benar dengan cari_sku."))

    @mcp.tool
    def cari_sku(
        kata_kunci: Annotated[Optional[str], Field(
            min_length=1, max_length=60,
            description="Potongan nama, subkategori, atau kode barang")] = None,
        kategori: Optional[KATEGORI] = None,
        cold: Annotated[Optional[StrictBool], Field(description="true = butuh ruang dingin")] = None,
        turnover: Optional[Literal["fast", "medium", "slow"]] = None,
    ) -> dict:
        """Cari barang di inventori bila kode SKU belum diketahui, atau untuk daftar barang
        menurut kategori, kebutuhan ruang dingin, atau kecepatan perputaran. Semua filter opsional."""
        syarat, params = [], []
        if kata_kunci is not None:
            pola = "%" + re.sub(r"([%_\\])", r"\\\1", kata_kunci.strip()) + "%"
            syarat.append("(nama LIKE ? ESCAPE '\\' OR sub_kategori LIKE ? ESCAPE '\\'"
                          " OR sku LIKE ? ESCAPE '\\')")
            params += [pola, pola, pola]
        for kolom, nilai in (("kategori", kategori), ("cold", cold), ("turnover", turnover)):
            if nilai is not None:
                syarat.append(f"{kolom} = ?")
                params.append(int(nilai) if isinstance(nilai, bool) else nilai)
        sql = ("SELECT sku, nama, kategori, sub_kategori, stok, lokasi_rak, turnover, cold, fragile"
               " FROM items")
        if syarat:
            sql += " WHERE " + " AND ".join(syarat)
        barang = kueri(db_path, sql + " ORDER BY sku", params)
        for b in barang:
            b["cold"], b["fragile"] = bool(b["cold"]), bool(b["fragile"])
        hasil = {"ok": True, "jumlah": len(barang), "barang": barang}
        if not barang:
            hasil["saran"] = "Tidak ada yang cocok; coba kata kunci lain atau kurangi filter."
        return hasil

    @mcp.tool
    def cek_stok(sku: Sku) -> dict:
        """Stok saat ini, batas minimum, lokasi rak, dan sifat penyimpanan satu SKU.
        Pakai untuk pertanyaan tentang jumlah atau letak barang tertentu."""
        barang = ambil_barang(sku)
        if barang is None:
            return sku_tidak_ada(sku)
        kunci = ("sku", "nama", "kategori", "stok", "stok_minimum", "lokasi_rak", "turnover",
                 "cold", "fragile", "tanggal_kadaluarsa")
        return {"ok": True, **{k: barang[k] for k in kunci},
                "di_bawah_minimum": barang["stok"] < barang["stok_minimum"]}

    @mcp.tool
    def daftar_item_rak(rak_id: RakId) -> dict:
        """Daftar barang yang tersimpan di satu rak (R01-R16) beserta stoknya."""
        barang = kueri(db_path, "SELECT sku, nama, stok, turnover, cold FROM items"
                                " WHERE lokasi_rak = ? ORDER BY sku", [rak_id])
        for b in barang:
            b["cold"] = bool(b["cold"])
        return {"ok": True, "rak_id": rak_id, "rak_dingin": rak_id in rak_dingin,
                "jumlah": len(barang), "barang": barang}

    kolom_pesanan = ("id_pesanan, tipe, tanggal, waktu, sku, nama_barang, jumlah, node_asal,"
                     " node_tujuan, status, catatan")

    @mcp.tool
    def status_pesanan(id_pesanan: IdPesanan) -> dict:
        """Status dan rincian satu pesanan (inbound atau outbound), termasuk node asal dan
        tujuan. Untuk rute dan biaya tempuh, panggil hitung_rute dengan node tersebut."""
        baris = kueri(db_path, f"SELECT {kolom_pesanan} FROM orders WHERE id_pesanan = ?",
                      [id_pesanan])
        if not baris:
            return galat("TIDAK_DITEMUKAN", f"Pesanan {id_pesanan} tidak ada.",
                         _saran_id(id_pesanan, daftar_id("orders", "id_pesanan"),
                                   "Lihat ID yang ada dengan daftar_pesanan."))
        return {"ok": True, **baris[0]}

    @mcp.tool
    def daftar_pesanan(
        status: Optional[Literal["menunggu", "proses", "selesai"]] = None,
        tipe: Optional[Literal["INBOUND", "OUTBOUND"]] = None,
    ) -> dict:
        """Daftar pesanan, bisa disaring menurut status atau tipe. Pakai untuk mencari
        pesanan yang belum selesai atau saat ID pesanan belum diketahui."""
        syarat, params = [], []
        for kolom, nilai in (("status", status), ("tipe", tipe)):
            if nilai is not None:
                syarat.append(f"{kolom} = ?")
                params.append(nilai)
        sql = f"SELECT {kolom_pesanan} FROM orders"
        if syarat:
            sql += " WHERE " + " AND ".join(syarat)
        pesanan = kueri(db_path, sql + " ORDER BY id_pesanan", params)
        return {"ok": True, "jumlah": len(pesanan), "pesanan": pesanan}

    @mcp.tool
    def hitung_rute(start: Node, goal: Node, algoritma: Literal["astar", "ucs"] = "astar") -> dict:
        """Rute terpendek antar dua titik pada denah gudang, dihitung dengan A* atau UCS.
        Selalu pakai alat ini untuk pertanyaan rute, jarak, atau biaya tempuh."""
        for nama, node in (("start", start), ("goal", goal)):
            if node not in graf:
                return galat("TIDAK_DITEMUKAN", f"Node {nama} {node!r} tidak ada di denah.",
                             _saran_id(node, graf, petunjuk_node))
        if algoritma == "astar":
            hasil = a_star_search(graf, start, goal, koordinat)
        else:
            hasil = uniform_cost_search(graf, start, goal)
        if hasil.path is None:
            return galat("TIDAK_ADA_JALUR", f"Tidak ada jalur dari {start} ke {goal}.",
                         "Periksa node asal dan tujuan.")
        return {"ok": True, "start": start, "goal": goal, "algoritma": algoritma,
                "path": hasil.path, "biaya_meter": hasil.cost,
                "nodes_expanded": hasil.nodes_expanded}

    @mcp.tool
    def usulkan_rak(sku: Sku) -> dict:
        """Usulkan rak penempatan untuk satu SKU beserta alasannya: barang dingin ke rak
        berpendingin, barang fast-moving ke rak terdekat dengan dock pengiriman."""
        barang = ambil_barang(sku)
        if barang is None:
            return sku_tidak_ada(sku)

        def biaya(rak: str) -> float:
            return uniform_cost_search(graf, rak, DOCK_KIRIM).cost

        saat_ini = barang["lokasi_rak"]
        catatan = ["Kapasitas rak tidak tersedia di data, jadi tidak diperiksa."]
        if barang["cold"]:
            if saat_ini in rak_dingin:
                usulan = saat_ini
                alasan = f"Barang butuh ruang dingin dan {saat_ini} sudah rak berpendingin."
            else:
                usulan = min(rak_dingin, key=lambda r: (biaya(r), r))
                alasan = (f"Barang butuh ruang dingin; {usulan} rak berpendingin dengan biaya "
                          f"terendah ke {DOCK_KIRIM}.")
            catatan.append("Data tidak membedakan chilled dan beku; cek SOP penyimpanan rantai "
                           "dingin sebelum memindahkan barang antar rak dingin.")
        elif barang["turnover"] == "fast":
            usulan = min((r for r in semua_rak if r not in rak_dingin), key=lambda r: (biaya(r), r))
            alasan = (f"Barang fast-moving; {usulan} rak suhu ruang dengan biaya UCS terendah ke "
                      f"{DOCK_KIRIM}. Rak dingin tidak dipakai untuk barang suhu ruang.")
        else:
            usulan = saat_ini
            alasan = f"Barang {barang['turnover']}-moving suhu ruang; tetap di rak saat ini."
        return {"ok": True, "sku": sku, "nama": barang["nama"], "rak_saat_ini": saat_ini,
                "rak_usulan": usulan, "perlu_pindah": usulan != saat_ini,
                "biaya_ke_dock_out_saat_ini": biaya(saat_ini),
                "biaya_ke_dock_out_usulan": biaya(usulan),
                "alasan": alasan, "catatan": catatan}

    @mcp.tool
    def buat_jadwal_shift(
        n_hari: Annotated[StrictInt, Field(ge=1, le=7, description="Jumlah hari mulai Senin")] = 5,
        slot_per_shift: Annotated[StrictInt, Field(ge=1, le=3, description="Staf per shift")] = 1,
        maks_jam: Annotated[StrictInt, Field(ge=8, le=56, description="Jam kerja maksimum per staf")] = 40,
    ) -> dict:
        """Susun jadwal shift Pagi/Siang/Malam dengan solver CSP: satu shift per hari,
        istirahat setelah shift malam, batas jam kerja, dan hari libur staf. Aturan operator
        forklift TIDAK ikut diperhitungkan; periksa dengan periksa_aturan_forklift."""
        staf = kueri(db_path, "SELECT id, nama FROM staff WHERE status = 'aktif' ORDER BY id")
        libur: Dict[str, set] = {s["nama"]: set() for s in staf}
        for b in kueri(db_path, "SELECT s.nama, u.hari FROM staff_unavailable u"
                                " JOIN staff s ON s.id = u.staff_id WHERE s.status = 'aktif'"):
            libur[b["nama"]].add(b["hari"])

        # Pra-cek syarat perlu (laporan M2 Bagian 7.5) agar kasus mustahil ditolak seketika.
        per_hari = len(URUTAN_SHIFT) * slot_per_shift
        for hari in range(n_hari):
            tersedia = sum(1 for s in staf if hari not in libur[s["nama"]])
            if tersedia < per_hari:
                return galat("TIDAK_LAYAK",
                             f"{DAY_NAMES[hari]} butuh {per_hari} staf berbeda, hanya {tersedia} tersedia.",
                             "Kurangi slot_per_shift.")
        maks_shift = maks_jam // JAM_PER_SHIFT
        kapasitas = sum(min(maks_shift, sum(1 for h in range(n_hari) if h not in libur[s["nama"]]))
                        for s in staf)
        if kapasitas < n_hari * per_hari:
            return galat("TIDAK_LAYAK",
                         f"Butuh {n_hari * per_hari} penugasan shift, kapasitas staf hanya {kapasitas}.",
                         "Kurangi n_hari atau slot_per_shift, atau naikkan maks_jam.")

        csp = build_shift_scheduling_csp(
            staff=[s["nama"] for s in staf], n_days=n_hari, slots_per_shift=slot_per_shift,
            unavailable=libur, max_hours_per_week=maks_jam)
        tenggat = time.monotonic() + BATAS_WAKTU_SOLVER
        periksa_asli = csp._is_consistent

        def periksa_dengan_tenggat(*args):
            # Solver M2 tidak punya mekanisme batal, jadi tenggat disisipkan pada
            # pemeriksaan konsistensi milik objek ini saja (modul M2 tidak diubah).
            if time.monotonic() > tenggat:
                raise _TenggatHabis
            return periksa_asli(*args)

        csp._is_consistent = periksa_dengan_tenggat
        try:
            solusi, statistik = csp.solve()
        except _TenggatHabis:
            return galat("WAKTU_HABIS",
                         f"Solver tidak selesai dalam {BATAS_WAKTU_SOLVER:g} detik.",
                         "Ini BUKAN bukti bahwa jadwal mustahil. Coba naikkan maks_jam atau "
                         "perkecil n_hari/slot_per_shift.")
        if solusi is None:
            return galat("TIDAK_LAYAK", "Tidak ada jadwal yang memenuhi seluruh batasan.",
                         "Kurangi n_hari atau slot_per_shift, atau naikkan maks_jam.")

        kursi: Dict[tuple, List[str]] = {}
        jam: Dict[str, int] = {s["nama"]: 0 for s in staf}
        for slot, nama in solusi.items():
            kursi.setdefault((slot.day, slot.shift.value), []).append(nama)
            jam[nama] += JAM_PER_SHIFT
        jadwal = [{"hari": h, "nama_hari": DAY_NAMES[h], "shift": s, "staf": sorted(kursi[(h, s)])}
                  for h in range(n_hari) for s in URUTAN_SHIFT]
        pelanggaran = csp.verify_solution(solusi)
        return {"ok": True, "jadwal": jadwal, "jam_per_staf": jam,
                "verifikasi": {"valid": not pelanggaran, "pelanggaran": pelanggaran},
                "nodes_explored": statistik["nodes_explored"]}

    @mcp.tool
    def periksa_aturan_forklift(
        jadwal: Annotated[List[EntriShift], Field(
            min_length=1, max_length=63,
            description="Isi field 'jadwal' dari keluaran buat_jadwal_shift")],
    ) -> dict:
        """Periksa aturan KEB-01 bahwa setiap shift memiliki minimal satu Operator Forklift.
        Pakai setelah membuat jadwal, atau saat pengguna memberi jadwal sendiri."""
        staf = kueri(db_path, "SELECT id, nama, jabatan FROM staff ORDER BY id")
        per_kunci = {s["id"]: s["nama"] for s in staf} | {s["nama"]: s["nama"] for s in staf}
        operator = {s["nama"] for s in staf if s["jabatan"] == JABATAN_FORKLIFT}

        shift: Dict[tuple, set] = {}
        for i, entri in enumerate(jadwal):
            isi = shift.setdefault((entri.hari, URUTAN_SHIFT.index(entri.shift)), set())
            for orang in entri.staf:
                if orang not in per_kunci:
                    return galat("TIDAK_DITEMUKAN", f"jadwal[{i}]: staf {orang!r} tidak dikenal.",
                                 _saran_nama(orang, [s["nama"] for s in staf]))
                isi.add(per_kunci[orang])

        melanggar = [{"hari": h, "nama_hari": DAY_NAMES[h], "shift": URUTAN_SHIFT[s],
                      "staf": sorted(isi)}
                     for (h, s), isi in sorted(shift.items()) if not isi & operator]
        return {"ok": True, "patuh": not melanggar, "jumlah_shift_diperiksa": len(shift),
                "jumlah_melanggar": len(melanggar), "shift_melanggar": melanggar,
                "operator_forklift": sorted(operator),
                "catatan": "Diperiksa dari jabatan; masa berlaku lisensi tidak ada di data."}

    return mcp


def _saran_nama(nama: str, kandidat: List[str]) -> str:
    mirip = difflib.get_close_matches(nama, kandidat, n=2, cutoff=0.4)
    if mirip:
        return f"Mungkin maksud Anda: {', '.join(mirip)}."
    return f"Staf yang ada: {', '.join(kandidat)}."


def main() -> None:
    parser = argparse.ArgumentParser(description="Server MCP gudang (stdio).")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="lokasi basis data SQLite")
    args = parser.parse_args()
    # stdout dipakai protokol MCP; banner dimatikan dan log hanya ke stderr.
    buat_server(args.db).run(transport="stdio", show_banner=False)


if __name__ == "__main__":
    main()
