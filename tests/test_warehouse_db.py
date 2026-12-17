"""Pengujian pembangunan basis data SQLite dari dataset gudang."""

import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import warehouse_db  # noqa: E402
from data_loader import load_inventory, load_orders, load_staff_raw  # noqa: E402
from warehouse_db import bangun_db, koneksi_baca, kueri  # noqa: E402


@pytest.fixture
def db(tmp_path):
    path = tmp_path / "gudang.db"
    bangun_db(path)
    return path


def _dump(path):
    with closing(sqlite3.connect(path)) as conn:
        return list(conn.iterdump())


def _tulis(path, sql):
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(sql)


def test_jumlah_baris_sesuai_dataset(tmp_path):
    jumlah = bangun_db(tmp_path / "gudang.db")
    assert jumlah["items"] == 30
    assert jumlah["orders"] == 20
    assert jumlah["staff"] == 8
    assert jumlah["order_route"] == sum(len(o["rute_rekomendasi"]) for o in load_orders())
    assert jumlah["staff_unavailable"] == sum(
        len(s["hari_tidak_tersedia"]) for s in load_staff_raw()["staf"])


def test_bangun_ulang_idempoten(db):
    sebelum = _dump(db)
    bangun_db(db)
    assert _dump(db) == sebelum


def test_biaya_rute_disimpan_sebagai_nilai_tercatat(db):
    kolom = {k["name"] for k in kueri(db, "PRAGMA table_info(orders)")}
    assert "biaya_rute_tercatat" in kolom
    assert "biaya_rute" not in kolom
    tercatat = {b["id_pesanan"]: b["biaya_rute_tercatat"]
                for b in kueri(db, "SELECT id_pesanan, biaya_rute_tercatat FROM orders")}
    assert tercatat == {o["id_pesanan"]: o["biaya_rute"] for o in load_orders()}


@pytest.mark.parametrize("sql", [
    "UPDATE items SET stok = -1 WHERE sku = 'SKU-E001'",
    "UPDATE items SET turnover = 'cepat' WHERE sku = 'SKU-E001'",
    "UPDATE items SET cold = 2 WHERE sku = 'SKU-E001'",
    "UPDATE items SET stok = 'banyak' WHERE sku = 'SKU-E001'",
    "UPDATE orders SET jumlah = 0",
    "UPDATE orders SET status = 'batal'",
    "UPDATE orders SET sku = 'SKU-Z999'",
    "INSERT INTO staff_unavailable VALUES ('S01', 7)",
    "INSERT INTO staff_unavailable VALUES ('S99', 0)",
    "INSERT INTO order_route VALUES ('ORD-20990101-001', 0, 'R01')",
    "DELETE FROM items WHERE sku = 'SKU-M001'",
])
def test_constraint_menolak_data_tidak_valid(db, sql):
    with pytest.raises(sqlite3.IntegrityError):
        _tulis(db, sql)


def test_gagal_bangun_tidak_merusak_data_lama(db, monkeypatch):
    sebelum = _dump(db)
    rusak = [dict(load_inventory()[0], stok=-5)]
    monkeypatch.setattr(warehouse_db, "load_inventory", lambda: rusak)
    with pytest.raises(sqlite3.IntegrityError):
        bangun_db(db)
    assert _dump(db) == sebelum


def test_node_di_luar_denah_ditolak(db, monkeypatch):
    rusak = [dict(load_inventory()[0], lokasi_rak="R19")]
    monkeypatch.setattr(warehouse_db, "load_inventory", lambda: rusak)
    with pytest.raises(ValueError, match="R19"):
        bangun_db(db)


def test_koneksi_baca_menolak_penulisan(db):
    with koneksi_baca(db) as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM items")


def test_koneksi_baca_tidak_membuat_berkas_baru(tmp_path):
    with pytest.raises(FileNotFoundError):
        with koneksi_baca(tmp_path / "tidak_ada.db"):
            pass
    assert not (tmp_path / "tidak_ada.db").exists()


def test_kueri_berparameter_kebal_injeksi(db):
    assert kueri(db, "SELECT sku FROM items WHERE sku = ?", ["' OR 1=1 --"]) == []
