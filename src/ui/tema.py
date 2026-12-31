"""Tema visual "kardus dan label pengiriman": token warna, tema Gradio, dan CSS aplikasi.

Seluruh warna didefinisikan sekali di PALET_TERANG dan PALET_GELAP. Tema Gradio dan
CSS dibangun dari kedua kamus itu, jadi mengganti warna cukup dilakukan di sini.
Modul ini hanya mengatur tampilan; tidak ada logika aplikasi.
"""

from __future__ import annotations

from typing import Dict

import gradio as gr

# Warna inti dari tim (sama pada mode terang dan gelap).
COCOA = "#735C4F"
TAUPE = "#A38C76"
SAND = "#E8C48E"
CREAM = "#F7EED6"

# Token mode terang. Kunci menjadi variabel CSS --swa-<kunci>.
PALET_TERANG: Dict[str, str] = {
    "cocoa": COCOA,          # header, tombol utama, aksen kuat
    "cocoa-hover": "#5F4A3E",
    "taupe": TAUPE,          # garis, bar similarity, ikon sekunder
    "sand": SAND,            # chip sitasi, lencana mode, sorotan
    "sand-hover": "#DDB677",
    "cream": "#FBF7EE",      # latar halaman (lebih cerah dari cream tim)
    "cream-asli": CREAM,     # cream tim #F7EED6, untuk aksen kecil (hover tombol sekunder)
    "paper": "#FFFEFB",      # permukaan kartu, pesan, kotak chat, dan input
    "ink": "#3B2E27",        # teks utama
    "muted": "#6B5848",      # teks sekunder (kontras >= 4.5:1 di atas paper)
    "line": "#E6D9C6",       # garis halus kartu
    "user": "#F3E9D8",       # gelembung pesan pengguna
    "track": "#EFE4D2",      # alur bar similarity
    "th": "#EEE3D1",         # header tabel
    "zebra": "#FBF7EE",      # baris selang-seling tabel
    "strong": COCOA,         # judul dan teks aksen kuat
    "ok": "#5B7B3A",         # zaitun: berhasil, dikutip
    "err": "#A6432E",        # merah bata: galat, Stop
    "run": SAND,             # proses berjalan
    "on-cocoa": CREAM,       # teks di atas cocoa
    "chip-ink": "#3B2E27",   # teks di atas sand (tetap gelap di kedua mode)
}

PALET_GELAP: Dict[str, str] = {
    **PALET_TERANG,
    "cream": "#2A211C",
    "cream-asli": "#4A3B32",
    "paper": "#3A2E27",
    "ink": CREAM,
    "muted": "#D8C3A5",
    "line": "#5A4A3F",
    "user": "#4A3B32",
    "track": "#4A3B32",
    "th": "#4A3B32",
    "zebra": "#33281F",
    "strong": SAND,
    "ok": "#9DBB72",
    "err": "#E08B73",
}

# Skala satu rona cokelat agar tidak ada sisa biru atau ungu bawaan Gradio.
_RONA_KARDUS = gr.themes.Color(
    c50="#FFFBF2", c100="#F7EED6", c200="#E7D8C2", c300="#D9C7AE", c400="#C4AE92",
    c500="#A38C76", c600="#8A7261", c700="#735C4F", c800="#5A4A3F", c900="#3B2E27",
    c950="#2A211C", name="kardus",
)

FONT_TEKS = ("ui-sans-serif", "system-ui", "Segoe UI", "Roboto", "Helvetica Neue", "Arial", "sans-serif")
FONT_MONO = ("ui-monospace", "Cascadia Mono", "Consolas", "Menlo", "Liberation Mono", "monospace")


def _blok_variabel(palet: Dict[str, str]) -> str:
    return "".join(f"--swa-{k}:{v};" for k, v in palet.items())


def buat_token_css() -> str:
    """Variabel CSS untuk mode terang, kelas .dark Gradio, dan preferensi sistem gelap."""
    terang = _blok_variabel(PALET_TERANG)
    gelap = _blok_variabel(PALET_GELAP)
    return (
        f":root{{{terang}}}\n"
        f".dark{{{gelap}}}\n"
        f"@media (prefers-color-scheme: dark){{:root:not(.light){{{gelap}}}}}\n"
    )


