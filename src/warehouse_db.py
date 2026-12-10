"""Basis data SQLite untuk alat bisnis gudang, dibangun dari dataset JSON Milestone 2.

    uv run python src/warehouse_db.py            # bangun ulang data/warehouse.db

Dataset JSON di data/raw/ tetap menjadi sumber kebenaran; berkas .db boleh dihapus
kapan saja lalu dibangun ulang. Denah gudang tidak disalin ke SQLite karena modul
pencarian sudah memuatnya lewat load_warehouse_graph().
"""

from __future__ import annotations

import argparse
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Sequence

from data_loader import load_inventory, load_orders, load_staff_raw, load_warehouse_graph

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "warehouse.db"

# Urutan penting: tabel anak dihapus lebih dulu daripada induknya.
TABEL = ("order_route", "staff_unavailable", "orders", "items", "staff")

SKEMA = (
    """
    CREATE TABLE items (
        sku                TEXT PRIMARY KEY CHECK (sku GLOB 'SKU-[A-Z][0-9][0-9][0-9]'),
        nama               TEXT NOT NULL,
        kategori           TEXT NOT NULL,
        sub_kategori       TEXT NOT NULL,
        berat_kg           REAL NOT NULL CHECK (berat_kg > 0),
        panjang_cm         REAL NOT NULL CHECK (panjang_cm > 0),
        lebar_cm           REAL NOT NULL CHECK (lebar_cm > 0),
        tinggi_cm          REAL NOT NULL CHECK (tinggi_cm > 0),
        harga_satuan       INTEGER NOT NULL CHECK (harga_satuan >= 0),
        turnover           TEXT NOT NULL CHECK (turnover IN ('fast', 'medium', 'slow')),
        lokasi_rak         TEXT NOT NULL CHECK (lokasi_rak GLOB 'R[0-1][0-9]'),
        stok               INTEGER NOT NULL CHECK (stok >= 0),
        stok_minimum       INTEGER NOT NULL CHECK (stok_minimum >= 0),
        cold               INTEGER NOT NULL CHECK (cold IN (0, 1)),
        fragile            INTEGER NOT NULL CHECK (fragile IN (0, 1)),
        tanggal_kadaluarsa TEXT CHECK (
            tanggal_kadaluarsa IS NULL OR tanggal_kadaluarsa GLOB '????-??-??')
    ) STRICT
    """,
    """
    CREATE TABLE orders (
        id_pesanan          TEXT PRIMARY KEY CHECK (id_pesanan GLOB 'ORD-????????-???'),
        tipe                TEXT NOT NULL CHECK (tipe IN ('INBOUND', 'OUTBOUND')),
        tanggal             TEXT NOT NULL CHECK (tanggal GLOB '????-??-??'),
        waktu               TEXT NOT NULL CHECK (waktu GLOB '??:??'),
        sku                 TEXT NOT NULL REFERENCES items (sku),
        nama_barang         TEXT NOT NULL,
        jumlah              INTEGER NOT NULL CHECK (jumlah > 0),
        node_asal           TEXT NOT NULL,
        node_tujuan         TEXT NOT NULL,
        status              TEXT NOT NULL CHECK (status IN ('menunggu', 'proses', 'selesai')),
        -- Nilai apa adanya dari dataset; tidak konsisten dengan graf, jangan dipakai
        -- untuk menjawab pertanyaan biaya rute.
        biaya_rute_tercatat REAL NOT NULL CHECK (biaya_rute_tercatat >= 0),
        catatan             TEXT NOT NULL
    ) STRICT
    """,
    """
    CREATE TABLE order_route (
        id_pesanan TEXT NOT NULL REFERENCES orders (id_pesanan) ON DELETE CASCADE,
        seq        INTEGER NOT NULL CHECK (seq >= 0),
        node_id    TEXT NOT NULL,
        PRIMARY KEY (id_pesanan, seq)
    ) STRICT
    """,
    """
    CREATE TABLE staff (
        id               TEXT PRIMARY KEY CHECK (id GLOB 'S[0-9][0-9]'),
        nama             TEXT NOT NULL UNIQUE,
        jabatan          TEXT NOT NULL,
        departemen       TEXT NOT NULL,
        status           TEXT NOT NULL CHECK (status IN ('aktif', 'nonaktif', 'cuti')),
        preferensi_shift TEXT NOT NULL
    ) STRICT
    """,
    """
    CREATE TABLE staff_unavailable (
        staff_id TEXT NOT NULL REFERENCES staff (id) ON DELETE CASCADE,
        hari     INTEGER NOT NULL CHECK (hari BETWEEN 0 AND 6),
        PRIMARY KEY (staff_id, hari)
    ) STRICT
    """,
)


