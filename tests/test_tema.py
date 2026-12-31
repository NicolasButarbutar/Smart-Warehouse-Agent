"""Pengujian tema visual: token palet, kontras teks, variabel tema Gradio, dan kelas yang dipakai JS."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import gradio as gr

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ui import tema  # noqa: E402
from ui.app_builder import APP_CSS, APP_JS  # noqa: E402
from ui.formatters import format_status_sistem  # noqa: E402


def _luminans(hex_warna: str) -> float:
    h = hex_warna.lstrip("#")
    kanal = [int(h[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    kanal = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in kanal]
    return 0.2126 * kanal[0] + 0.7152 * kanal[1] + 0.0722 * kanal[2]


def _kontras(a: str, b: str) -> float:
    la, lb = sorted((_luminans(a), _luminans(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_palet_inti_dari_tim_dipakai_apa_adanya():
    t = tema.PALET_TERANG
    assert (t["cocoa"], t["taupe"], t["sand"], t["cream-asli"]) == ("#735C4F", "#A38C76", "#E8C48E", "#F7EED6")
    assert (t["cream"], t["paper"], t["user"], t["line"]) == ("#FBF7EE", "#FFFEFB", "#F3E9D8", "#E6D9C6")
    assert (t["track"], t["th"], t["zebra"]) == ("#EFE4D2", "#EEE3D1", "#FBF7EE")
    g = tema.PALET_GELAP
    assert (g["cream"], g["paper"], g["line"], g["ink"], g["muted"]) == ("#2A211C", "#3A2E27", "#5A4A3F", "#F7EED6", "#D8C3A5")
    assert (g["sand"], g["ok"], g["err"]) == ("#E8C48E", "#9DBB72", "#E08B73")


def test_token_css_ada_di_satu_tempat_untuk_terang_gelap_dan_sistem():
    css = tema.buat_token_css()
    assert css.count(":root{") == 2 or css.count(":root") >= 2
    assert ".dark{" in css and "prefers-color-scheme: dark" in css
    for kunci in tema.PALET_TERANG:
        assert f"--swa-{kunci}:" in css
    # warna heksa mentah hanya boleh ada di modul tema, tidak di APP_JS
    assert not re.search(r"#[0-9A-Fa-f]{6}", APP_JS)
    assert APP_CSS.startswith(css)


def test_kontras_teks_minimal_4_5_pada_kedua_mode():
    for nama, p in (("terang", tema.PALET_TERANG), ("gelap", tema.PALET_GELAP)):
        pasangan = [
            ("ink", "paper"), ("ink", "cream"), ("ink", "user"), ("muted", "paper"), ("muted", "user"),
            ("ink", "th"), ("ink", "zebra"), ("ok", "paper"), ("err", "paper"), ("strong", "paper"),
            ("chip-ink", "sand"), ("chip-ink", "sand-hover"), ("on-cocoa", "cocoa"), ("on-cocoa", "cocoa-hover"),
        ]
        for depan, belakang in pasangan:
            assert _kontras(p[depan], p[belakang]) >= 4.5, (nama, depan, belakang)
    # tulisan sand di atas pita cocoa hanya dipakai pada teks besar tebal (>= 3:1)
    assert _kontras(tema.SAND, tema.COCOA) >= 3.0
    assert "font-size: 1.2rem; font-weight: 700" in tema.CSS_KOMPONEN


def test_semua_variabel_tema_gradio_valid_dan_tanpa_biru_bawaan():
    dasar = gr.themes.Base()
    nilai = tema.nilai_tema(tema.PALET_TERANG, tema.PALET_GELAP)
    for kunci in nilai:
        assert hasattr(dasar, kunci), kunci
    t = tema.buat_tema()
    assert t.body_background_fill == "#FBF7EE" and t.body_background_fill_dark == "#2A211C"
    assert t.button_primary_background_fill == "#735C4F"
    assert t.button_cancel_border_color == "#A6432E"
    css = t._get_theme_css()
    for biru in ("#3b82f6", "#2563eb", "#6366f1", "#8b5cf6", "#a855f7", "#14b8a6", "#0d9488", "#ef4444"):
        assert biru not in css.lower(), biru


def test_css_tidak_memakai_gradien_blur_atau_bayangan_tebal():
    css = tema.CSS_KOMPONEN.lower()
    for terlarang in ("gradient", "backdrop-filter", "blur(", "animation", "@keyframes", "drop-shadow"):
        assert terlarang not in css, terlarang
    assert "box-shadow: inset 0 0 0 1px" in css  # satu-satunya, untuk cincin titik status
    assert "monospace" in css and "dashed" in css  # label kiriman


def test_kelas_dan_id_yang_dipakai_js_dan_tes_tetap_ada():
    for kelas in ("swa-cite", "swa-highlight", "swa-source-card", "swa-badge-cited", "swa-badge-fetched",
                  "swa-msg-error", "swa-msg-refusal", "swa-main-row"):
        assert f".{kelas}" in APP_CSS, kelas
    for nama in ("swa-cite", "data-sumber", "sumber-", "swa-highlight", "tab-sumber", "swa-tab-sumber-button"):
        assert nama in APP_JS, nama
    assert "max-width: 900px" in APP_CSS and "column" in APP_CSS


def test_mode_terang_cerah_tapi_garis_dan_header_tetap_terbaca():
    t, g = tema.PALET_TERANG, tema.PALET_GELAP
    # latar halaman dan permukaan lebih cerah dari palet tim; header tetap pita cocoa dengan teks cream
    assert _luminans(t["cream"]) > _luminans(tema.CREAM) and _luminans(t["paper"]) > _luminans("#FFFBF2")
    assert t["cocoa"] == "#735C4F" and t["on-cocoa"] == "#F7EED6"
    assert ".swa-header {" in tema.CSS_KOMPONEN and "background: var(--swa-cocoa)" in tema.CSS_KOMPONEN
    # garis kartu tetap terlihat di atas paper dan di atas latar halaman
    assert _kontras(t["line"], t["paper"]) >= 1.2 and _kontras(t["line"], t["cream"]) >= 1.1
    # permukaan berurutan dari paling terang: paper >= cream >= user >= track/th
    assert _luminans(t["paper"]) >= _luminans(t["cream"]) >= _luminans(t["user"]) >= _luminans(t["track"])
    # mode gelap tidak ikut berubah
    assert (g["cream"], g["paper"], g["user"], g["line"], g["track"], g["th"], g["zebra"]) == (
        "#2A211C", "#3A2E27", "#4A3B32", "#5A4A3F", "#4A3B32", "#4A3B32", "#33281F")


def test_area_chat_dan_input_memakai_paper_baru():
    t = tema.buat_tema()
    for nama in ("block_background_fill", "background_fill_primary", "background_fill_secondary",
                 "input_background_fill", "input_background_fill_focus", "input_background_fill_hover"):
        assert getattr(t, nama).lower() == "#fffefb", nama
    assert ".swa-chat, .swa-chat .bubble-wrap" in tema.CSS_KOMPONEN
    assert "background: var(--swa-paper) !important" in tema.CSS_KOMPONEN


def test_nama_alat_di_tabel_status_tidak_terpotong_di_tengah_kata():
    css = tema.CSS_KOMPONEN
    aturan = re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S))
    sel_alat = [isi for pemilih, isi in aturan if ".swa-tool-table td code" in pemilih]
    assert any("white-space: nowrap" in isi and "overflow-wrap: normal" in isi for isi in sel_alat)
    for isi in sel_alat:
        assert "anywhere" not in isi and "white-space: normal" not in isi
    assert ".swa-table-wrap { width: 100%; overflow-x: auto; }" in css
    html_status = format_status_sistem({"alat": {"buat_jadwal_shift": {"dipanggil": 1}}})
    assert html_status.index('class="swa-table-wrap"') < html_status.index("<code>buat_jadwal_shift</code>")