def buat_tema() -> gr.themes.Base:
    """Tema dasar Gradio memakai palet kardus (pasangan terang dan gelap)."""
    t, g = PALET_TERANG, PALET_GELAP
    tema = gr.themes.Base(
        primary_hue=_RONA_KARDUS,
        secondary_hue=_RONA_KARDUS,
        neutral_hue=_RONA_KARDUS,
        font=FONT_TEKS,
        font_mono=FONT_MONO,
        radius_size=gr.themes.sizes.radius_md,
    )
    return tema.set(**nilai_tema(t, g))


def nilai_tema(t: Dict[str, str], g: Dict[str, str]) -> Dict[str, str]:
    """Nilai variabel tema Gradio; kunci harus ada pada gr.themes.Base."""
    return {
        # latar dan teks dasar
        "body_background_fill": t["cream"], "body_background_fill_dark": g["cream"],
        "body_text_color": t["ink"], "body_text_color_dark": g["ink"],
        "body_text_color_subdued": t["muted"], "body_text_color_subdued_dark": g["muted"],
        "background_fill_primary": t["paper"], "background_fill_primary_dark": g["paper"],
        "background_fill_secondary": t["paper"], "background_fill_secondary_dark": g["paper"],
        "border_color_primary": t["line"], "border_color_primary_dark": g["line"],
        "border_color_accent": t["sand"], "border_color_accent_dark": g["sand"],
        "border_color_accent_subdued": t["line"], "border_color_accent_subdued_dark": g["line"],
        "color_accent": t["cocoa"], "color_accent_soft": t["user"], "color_accent_soft_dark": g["user"],
        "link_text_color": t["strong"], "link_text_color_dark": g["strong"],
        "link_text_color_hover": t["cocoa-hover"], "link_text_color_hover_dark": g["sand-hover"],
        "link_text_color_active": t["cocoa-hover"], "link_text_color_active_dark": g["sand-hover"],
        "link_text_color_visited": t["strong"], "link_text_color_visited_dark": g["strong"],
        # blok dan panel: datar, garis 1px, tanpa bayangan
        "block_background_fill": t["paper"], "block_background_fill_dark": g["paper"],
        "block_border_color": t["line"], "block_border_color_dark": g["line"],
        "block_border_width": "1px", "block_radius": "8px",
        "block_shadow": "none", "block_shadow_dark": "none",
        "block_label_background_fill": t["paper"], "block_label_background_fill_dark": g["paper"],
        "block_label_text_color": t["muted"], "block_label_text_color_dark": g["muted"],
        "block_title_text_color": t["strong"], "block_title_text_color_dark": g["strong"],
        "panel_background_fill": t["paper"], "panel_background_fill_dark": g["paper"],
        "panel_border_color": t["line"], "panel_border_color_dark": g["line"],
        "shadow_drop": "none", "shadow_drop_lg": "none", "shadow_inset": "none", "shadow_spread": "0px",
        "shadow_spread_dark": "0px",
        # kolom input
        "input_background_fill": t["paper"], "input_background_fill_dark": g["paper"],
        "input_background_fill_focus": t["paper"], "input_background_fill_focus_dark": g["paper"],
        "input_background_fill_hover": t["paper"], "input_background_fill_hover_dark": g["paper"],
        "input_border_color": t["taupe"], "input_border_color_dark": g["taupe"],
        "input_border_color_focus": t["cocoa"], "input_border_color_focus_dark": g["sand"],
        "input_border_color_hover": t["cocoa"], "input_border_color_hover_dark": g["sand"],
        "input_border_width": "1px", "input_radius": "6px",
        "input_shadow": "none", "input_shadow_dark": "none",
        "input_shadow_focus": "none", "input_shadow_focus_dark": "none",
        "input_placeholder_color": t["muted"], "input_placeholder_color_dark": g["muted"],
        # tombol: utama cocoa terisi, sekunder garis taupe, Stop garis merah bata
        "button_primary_background_fill": t["cocoa"], "button_primary_background_fill_dark": g["cocoa"],
        "button_primary_background_fill_hover": t["cocoa-hover"],
        "button_primary_background_fill_hover_dark": g["cocoa-hover"],
        "button_primary_text_color": t["on-cocoa"], "button_primary_text_color_dark": g["on-cocoa"],
        "button_primary_text_color_hover": t["on-cocoa"], "button_primary_text_color_hover_dark": g["on-cocoa"],
        "button_primary_border_color": t["cocoa"], "button_primary_border_color_dark": g["taupe"],
        "button_primary_border_color_hover": t["cocoa-hover"], "button_primary_border_color_hover_dark": g["taupe"],
        "button_secondary_background_fill": t["paper"], "button_secondary_background_fill_dark": g["paper"],
        "button_secondary_background_fill_hover": t["cream-asli"], "button_secondary_background_fill_hover_dark": g["cream-asli"],
        "button_secondary_text_color": t["ink"], "button_secondary_text_color_dark": g["ink"],
        "button_secondary_text_color_hover": t["ink"], "button_secondary_text_color_hover_dark": g["ink"],
        "button_secondary_border_color": t["taupe"], "button_secondary_border_color_dark": g["taupe"],
        "button_secondary_border_color_hover": t["cocoa"], "button_secondary_border_color_hover_dark": g["sand"],
        "button_cancel_background_fill": t["paper"], "button_cancel_background_fill_dark": g["paper"],
        "button_cancel_background_fill_hover": t["paper"], "button_cancel_background_fill_hover_dark": g["paper"],
        "button_cancel_text_color": t["err"], "button_cancel_text_color_dark": g["err"],
        "button_cancel_text_color_hover": t["err"], "button_cancel_text_color_hover_dark": g["err"],
        "button_cancel_border_color": t["err"], "button_cancel_border_color_dark": g["err"],
        "button_cancel_border_color_hover": t["err"], "button_cancel_border_color_hover_dark": g["err"],
        "button_large_radius": "6px", "button_small_radius": "6px",
        **{f"button_{v}_shadow{j}": "none" for v in ("primary", "secondary", "cancel") for j in ("", "_hover", "_active")},
        "button_transition": "none",
        # pilihan radio, tab, tabel, kode
        "checkbox_background_color": t["paper"], "checkbox_background_color_dark": g["paper"],
        "checkbox_background_color_selected": t["cocoa"], "checkbox_background_color_selected_dark": g["cocoa"],
        "checkbox_border_color": t["taupe"], "checkbox_border_color_dark": g["taupe"],
        "checkbox_border_color_selected": t["cocoa"], "checkbox_border_color_selected_dark": g["taupe"],
        "checkbox_label_background_fill": t["paper"], "checkbox_label_background_fill_dark": g["paper"],
        "checkbox_label_background_fill_selected": t["user"], "checkbox_label_background_fill_selected_dark": g["user"],
        "checkbox_label_text_color": t["ink"], "checkbox_label_text_color_dark": g["ink"],
        "checkbox_label_text_color_selected": t["ink"], "checkbox_label_text_color_selected_dark": g["ink"],
        "table_even_background_fill": t["paper"], "table_even_background_fill_dark": g["paper"],
        "table_odd_background_fill": t["zebra"], "table_odd_background_fill_dark": g["zebra"],
        "table_border_color": t["line"], "table_border_color_dark": g["line"],
        "code_background_fill": t["cream"], "code_background_fill_dark": g["cream"],
        "loader_color": t["cocoa"], "loader_color_dark": g["sand"],
        "slider_color": t["cocoa"], "slider_color_dark": g["sand"],
        "error_background_fill": t["paper"], "error_background_fill_dark": g["paper"],
        "error_border_color": t["err"], "error_border_color_dark": g["err"],
        "error_text_color": t["err"], "error_text_color_dark": g["err"],
        "error_icon_color": t["err"], "error_icon_color_dark": g["err"],
    }


