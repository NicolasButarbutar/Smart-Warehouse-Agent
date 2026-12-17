"""Pengujian fungsi pemformatan murni di src/ui/formatters.py."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ui.formatters import (
    format_jejak,
    format_kartu_sumber,
    format_pesan_galat,
    format_status_sistem,
    konversi_sitasi,
    validasi_input,
)


def test_validasi_input():
    ok, msg = validasi_input("   ")
    assert not ok and "kosong" in msg.lower()

    ok, msg = validasi_input("a" * 2001)
    assert not ok and "panjang" in msg.lower()

    ok, msg = validasi_input("  Berapa stok SKU-M003?  ")
    assert ok and msg == "Berapa stok SKU-M003?"


def test_konversi_sitasi_ganda_dan_tanpa_sumber():
    sumber = [
        {"nomor": 1, "doc_id": "SOP-03", "judul": "SOP Rantai Dingin", "bab": "2. Suhu"},
    ]
    teks = "Suhu wajib 2-8 C [SOP-03, 2. Suhu], ulangi [SOP-03, 2. Suhu], dan [KEB-99, 1. Lain]."
    hasil = konversi_sitasi(teks, sumber)
    assert hasil.count('data-sumber="1"') == 2
    assert 'href="#sumber-1"' in hasil
    assert "[KEB-99, 1. Lain]" in hasil


def test_format_jejak_status():
    md = format_jejak(
        [
            {"step": 1, "thought": "Cek SOP", "action": "cari_dokumen", "action_input": {"kueri": "suhu"}, "summary": "1 hit", "durasi_ms": 15.0, "status": "ok"},
            {"step": 2, "thought": "Cek stok", "action": "cek_stok", "action_input": {"sku": "X"}, "summary": "Gagal", "status": "error"},
            {"step": 3, "thought": "Ulang", "status": "running"},
        ],
        status_keseluruhan="done",
        durasi_detik=1.25,
    )
    assert "✅" in md
    assert "❌" in md
    assert "⏳" in md
    assert "Total durasi: 1.25 detik" in md


def test_format_kartu_sumber():
    html = format_kartu_sumber(
        [{"nomor": 1, "doc_id": "SOP-03", "judul": "SOP Rantai Dingin", "bab": "2. Suhu", "teks": "Isi...", "similarity": 0.85, "dikutip": True}]
    )
    assert 'id="sumber-1"' in html
    assert "dikutip" in html
    assert "85%" in html


def test_format_status_sistem_dan_galat():
    st_html = format_status_sistem({
        "mcp": {"tersambung": True, "jumlah_alat": 4, "sejak": "10:00"},
        "kb": {"siap": True, "dokumen": 6, "chunk": 42, "model": "hash"},
        "llm": {"mode": "Demo", "model": "FakeLLM", "kunci_tersedia": False},
        "alat": {"cari_dokumen": {"dipanggil": 2, "gagal": 0, "terakhir_ms": 12, "rata_ms": 11}},
    })
    assert "Tersambung" in st_html
    assert "cari_dokumen" in st_html

    err_html = format_pesan_galat("KUOTA_HABIS", "Kuota habis.", "Coba lagi nanti.")
    assert "KUOTA_HABIS" in err_html
    assert "Coba lagi nanti." in err_html