def _periksa_node(node: str, dikenal: Dict[str, Any], asal: str) -> str:
    """Node denah tidak ada di SQLite, jadi referensinya diperiksa saat pembangunan."""
    if node not in dikenal:
        raise ValueError(f"{asal} merujuk node yang tidak ada di denah: {node!r}")
    return node


def _isi(conn: sqlite3.Connection) -> None:
    graph, _ = load_warehouse_graph()
    for item in load_inventory():
        conn.execute(
            "INSERT INTO items VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (item["sku"], item["nama"], item["kategori"], item["sub_kategori"], item["berat_kg"],
             item["panjang_cm"], item["lebar_cm"], item["tinggi_cm"], item["harga_satuan"],
             item["turnover"], _periksa_node(item["lokasi_rak"], graph, item["sku"]), item["stok"],
             item["stok_minimum"], int(item["membutuhkan_cold_storage"]), int(item["fragile"]),
             item["tanggal_kadaluarsa"]),
        )
    for order in load_orders():
        kode = order["id_pesanan"]
        conn.execute(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (kode, order["tipe"], order["tanggal"], order["waktu"], order["sku"],
             order["nama_barang"], order["jumlah"], _periksa_node(order["node_asal"], graph, kode),
             _periksa_node(order["node_tujuan"], graph, kode), order["status"],
             order["biaya_rute"], order.get("catatan", "")),
        )
        conn.executemany(
            "INSERT INTO order_route VALUES (?, ?, ?)",
            [(kode, seq, _periksa_node(node, graph, kode))
             for seq, node in enumerate(order["rute_rekomendasi"])],
        )
    for staf in load_staff_raw()["staf"]:
        conn.execute(
            "INSERT INTO staff VALUES (?, ?, ?, ?, ?, ?)",
            (staf["id"], staf["nama"], staf["jabatan"], staf["departemen"], staf["status"],
             ",".join(staf.get("preferensi_shift", []))),
        )
        conn.executemany(
            "INSERT INTO staff_unavailable VALUES (?, ?)",
            [(staf["id"], hari) for hari in staf.get("hari_tidak_tersedia", [])],
        )


def bangun_db(path: Path = DB_PATH) -> Dict[str, int]:
    """Membangun ulang basis data dalam satu transaksi; aman dijalankan berulang.

    Bila ada data yang melanggar constraint, seluruh perubahan dibatalkan dan isi
    basis data lama tetap utuh. Mengembalikan jumlah baris per tabel.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            for tabel in TABEL:
                conn.execute(f"DROP TABLE IF EXISTS {tabel}")
            for perintah in SKEMA:
                conn.execute(perintah)
            _isi(conn)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in TABEL}


@contextmanager
def koneksi_baca(path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    """Koneksi hanya-baca (mode=ro); percobaan menulis ditolak oleh SQLite."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Basis data belum dibangun: {path}")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def kueri(path: Path, sql: str, params: Sequence[Any] = ()) -> List[Dict[str, Any]]:
    """Menjalankan SELECT berparameter dan mengembalikan daftar dict."""
    with koneksi_baca(path) as conn:
        return [dict(baris) for baris in conn.execute(sql, tuple(params))]


def main() -> int:
    parser = argparse.ArgumentParser(description="Bangun ulang basis data SQLite gudang.")
    parser.add_argument("--db", type=Path, default=DB_PATH, help="lokasi berkas basis data")
    args = parser.parse_args()
    jumlah = bangun_db(args.db)
    print(f"Basis data dibangun: {args.db}")
    for tabel, n in jumlah.items():
        print(f"  {tabel:<18} {n} baris")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