CSS_KOMPONEN = """
body, .gradio-container { background: var(--swa-cream) !important; color: var(--swa-ink); }
.gradio-container { max-width: 100% !important; }

/* label kiriman: SKU, nama alat, doc_id, argumen */
.swa-label, .swa-source-id, .swa-tool-table code, .swa-status-panel code, .swa-chat code {
  font-family: ui-monospace, "Cascadia Mono", Consolas, Menlo, monospace;
  font-size: 0.82em; color: var(--swa-ink); background: var(--swa-paper);
  border: 1px dashed var(--swa-taupe); border-radius: 4px; padding: 0 5px;
  white-space: nowrap; overflow-wrap: normal;
}
.swa-chat code { white-space: pre-wrap; overflow-wrap: anywhere; }

/* header: pita cocoa */
.swa-header {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 12px; padding: 14px 18px; border-radius: 8px;
  background: var(--swa-cocoa); color: var(--swa-on-cocoa); margin-bottom: 10px;
}
.swa-header h1 { margin: 0; font-size: 1.35rem; font-weight: 700; color: var(--swa-on-cocoa); }
.swa-header p { margin: 2px 0 0; font-size: 0.9rem; color: var(--swa-on-cocoa); }
.swa-header p .swa-kel { color: var(--swa-sand); font-size: 1.2rem; font-weight: 700; }
.swa-badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.swa-pill {
  display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 6px;
  font-size: 0.8rem; font-weight: 600; background: var(--swa-sand); color: var(--swa-chip-ink);
}
.swa-pill-status { background: var(--swa-paper); color: var(--swa-ink); border: 1px solid var(--swa-line); }

/* lampu status berupa titik warna */
.swa-dot {
  display: inline-block; width: 9px; height: 9px; border-radius: 50%;
  margin-right: 6px; vertical-align: baseline; flex: none;
}
.swa-pill .swa-dot { margin-right: 0; }
.swa-dot-ok { background: var(--swa-ok); }
.swa-dot-run { background: var(--swa-run); box-shadow: inset 0 0 0 1px var(--swa-taupe); }
.swa-dot-err { background: var(--swa-err); }

/* chat: area chat memakai paper; pengguna rata kanan, agen dan jejak berupa kartu paper */
.swa-chat, .swa-chat .bubble-wrap, .swa-chat .wrapper { background: var(--swa-paper) !important; }
.swa-chat .user { background: var(--swa-user) !important; border: 1px solid var(--swa-line) !important;
  border-radius: 8px !important; color: var(--swa-ink); text-align: right; }
.swa-chat .bot { background: var(--swa-paper) !important; border: 1px solid var(--swa-line) !important;
  border-radius: 8px !important; color: var(--swa-ink); }
.swa-chat a.swa-cite { color: var(--swa-chip-ink) !important; }
.swa-chat details, .swa-chat .thought-group {
  background: var(--swa-paper); border: 1px solid var(--swa-line); border-radius: 8px;
}

/* status langkah jejak */
.swa-st { font-weight: 700; }
.swa-chat .swa-st-ok, .swa-st-ok { color: var(--swa-ok); }
.swa-st-run { color: var(--swa-ink); }
.swa-chat .swa-st-err, .swa-st-err { color: var(--swa-err); }

/* chip sitasi [n] */
.swa-cite {
  display: inline-block; padding: 0 6px; margin: 0 1px; border-radius: 4px;
  font-size: 0.78em; font-weight: 600; line-height: 1.5; text-decoration: none !important;
  background: var(--swa-sand); color: var(--swa-chip-ink);
}
.swa-cite:hover { background: var(--swa-sand-hover); }

/* kartu sumber */
.swa-source-card {
  background: var(--swa-paper); color: var(--swa-ink); border: 1px solid var(--swa-line);
  border-radius: 8px; padding: 10px 12px; margin-bottom: 10px; overflow-wrap: anywhere;
}
.swa-source-card.swa-highlight { outline: 2px solid var(--swa-sand); outline-offset: 1px; }
.swa-source-head { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.swa-source-num {
  background: var(--swa-sand); color: var(--swa-chip-ink); border-radius: 4px;
  padding: 0 6px; font-weight: 700; font-size: 0.82rem;
}
.swa-badge { margin-left: auto; font-size: 0.72rem; padding: 1px 8px; border-radius: 4px; font-weight: 600; }
.swa-badge-cited { background: var(--swa-ok); color: var(--swa-paper); }
.swa-badge-fetched { background: var(--swa-taupe); color: var(--swa-chip-ink); }
.swa-source-title { font-weight: 600; font-size: 0.92rem; color: var(--swa-strong); }
.swa-source-bab { font-size: 0.82rem; color: var(--swa-muted); margin-bottom: 6px; }
.swa-sim-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.swa-sim-bar { flex: 1; height: 6px; border-radius: 3px; background: var(--swa-track); overflow: hidden; }
.swa-sim-fill { height: 100%; background: var(--swa-taupe); }
.swa-sim-val { font-size: 0.78rem; font-family: ui-monospace, "Cascadia Mono", Consolas, monospace; color: var(--swa-muted); }
.swa-source-details summary { cursor: pointer; color: var(--swa-strong); font-size: 0.85rem; }
.swa-source-details p { color: var(--swa-ink); font-size: 0.86rem; }
.swa-empty { color: var(--swa-muted); padding: 10px 2px; }

/* penolakan dan galat: garis kiri, sudut kiri rata */
.swa-alert {
  background: var(--swa-paper); color: var(--swa-ink); border: 1px solid var(--swa-line);
  border-left: 4px solid var(--swa-taupe); border-radius: 0 8px 8px 0;
  padding: 10px 12px; margin: 4px 0; overflow-wrap: anywhere;
}
.swa-msg-error { border-left-color: var(--swa-err); }
.swa-msg-refusal { border-left-color: var(--swa-taupe); }
.swa-alert-title { font-weight: 700; margin-bottom: 4px; }
.swa-msg-error .swa-alert-title { color: var(--swa-err); }
.swa-msg-refusal .swa-alert-title { color: var(--swa-strong); }
.swa-msg-saran { margin-top: 4px; color: var(--swa-muted); }

/* panel status sistem */
.swa-status-panel { color: var(--swa-ink); overflow-wrap: anywhere; }
.swa-status-block { margin-bottom: 6px; }
.swa-tool-table { width: 100%; border-collapse: collapse; font-size: 0.82rem; margin-top: 8px; }
.swa-tool-table th, .swa-tool-table td {
  border-bottom: 1px solid var(--swa-line); padding: 5px 6px; text-align: left;
}
.swa-tool-table th { background: var(--swa-th); color: var(--swa-ink); font-weight: 600; }
.swa-tool-table tbody tr:nth-child(even) { background: var(--swa-zebra); }
.swa-tool-table th:nth-child(n+2), .swa-tool-table td:nth-child(n+2) {
  text-align: right; font-family: ui-monospace, "Cascadia Mono", Consolas, monospace;
}
/* nama alat tidak boleh terpotong di tengah kata; bila sempit, wadah tabel yang digulir */
.swa-tool-table th, .swa-tool-table td, .swa-tool-table td code {
  white-space: nowrap; overflow-wrap: normal; word-break: normal;
}

/* tooltip sitasi */
.swa-tooltip {
  position: fixed; z-index: 9999; pointer-events: none;
  max-width: 320px; padding: 6px 10px; border-radius: 8px;
  font-size: 0.78rem; line-height: 1.35;
  background: var(--swa-strong); color: #ffffff;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.22);
}
.dark .swa-tooltip { background: var(--swa-sand); color: #1a1410; }

/* penanda galat/penolakan & keterangan sumber */
.swa-alert-badge {
  display: inline-flex; align-items: center; justify-content: center;
  width: 18px; height: 18px; border-radius: 999px;
  font-size: 0.75rem; font-weight: 700; margin-right: 6px;
  background: var(--swa-cocoa); color: #ffffff;
}
.swa-alert-kode { font-size: 0.75rem; color: var(--swa-muted); margin-top: 4px; }
.swa-sources-note { font-size: 0.82rem; color: var(--swa-muted); margin-bottom: 8px; }

/* tabel status responsif */
.swa-table-wrap { width: 100%; overflow-x: auto; }
.swa-table-note { font-size: 0.75rem; color: var(--swa-muted); margin-top: 4px; }

/* tab */
button[role="tab"] { color: var(--swa-muted); }
button[role="tab"][aria-selected="true"] { color: var(--swa-strong); border-color: var(--swa-cocoa); }
.dark button[role="tab"][aria-selected="true"] { border-color: var(--swa-sand); }

@media (max-width: 900px) {
  .swa-main-row, .swa-main-row.row { flex-direction: column !important; }
  .swa-main-row > *, .swa-main-row.row > * { min-width: 0 !important; width: 100% !important; flex: 1 1 100% !important; }
  html, body { overflow-x: hidden; }
}
"""

APP_CSS = buat_token_css() + CSS_KOMPONEN
