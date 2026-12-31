"""Pengujian fungsi pemformatan murni di src/ui/formatters.py."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import agent_core  # noqa: E402
from ui.formatters import (  # noqa: E402
    format_jejak,
    format_kartu_sumber,
    format_pesan_galat,
    format_status_sistem,
    format_waktu,
    konversi_sitasi,
    label_mode,
    ubah_panah_latex,
    validasi_input,
)


def test_validasi_input():
    ok, msg = validasi_input("")
    assert not ok and "kosong" in msg.lower()

    ok, msg = validasi_input("   \t\n  ")
    assert not ok and "kosong" in msg.lower()

    ok, msg = validasi_input("a" * 2001)
    assert not ok and "panjang" in msg.lower()

    ok, msg = validasi_input("a" * 2000)
    assert ok and len(msg) == 2000

    ok, msg = validasi_input("  Berapa stok SKU-M003?  ")
    assert ok and msg == "Berapa stok SKU-M003?"


def test_konversi_sitasi_ganda_dan_tanpa_sumber():
    sumber = [
        {"nomor": 1, "doc_id": "SOP-03", "judul": "SOP Rantai Dingin", "bab": "2. Suhu"},
    ]
    teks = "Suhu wajib 2-8 C [SOP-03, 2. Suhu], ulangi [SOP-03, 2. Suhu], dan [KEB-99, 1. Lain]."
    hasil = konversi_sitasi(teks, sumber)
    assert hasil.count('data-sumber="1"') == 2
    assert hasil.count('href="#sumber-1"') == 2
    assert 'class="swa-cite"' in hasil
    assert 'title="SOP Rantai Dingin — 2. Suhu"' in hasil
    assert "[KEB-99, 1. Lain]" in hasil


def test_konversi_sitasi_escape_teks_berbahaya_dari_model():
    sumber = [
        {"nomor": 1, "doc_id": "SOP-03", "judul": 'Judul <script>x</script>', "bab": 'Bab "1"'},
    ]
    teks = 'Aman [SOP-03, Bab "1"] <script>alert(1)</script> <img src=x onerror=alert(2)> <svg onload=alert(3)>'
    hasil = konversi_sitasi(teks, sumber)
    assert "<script" not in hasil
    assert "<img" not in hasil
    assert "<svg" not in hasil
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in hasil
    assert "&lt;img src=x onerror=alert(2)&gt;" in hasil
    assert '<a href="#sumber-1" class="swa-cite"' in hasil


def test_format_jejak_status():
    md = format_jejak(
        [
            {"step": 1, "thought": "Cek SOP", "action": "cari_dokumen", "action_input": {"kueri": "suhu"},
             "summary": "1 hit", "durasi_ms": 15.0, "status": "ok"},
            {"step": 2, "thought": "Cek stok", "action": "cek_stok", "action_input": {"sku": "X"}, "summary": "Gagal", "status": "error"},
            {"step": 3, "thought": "Ulang", "status": "running"},
        ],
        status_keseluruhan="done",
        durasi_detik=1.25,
    )
    assert '<span class="swa-st swa-st-ok">✓</span>' in md
    assert '<span class="swa-st swa-st-err">✕</span>' in md
    assert '<span class="swa-st swa-st-run">⏳</span>' in md
    assert "(15 ms)" in md
    assert "Total durasi: 1.25 detik" in md


def test_format_jejak_kosong_dan_escape_html():
    assert "Menunggu" in format_jejak([], status_keseluruhan="pending")
    assert "Tidak ada langkah" in format_jejak([], status_keseluruhan="done")
    md = format_jejak([{"step": 1, "thought": "<script>bad()</script>", "summary": "<img onerror=x>", "status": "ok"}])
    assert "<script" not in md and "<img" not in md


def test_format_kartu_sumber():
    html_out = format_kartu_sumber(
        [
            {"nomor": 1, "doc_id": "SOP-03", "judul": "SOP Rantai Dingin", "bab": "2. Suhu", "teks": "Isi...", "similarity": 0.85, "dikutip": True},
            {"nomor": 2, "doc_id": "SOP-01", "judul": "SOP Inbound", "bab": "1. Masuk", "teks": "Lain...", "similarity": 0.61, "dikutip": False},
        ]
    )
    assert 'id="sumber-1"' in html_out
    assert "dikutip" in html_out
    assert "diambil" in html_out
    assert "85%" in html_out


def test_format_status_sistem_skema_runtime_dan_legacy():
    # Skema asli AgentRuntime.status()
    rt_html = format_status_sistem({
        "runtime": {"status": "berjalan", "siap": True, "sedang_menjawab": False},
        "mcp": {"status": "connected", "count": 9, "sejak": "2026-12-17T09:00:00+00:00"},
        "kb": {"status": "siap", "jumlah_dokumen": 18, "jumlah_chunk": 245, "model_embedding": "mpnet"},
        "llm": {"mode": "demo", "model": "demo (FakeLLM)", "kunci_tersedia": False},
        "alat": {"cek_stok": {"dipanggil": 3, "gagal": 1, "durasi_terakhir_ms": 14, "rata2_ms": 12.5}},
    })
    assert "swa-dot-ok" in rt_html and "Tersambung" in rt_html
    assert "9 alat" in rt_html
    assert "swa-dot-ok" in rt_html and "Siap" in rt_html
    assert "18 dok / 245 chunk" in rt_html
    assert "cek_stok" in rt_html
    assert "<td>14</td><td>13</td>" in rt_html and "12.5" not in rt_html
    assert "sejak 17 Des 2026, 16.00 WIB" in rt_html and "+00:00" not in rt_html
    assert "demo (FakeLLM)" in rt_html and "demo (demo" not in rt_html

    # Skema legacy
    legacy_html = format_status_sistem({
        "mcp": {"tersambung": True, "jumlah_alat": 4, "sejak": "10:00"},
        "kb": {"siap": True, "dokumen": 6, "chunk": 42, "model": "hash"},
        "llm": {"mode": "Demo", "model": "FakeLLM", "kunci_tersedia": False},
        "alat": {"cari_dokumen": {"dipanggil": 2, "gagal": 0, "terakhir_ms": 12, "rata_ms": 11}},
    })
    assert "swa-dot-ok" in legacy_html and "Tersambung" in legacy_html
    assert "cari_dokumen" in legacy_html


@pytest.mark.parametrize("kode_detail", [
    "KUOTA_HABIS",
    "KONEKSI_BERMASALAH",
    "KUNCI_API_TIDAK_VALID",
    "LAYANAN_SIBUK",
    "MODEL_TIDAK_TERSEDIA",
    "GALAT_LAIN",
])
def test_format_pesan_galat_semua_kode_detail(kode_detail):
    pesan, saran = agent_core.PESAN_LLM[kode_detail]
    err_html = format_pesan_galat(kode_detail, pesan, saran)
    assert kode_detail in err_html
    assert pesan in err_html
    assert saran in err_html
    assert "swa-alert-badge" in err_html


def test_format_pesan_galat_timeout_dan_penolakan():
    pesan, saran = agent_core.PESAN_LLM_TIMEOUT
    t_html = format_pesan_galat("KONEKSI_BERMASALAH (TIMEOUT)", pesan, saran)
    assert "TIMEOUT" in t_html and pesan in t_html and saran in t_html

    ref_html = format_pesan_galat("PENOLAKAN", agent_core.REFUSAL_SENTENCE)
    assert "Informasi tidak tersedia" in ref_html and "swa-msg-refusal" in ref_html


def test_titik_status_semua_tingkat_dan_teks_tetap():
    from ui.formatters import titik_status

    for tingkat, teks in (("ok", "Siap"), ("run", "Menyambung…"), ("err", "Terputus")):
        out = titik_status(tingkat, teks)
        assert f"swa-dot-{tingkat}" in out and out.endswith(teks)
    mati = format_status_sistem({"mcp": {"status": "error"}, "kb": {"status": "error"}, "llm": {}, "alat": {}})
    assert "swa-dot-err" in mati and "Terputus" in mati and "Galat" in mati
    proses = format_status_sistem({"mcp": {"status": "connecting"}, "kb": {}, "llm": {}, "alat": {}})
    assert "swa-dot-run" in proses and "Menyambung…" in proses and "Belum siap" in proses


def test_label_kiriman_pada_sku_tanpa_merusak_sitasi_dan_kode():
    sumber = [{"nomor": 1, "doc_id": "SOP-03", "judul": "SOP", "bab": "2. Suhu"}]
    out = konversi_sitasi("Stok SKU-M003 aman [SOP-03, 2. Suhu]. Kode `SKU-E001` dan ORD-20261001-001.", sumber)
    assert '<span class="swa-label">SKU-M003</span>' in out
    assert '<span class="swa-label">ORD-20261001-001</span>' in out
    assert "`SKU-E001`" in out and 'swa-label">SKU-E001' not in out
    assert 'class="swa-cite"' in out and 'data-sumber="1"' in out


def test_kartu_sumber_dikelompokkan_satu_per_nomor_dan_catatan_penolakan():
    html = format_kartu_sumber(
        [
            {"nomor": 1, "doc_id": "SOP-05", "judul": "SOP Mutu", "bab": "1. Umum", "teks": "Potongan A.", "similarity": 0.70, "dikutip": False},
            {"nomor": 1, "doc_id": "SOP-05", "judul": "SOP Mutu", "bab": "1. Umum", "teks": "Potongan B.", "similarity": 0.85, "dikutip": False},
        ],
        penolakan=True,
    )
    assert html.count('id="sumber-1"') == 1
    assert "Lihat potongan teks (2)" in html
    assert "0.850" in html
    assert "Tidak ada sumber yang dipakai." in html


def test_label_awam_dan_tabel_pendek():
    for kode, judul in [
        ("PENOLAKAN", "Informasi tidak tersedia"),
        ("DIBATALKAN", "Proses dihentikan"),
        ("KUOTA_HABIS", "Kuota model habis"),
        ("TIMEOUT", "Layanan terlalu lama merespons"),
        ("GALAT_MCP", "Alat gudang tidak terhubung"),
    ]:
        err = format_pesan_galat(kode, "detail")
        assert judul in err
        assert f'data-kode="{kode}"' in err

    st = format_status_sistem({"mcp": {}, "kb": {}, "llm": {}, "alat": {}})
    assert "<th>Terakhir</th><th>Rata-rata</th>" in st
    assert "Satuan waktu dalam milidetik (ms)." in st


@pytest.mark.parametrize("mode,model,harapan", [
    ("demo", "demo (FakeLLM)", "demo (FakeLLM)"),
    ("gemini", "gemini-3.5-flash", "gemini (gemini-3.5-flash)"),
    ("gemini", "gemini-3.5-flash-lite", "gemini (gemini-3.5-flash-lite)"),
    ("demo", "-", "demo"),
    ("Demo", "FakeLLM", "Demo (FakeLLM)"),
])
def test_label_mode_tidak_berulang(mode, model, harapan):
    assert label_mode(mode, model) == harapan
    status = format_status_sistem({"llm": {"mode": mode, "model": model}})
    assert f"<strong>LLM</strong>: {harapan}, kunci tersedia" in status


@pytest.mark.parametrize("iso,harapan", [
    ("2026-12-18T07:20:57+00:00", "18 Des 2026, 14.20 WIB"),
    ("2026-12-18T07:20:57Z", "18 Des 2026, 14.20 WIB"),
    ("2026-07-31T18:05:00+00:00", "1 Agu 2026, 01.05 WIB"),
    (None, "-"),
    ("10:00", "10:00"),
])
def test_format_waktu_lokal(iso, harapan):
    assert format_waktu(iso) == harapan


def test_format_waktu_tanpa_data_zona_memakai_waktu_komputer(monkeypatch):
    import ui.formatters as formatters

    def tanpa_zona(_nama):
        raise KeyError("tzdata tidak ada")

    monkeypatch.setattr(formatters, "ZoneInfo", tanpa_zona)
    hasil = format_waktu("2026-12-18T07:20:57+00:00")
    assert re.fullmatch(r"\d{1,2} Des 2026, \d{2}\.\d{2} (WIB|WITA|WIT|UTC[+-]\d{2}\.\d{2})", hasil)


def test_durasi_tabel_alat_bilangan_bulat():
    status = format_status_sistem({"alat": {
        "cek_stok": {"dipanggil": 1, "gagal": 0, "durasi_terakhir_ms": 1454, "rata2_ms": 1454.0},
        "rute": {"dipanggil": 0, "gagal": 0, "durasi_terakhir_ms": None, "rata2_ms": None},
    }})
    assert "<td>1454</td><td>1454</td>" in status and "1454.0" not in status
    assert "<td>-</td><td>-</td>" in status


@pytest.mark.parametrize("mentah, hasil", [
    (r"A $\rightarrow$ B", "A → B"),
    (r"A \rightarrow B", "A → B"),
    (r"A $\to$ B", "A → B"),
    (r"A \Rightarrow B", "A ⇒ B"),
    (r"A $\Rightarrow$ B", "A ⇒ B"),
    (r"A $\leftarrow$ B", "A ← B"),
    (r"`J1` $\rightarrow$ `J2` $ \rightarrow $ `R15`", "`J1` → `J2` → `R15`"),
])
def test_panah_latex_menjadi_unicode(mentah, hasil):
    assert ubah_panah_latex(mentah) == hasil


@pytest.mark.parametrize("teks", [
    "Biaya $5 sampai $10 per koli.",
    r"Berkas C:\toko\data dan \rightarrowtail tetap apa adanya.",
    r"Rumus $x + y$ dan \top tidak diubah.",
    "Panah → yang sudah Unicode.",
    "",
])
def test_panah_latex_tidak_mengubah_teks_lain(teks):
    assert ubah_panah_latex(teks) == teks


def test_konversi_sitasi_sekaligus_mengubah_panah_latex():
    sumber = [{"nomor": 1, "doc_id": "SOP-03", "judul": "SOP Rantai Dingin", "bab": "2. Suhu"}]
    hasil = konversi_sitasi(r"DOCK_IN $\rightarrow$ R15 <b> [SOP-03, 2. Suhu]", sumber)
    assert "DOCK_IN → R15 &lt;b&gt; " in hasil
    assert "rightarrow" not in hasil and 'data-sumber="1"' in hasil
