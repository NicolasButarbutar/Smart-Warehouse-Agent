"""Membangun laporan Grup19-Tugas04.pdf (Milestone 4) dari kode, transkrip, dan hasil pengujian repositori.

    uv run --extra report python docs/build_report_m4.py --output Grup19-Tugas04.pdf

Angka pada laporan dibaca saat pembangunan dari repositori: results/transcripts/ (termasuk dua arsip
pembanding), results/benchmark_results.json (M3), konstanta pada src/, keluaran `pytest`, `git log`,
dan tabel peran pada README.md. Tidak ada angka yang diketik manual kecuali yang tertulis sebagai
penjelasan dan dapat ditelusuri ke berkas tersebut.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import textwrap
from collections import Counter
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (CondPageBreak, Image, KeepTogether, PageBreak, Paragraph, Preformatted, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import agent_core  # noqa: E402
import llm_client  # noqa: E402
import mcp_server  # noqa: E402
import run_scenarios  # noqa: E402
import warehouse_db  # noqa: E402

REPO_URL = "https://github.com/NicolasButarbutar/Smart-Warehouse-Agent"
TAG = "v0.4-milestone4"
INK, MUTED, BLUE, ORANGE, GREEN = "#1a1a1a", "#52514e", "#2a78d6", "#d9622b", "#1f9d7a"
HEADER = colors.HexColor("#1f3a5f")
TRANSCRIPTS = ROOT / "results" / "transcripts"
ARSIP_LAMA = TRANSCRIPTS / "arsip_lite_prompt_lama"
ARSIP_FINAL = TRANSCRIPTS / "arsip_lite_prompt_final"
CODES = [f"S{i}" for i in range(1, 8)]


# ---------------------------------------------------------------------------
# Font dan gaya (sama dengan laporan M3; font Windows dipakai bila Liberation tidak ada)
# ---------------------------------------------------------------------------

def register_fonts() -> tuple:
    kandidat = [
        (Path("/usr/share/fonts/truetype/liberation"),
         ("LiberationSerif-Regular", "LiberationSerif-Bold", "LiberationSerif-Italic",
          "LiberationSerif-BoldItalic", "LiberationMono-Regular")),
        (Path("C:/Windows/Fonts"), ("times", "timesbd", "timesi", "timesbi", "cour")),
    ]
    for base, (r, b, i, bi, m) in kandidat:
        if (base / f"{r}.ttf").exists() and (base / f"{m}.ttf").exists():
            for name, file in (("Body", r), ("Body-B", b), ("Body-I", i), ("Body-BI", bi), ("Mono", m)):
                pdfmetrics.registerFont(TTFont(name, str(base / f"{file}.ttf")))
            pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-B", italic="Body-I", boldItalic="Body-BI")
            return "Body", "Body-B", "Mono"
    return "Times-Roman", "Times-Bold", "Courier"


FONT, BOLD, MONO = register_fonts()
BODY = ParagraphStyle("body", fontName=FONT, fontSize=11, leading=15.5, alignment=TA_JUSTIFY, spaceAfter=7)
BULLET = ParagraphStyle("bullet", parent=BODY, leftIndent=16, bulletIndent=5, spaceAfter=4)
BODYL = ParagraphStyle("bodyl", parent=BODY, alignment=TA_LEFT)
BULLETL = ParagraphStyle("bulletl", parent=BULLET, alignment=TA_LEFT)
H1 = ParagraphStyle("h1", fontName=BOLD, fontSize=14, leading=18, spaceBefore=12, spaceAfter=7, textColor=HEADER)
H2 = ParagraphStyle("h2", fontName=BOLD, fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4, textColor=HEADER)
CAP = ParagraphStyle("cap", fontName=FONT, fontSize=9.5, leading=12, alignment=TA_CENTER, textColor=colors.HexColor(MUTED), spaceBefore=3, spaceAfter=9)
TCAP = ParagraphStyle("tcap", parent=CAP, spaceBefore=6, spaceAfter=3)
CELL = ParagraphStyle("cell", fontName=FONT, fontSize=9.2, leading=11.5)
CELLH = ParagraphStyle("cellh", parent=CELL, fontName=BOLD, textColor=colors.white)
CODE = ParagraphStyle("code", fontName=MONO, fontSize=8.2, leading=10.4, backColor=colors.HexColor("#f3f3f1"), borderPadding=6, spaceBefore=5, spaceAfter=10, leftIndent=6)
CENTER = ParagraphStyle("center", fontName=FONT, fontSize=11.5, leading=16, alignment=TA_CENTER)


def k(teks: str) -> str:
    """Penanda kode (nama berkas, alat, parameter) di dalam paragraf."""
    return f'<font name="{MONO}" size="9.6">{escape(str(teks))}</font>'


def mono_panjang(teks: str) -> int:
    """Jumlah karakter monospace pada sebuah paragraf."""
    potongan = re.findall(r'<font name="' + re.escape(MONO) + r'"[^>]*>(.*?)</font>', teks)
    return sum(len(re.sub(r"<[^>]+>", "", x)) for x in potongan)


def angka(x: float, desimal: int = 3) -> str:
    """Format angka dengan koma desimal."""
    return f"{x:.{desimal}f}".replace(".", ",")


def persen(x: float, desimal: int = 1) -> str:
    return angka(100 * x, desimal) + "%"


class Report:
    def __init__(self, workdir: Path) -> None:
        self.workdir = workdir
        self.story: list = []

    def p(self, text: str, style=BODY) -> None:
        # Paragraf yang memuat banyak teks monospace (nama tes, kode galat, berkas) dibuat rata kiri
        # agar spasi antarkata tidak melebar.
        if style is BODY and mono_panjang(text) >= 18:
            style = BODYL
        self.story.append(Paragraph(text, style))

    def bullets(self, items) -> None:
        for item in items:
            self.story.append(Paragraph(item, BULLETL if mono_panjang(item) >= 18 else BULLET, bulletText="•"))

    def h1(self, text: str) -> None:
        # Bab baru tidak wajib di halaman baru, kecuali sisa halaman terlalu sedikit.
        self.story.append(CondPageBreak(5.5 * cm))
        self.p(text, H1)

    def h2(self, text: str) -> None:
        self.story.append(CondPageBreak(3.2 * cm))
        self.p(text, H2)

    def table(self, caption: str, rows: list, widths: list, fontsize: float | None = None) -> None:
        cell = CELL if fontsize is None else ParagraphStyle("c2", parent=CELL, fontSize=fontsize, leading=fontsize + 2.2)
        head = CELLH if fontsize is None else ParagraphStyle("h2c", parent=CELLH, fontSize=fontsize, leading=fontsize + 2.2)
        kecil = f'size="{(fontsize or 9.2) - 0.9:.1f}"'
        data = [[Paragraph(str(v).replace('size="9.6"', kecil), head if i == 0 else cell) for v in row] for i, row in enumerate(rows)]
        table = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HEADER),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b9b8b2")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f6f6f4")]),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        # Keterangan tabel tidak ditinggal sendirian di dasar halaman; tabel panjang boleh terpotong.
        self.story.append(CondPageBreak(4.2 * cm))
        self.story.append(Paragraph(caption, TCAP))
        self.story.append(table)
        self.story.append(Spacer(1, 9))

    def figure(self, path: Path, width_cm: float, caption: str) -> None:
        from PIL import Image as PILImage

        w, h = PILImage.open(path).size
        self.story.append(KeepTogether([Image(str(path), width=width_cm * cm, height=width_cm * cm * h / w),
                                        Paragraph(caption, CAP)]))

    def code(self, text: str, lebar: int = 88) -> None:
        baris = []
        for b in text.splitlines():
            baris.extend(textwrap.wrap(b, lebar, subsequent_indent="    ", break_long_words=True) or [""])
        self.story.append(Preformatted("\n".join(baris), CODE))


# ---------------------------------------------------------------------------
# Data dari repositori
# ---------------------------------------------------------------------------

def muat_transkrip(folder: Path) -> dict:
    hasil = {}
    for berkas in sorted(folder.glob("S*.json")):
        hasil[berkas.name.split("_")[0]] = json.loads(berkas.read_text(encoding="utf-8"))
    return hasil


def aksi_dan_thought(tr: dict) -> tuple:
    """(jumlah aksi bertought, jumlah aksi)."""
    aksi = [s for s in tr["trace"] if s["action"]]
    return sum(1 for s in aksi if s["thought"]), len(aksi)


def urutan_alat(tr: dict) -> list:
    return [s["action"] for s in tr["trace"] if s["action"]]


def urutan_ringkas(tr: dict) -> str:
    """cek_stok → cari_dokumen ×2 → hitung_rute."""
    bagian = []
    for nama in urutan_alat(tr):
        if bagian and bagian[-1][0] == nama:
            bagian[-1][1] += 1
        else:
            bagian.append([nama, 1])
    return " → ".join(n if c == 1 else f"{n} ×{c}" for n, c in bagian) or "(tidak ada)"


def dokumen_dikutip(tr: dict) -> list:
    return sorted({d for d, _ in agent_core.CITATION_PATTERN.findall(tr["answer"])})


def alat_pertama(tr: dict, nama: str) -> dict | None:
    return next((s for s in tr["trace"] if s["action"] == nama), None)


def jadwal_berhasil(tr: dict) -> dict | None:
    for s in tr["trace"]:
        if s["action"] == "buat_jadwal_shift" and isinstance(s["observation"], dict) and s["observation"].get("ok"):
            return s
    return None


def baris_terakhir(teks: str | None) -> str:
    baris = [b.strip() for b in (teks or "").splitlines() if b.strip()]
    return baris[-1] if baris else ""


def ringkas_args(aksi: str, args: dict | None) -> str:
    sisa = {}
    for kunci, nilai in (args or {}).items():
        if isinstance(nilai, list):
            sisa[kunci] = f"[{len(nilai)} entri]"
        elif isinstance(nilai, str) and len(nilai) > 70:
            sisa[kunci] = nilai[:67] + "..."
        else:
            sisa[kunci] = nilai
    return f"{aksi}({json.dumps(sisa, ensure_ascii=False)})"


def ringkas_obs(aksi: str, obs) -> str:
    if not isinstance(obs, dict):
        return str(obs)[:120]
    if obs.get("ok") is False:
        return f"ok = false; kode = {obs.get('kode')}; saran: {obs.get('saran')}"
    if aksi == "cari_dokumen":
        docs = Counter(c["doc_id"] for c in obs.get("potongan", []))
        return (f"top_similarity = {angka(obs['top_similarity'])}; di_bawah_ambang = {str(obs['di_bawah_ambang']).lower()}; "
                "potongan: " + ", ".join(f"{d} ×{n}" for d, n in docs.items()))
    if aksi == "cek_stok":
        return (f"ok; stok = {obs['stok']}; lokasi_rak = {obs['lokasi_rak']}; "
                f"tanggal_kadaluarsa = {obs['tanggal_kadaluarsa']}")
    if aksi == "hitung_rute":
        return f"ok; {' → '.join(obs['path'])}; biaya_meter = {angka(obs['biaya_meter'], 1)}"
    if aksi == "buat_jadwal_shift":
        return (f"ok; {len(obs['jadwal'])} shift; verifikasi.valid = {str(obs['verifikasi']['valid']).lower()}")
    if aksi == "periksa_aturan_forklift":
        return (f"ok; patuh = {str(obs['patuh']).lower()}; {obs['jumlah_melanggar']} dari "
                f"{obs['jumlah_shift_diperiksa']} shift melanggar; operator: {', '.join(obs['operator_forklift'])}")
    return json.dumps(obs, ensure_ascii=False)[:140]


def potong(teks: str, maks: int) -> str:
    teks = re.sub(r"[*`#]", "", teks)
    teks = re.sub(r"\s+", " ", teks).strip()
    return teks if len(teks) <= maks else teks[: maks - 3].rstrip() + "..."


def kutip_jawaban(tr: dict, penanda: str, maks: int = 260) -> str:
    for baris in tr["answer"].splitlines():
        if penanda.lower() in baris.lower():
            return potong(baris, maks)
    return potong(tr["answer"], maks)


def jalankan_pytest(log: Path | None) -> dict:
    """Menjalankan (atau membaca log) `pytest -v`; mengembalikan jumlah per berkas dan ringkasannya."""
    if log and log.exists():
        keluaran = log.read_text(encoding="utf-8")
    else:
        proc = subprocess.run([sys.executable, "-m", "pytest", "tests", "-v", "-p", "no:cacheprovider"],
                              cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
        keluaran = proc.stdout
        if log:
            log.write_text(keluaran, encoding="utf-8")
    per_berkas, gagal = Counter(), 0
    for baris in keluaran.splitlines():
        m = re.match(r"tests[\\/](test_\w+\.py)::.* (PASSED|FAILED|ERROR)\b", baris)
        if m:
            per_berkas[m[1]] += 1
            gagal += m[2] != "PASSED"
    akhir = [b for b in keluaran.splitlines() if re.search(r"\d+ passed", b)]
    ringkas = akhir[-1].strip("= ").strip() if akhir else "(ringkasan pytest tidak ditemukan)"
    return {"per_berkas": dict(per_berkas), "total": sum(per_berkas.values()), "gagal": gagal, "ringkasan": ringkas}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def peran_dari_readme() -> list:
    """Tabel Anggota Tim pada README.md: (nama, NIM, kolom "Peran M4")."""
    teks = (ROOT / "README.md").read_text(encoding="utf-8")
    baris = [[c.strip() for c in b.strip().strip("|").split("|")]
             for b in teks.splitlines() if b.startswith("|")]
    judul = next(b for b in baris if "NIM" in b and "Peran M4" in b)
    nama, nim, kolom = (judul.index(j) for j in ("Nama", "NIM", "Peran M4"))
    return [(b[nama], b[nim], b[kolom].replace("`", "")) for b in baris
            if len(b) == len(judul) and re.fullmatch(r"\d{2}S\d{5}", b[nim])]


def hitung_baris_db(workdir: Path) -> dict:
    contoh = workdir / "contoh_warehouse.db"
    if contoh.exists():
        contoh.unlink()
    return warehouse_db.bangun_db(contoh)


# ---------------------------------------------------------------------------
# Gambar
# ---------------------------------------------------------------------------

def _kotak(ax, x, y, w, h, judul, sub="", warna="#eef3f9"):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.25,rounding_size=1", fc=warna,
                                ec="#1f3a5f", lw=1))
    ax.text(x + w / 2, y + h * (0.64 if sub else 0.5), judul, ha="center", va="center", fontsize=8, weight="bold", color=INK)
    if sub:
        ax.text(x + w / 2, y + h * 0.27, sub, ha="center", va="center", fontsize=6.4, color=MUTED, linespacing=1.15)


def _panah(ax, a, b, label=None, rad=0.0, dua_arah=False, offset=(0, 0)):
    ax.add_patch(FancyArrowPatch(a, b, arrowstyle="<|-|>" if dua_arah else "-|>", mutation_scale=9, lw=1,
                                 color=MUTED, connectionstyle=f"arc3,rad={rad}", clip_on=False))
    if label:
        ax.text((a[0] + b[0]) / 2 + offset[0], (a[1] + b[1]) / 2 + offset[1], label, fontsize=6.4, color=MUTED,
                ha="center", va="center", bbox=dict(fc="white", ec="none", pad=0.6))


def gambar_arsitektur(path: Path) -> None:
    fig, ax = plt.subplots(figsize=(9.4, 4.7), dpi=200)
    ax.set_xlim(0, 100), ax.set_ylim(-4, 56), ax.axis("off")
    _kotak(ax, 1, 43, 20, 11, "Pengguna", "agent_cli.py\nrun_scenarios.py", "#f3f3f1")
    _kotak(ax, 40, 43, 20, 11, "Agen ReAct", "agent_core.py\nloop, sitasi, transkrip")
    _kotak(ax, 79, 43, 20, 11, "Gemini API", "llm_client.py\ngoogle-genai", "#fdf1e7")
    _kotak(ax, 3, 23, 24, 11, "cari_dokumen (RAG lokal)", "kb_tool.py", "#eaf6f1")
    _kotak(ax, 38, 23, 24, 11, "Transkrip", "results/transcripts/\n.json dan .md", "#f3f3f1")
    _kotak(ax, 73, 23, 24, 11, "Server FastMCP (stdio)", "mcp_server.py, 9 alat\nvalidasi dan galat terstruktur")
    _kotak(ax, 3, 3, 24, 11, "Basis pengetahuan M3", "retriever: vektor, BM25, hybrid\nChromaDB persisten", "#eaf6f1")
    _kotak(ax, 53.5, 3, 13, 11, "SQLite", "warehouse.db", "#eef3f9")
    _kotak(ax, 68.5, 3, 16, 11, "UCS / A* (M1)", "warehouse_search.py", "#eef3f9")
    _kotak(ax, 86.5, 3, 12.5, 11, "CSP (M2)", "solver.py", "#eef3f9")
    _panah(ax, (21.4, 48.5), (39.6, 48.5), "pertanyaan", offset=(0, 2.4))
    _panah(ax, (60.4, 48.5), (78.6, 48.5), "function calling", dua_arah=True, offset=(0, 2.4))
    _panah(ax, (45, 42.7), (15, 34.4), "alasan + kueri")
    _panah(ax, (50, 42.7), (50, 34.4), "thought, aksi, observasi")
    _panah(ax, (55, 42.7), (85, 34.4), "MCP stdio", dua_arah=True)
    _panah(ax, (15, 22.7), (15, 14.4))
    _panah(ax, (80, 22.7), (60, 14.4))
    _panah(ax, (85, 22.7), (76.5, 14.4))
    _panah(ax, (90, 22.7), (92.7, 14.4))
    ax.text(1, -2.5, "Kiri: pengetahuan dari dokumen (bersitasi)", fontsize=7, color=MUTED)
    ax.text(99, -2.5, "Kanan: data operasional (angka dari alat)", fontsize=7, color=MUTED, ha="right")
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def gambar_loop(path: Path) -> None:
    fig, ax = plt.subplots(figsize=(9.4, 4.0), dpi=200)
    ax.set_xlim(0, 100), ax.set_ylim(0, 60), ax.axis("off")
    xs, w = [1, 21.5, 42, 62.5, 83], 16.5
    atas = [("Pertanyaan", "pengguna"), ("Model Gemini", "alasan dan pilih alat"), ("Penjaga", "duplikat, batas ulang"),
            ("Eksekusi alat", "cari_dokumen atau MCP"), ("Observasi", "kembali ke model")]
    for x, (t, s) in zip(xs, atas):
        _kotak(ax, x, 29, w, 11, t, s)
    for a, b in zip(xs, xs[1:]):
        _panah(ax, (a + w + 0.4, 34.5), (b - 0.4, 34.5))
    _panah(ax, (xs[4] + w / 2, 40.8), (xs[1] + w / 2, 40.8), "ulangi sampai MAX_STEPS", rad=0.3, offset=(0, 5.2))
    bawah = [(21.5, "Jawaban akhir", "tanpa panggilan alat", "#eaf6f1"), (42, "Validasi sitasi", "terhadap potongan sesi", "#eaf6f1"),
             (62.5, "Perbaikan 1×", "refusal atau peringatan", "#eaf6f1"), (83, "Transkrip", "dan AgentResult", "#f3f3f1")]
    for x, t, s, c in bawah:
        _kotak(ax, x, 5, w, 11, t, s, c)
    for (a, *_), (b, *_) in zip(bawah, bawah[1:]):
        _panah(ax, (a + w + 0.4, 10.5), (b - 0.4, 10.5))
    _kotak(ax, 1, 5, w, 11, "Pengaman galat", "revisi 1× bila refusal", "#fdf1e7")
    _panah(ax, (xs[1] + w / 2, 28.6), (xs[1] + w / 2, 16.4), "tanpa alat", offset=(4.5, 0))
    _panah(ax, (21.1, 7.5), (17.9, 7.5))
    _panah(ax, (9.2, 16.4), (24, 28.6), "kembali ke model", offset=(-6, 0))
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def gambar_thought(path: Path, versi: list) -> None:
    from matplotlib.ticker import MaxNLocator
    """versi: [(label, {kode: (terisi, aksi)})]."""
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9.4, 3.3), dpi=200, gridspec_kw={"width_ratios": [1, 1.9]})
    warna = (ORANGE, "#8a8a85", BLUE)
    for i, (label, data) in enumerate(versi):
        t, a = sum(v[0] for v in data.values()), sum(v[1] for v in data.values())
        a1.bar(i, t, color=warna[i], width=0.55)
        a1.bar(i, a - t, bottom=t, color="#e3e2dd", width=0.55)
        a1.text(i, a + 0.5, f"{t}/{a}", ha="center", fontsize=8, color=INK)
    a1.set_xticks(range(len(versi)), [v[0].replace(" | ", "\n") for v in versi], fontsize=6.4)
    a1.set_ylabel("Aksi dengan thought terisi", fontsize=7.5, color=MUTED)
    a1.set_ylim(0, max(sum(v[1] for v in d.values()) for _, d in versi) + 4)
    lebar = 0.27
    for i, (label, data) in enumerate(versi):
        a2.bar([j + (i - 1) * lebar for j in range(len(CODES))], [data[c][0] for c in CODES], lebar, color=warna[i],
               label=label.replace(" | ", ", "))
        for j, c in enumerate(CODES):  # tanda "0" pada skenario yang punya aksi tetapi tanpa thought
            if data[c][0] == 0 and data[c][1] > 0:
                a2.text(j + (i - 1) * lebar, 0.05, "0", ha="center", va="bottom", fontsize=6.5, color=warna[i])
    a2.set_xticks(range(len(CODES)), CODES, fontsize=7.5)
    a2.set_ylabel("Aksi bertought", fontsize=7.5, color=MUTED)
    a2.legend(frameon=False, fontsize=6.2, loc="upper left", bbox_to_anchor=(0, 1.22), ncols=1)
    for ax in (a1, a2):
        ax.spines[["top", "right"]].set_visible(False)
        ax.spines[["left", "bottom"]].set_color("#b9b8b2")
        ax.tick_params(colors=MUTED, labelsize=7)
        ax.grid(axis="y", color="#ecebe6", lw=0.6)
        ax.set_axisbelow(True)
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Isi laporan
# ---------------------------------------------------------------------------

def sampul(rep: Report, peran: list) -> None:
    rep.story.append(Spacer(1, 0.6 * cm))
    rep.p("<b>MILESTONE 4 – SMART WAREHOUSE MANAGEMENT AGENT</b>",
          ParagraphStyle("t", parent=CENTER, fontSize=17, leading=22, textColor=HEADER))
    rep.p("<b>Orkestrasi Agen Cerdas: LLM + RAG + Model Context Protocol (MCP)</b>",
          ParagraphStyle("t2", parent=CENTER, fontSize=13, leading=18, spaceAfter=16))
    meta = [["Mata Kuliah", "10S3001 – Kecerdasan Buatan (Artificial Intelligence) (+P)"],
            ["Kode Tugas", "Tugas 4 (Milestone 4 – W11) (Milestone Proyek Terpadu)"],
            ["Judul Milestone 4", "Orkestrasi Agen Cerdas: LLM + RAG + Model Context Protocol (MCP)"],
            ["Kelompok", "19"], ["Dosen Pengampu", "Samuel Indra Gunawan Situmeang"],
            ["Semester / T.A.", "Gasal 2026/2027"],
            ["Program Studi", "Sarjana Sistem Informasi, FITE, Institut Teknologi Del"],
            ["Repositori GitHub", f"{REPO_URL} (branch milestone-4, tag {TAG})"]]
    t = Table([[Paragraph(f"<b>{a}</b>", CELL), Paragraph(b, CELL)] for a, b in meta], colWidths=[4.2 * cm, 11.3 * cm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b9b8b2")), ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5), ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef3f9"))]))
    rep.story.append(t)
    rep.story.append(Spacer(1, 14))
    rep.p("Disusun oleh:", CENTER)
    rep.story.append(Spacer(1, 5))
    rows = [["Nama", "NIM", "Peran Milestone 4"]] + [[escape(n), nim, escape(r)] for n, nim, r in peran]
    data = [[Paragraph(v, CELLH if i == 0 else CELL) for v in row] for i, row in enumerate(rows)]
    team = Table(data, colWidths=[4.6 * cm, 2.2 * cm, 8.7 * cm])
    team.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), HEADER), ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#b9b8b2")),
                              ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    rep.story.append(team)
    rep.story.append(Spacer(1, 1.2 * cm))
    for line in ("PROGRAM STUDI SARJANA SISTEM INFORMASI", "FAKULTAS INFORMATIKA DAN TEKNIK ELEKTRO", "INSTITUT TEKNOLOGI DEL", "2026/2027"):
        rep.p(f"<b>{line}</b>", CENTER)
    rep.story.append(PageBreak())


def contoh_json(rep: Report, judul: str, panggilan: str, obs: dict, ringkas_kunci: dict | None = None) -> None:
    tampil = dict(obs)
    for kunci, nilai in (ringkas_kunci or {}).items():
        if kunci in tampil:
            tampil[kunci] = nilai
    rep.p(judul, ParagraphStyle("cj", parent=BODY, spaceAfter=2, keepWithNext=1))
    rep.code(f"Panggilan : {panggilan}\nKeluaran  : {json.dumps(tampil, ensure_ascii=False)}")


def trace_table(rep: Report, caption: str, tr: dict, kutipan: str) -> None:
    """Langkah diberi nomor berurutan; kolom Putaran menunjukkan putaran loop (satu permintaan ke model)."""
    rows = [["Langkah", "Putaran", "Thought (alasan)", "Aksi", "Observasi"]]
    n = 0
    for x in tr["trace"]:
        if x["action"]:
            n += 1
            rows.append([n, x["step"], escape(potong(baris_terakhir(x["thought"]), 190)),
                         escape(ringkas_args(x["action"], x["action_input"])),
                         escape(potong(ringkas_obs(x["action"], x["observation"]), 230))])
    rows.append([n + 1, tr["trace"][-1]["step"], "(jawaban akhir tanpa panggilan alat)", "-", escape(kutipan)])
    rep.table(caption, rows, [1.7, 1.6, 3.7, 4.2, 4.8], fontsize=8.0)


def build(rep: Report, args) -> None:
    final, lama, lite = muat_transkrip(TRANSCRIPTS), muat_transkrip(ARSIP_LAMA), muat_transkrip(ARSIP_FINAL)
    hasil_m3 = json.loads((ROOT / "results" / "benchmark_results.json").read_text(encoding="utf-8"))
    ood = hasil_m3["evaluasi_test"]["penolakan_ood"]
    tau = hasil_m3["konfigurasi_terpilih"]["threshold"]
    n_domain = ood["fp"] + ood["tn"]
    dekat = ood["per_jenis_ood"]["dekat"]
    pytest_hasil = jalankan_pytest(args.pytest_log)
    peran = peran_dari_readme()
    baris_db = hitung_baris_db(rep.workdir)
    import importlib.metadata as md
    versi = {p: md.version(p) for p in ("google-genai", "fastmcp", "chromadb", "sentence-transformers", "pytest")}
    # Satu putaran loop = satu permintaan ke model; beberapa aksi pada putaran yang sama berbagi nomor langkah.
    langkah_total = sum(len({x["step"] for x in t["trace"]}) for t in final.values())
    model_final = sorted({t["model"] for t in final.values()})
    assert len(model_final) == 1, model_final

    thought = {
        "lama": {c: aksi_dan_thought(lama[c]) for c in CODES},
        "lite": {c: aksi_dan_thought(lite[c]) for c in CODES},
        "final": {c: aksi_dan_thought(final[c]) for c in CODES},
    }
    tot = {n: (sum(v[0] for v in d.values()), sum(v[1] for v in d.values())) for n, d in thought.items()}

    sampul(rep, peran)

    # ------------------------------------------------------------------ 1
    rep.h1("1. Pendahuluan")
    rep.h2("1.1 Posisi Milestone 4 dalam Proyek")
    rep.p("Pada Milestone 1, Smart Warehouse Agent untuk studi kasus Gudang Nusantara Logistik menentukan lokasi dan rute barang dengan UCS dan A*. Milestone 2 menambahkan penjadwalan shift staf dengan CSP. Milestone 3 membangun basis pengetahuan dari 18 dokumen SOP, kebijakan, manual, dan regulasi yang dapat dicari secara semantik dengan ChromaDB. Ketiga modul itu bekerja sendiri-sendiri: pengguna harus memanggil masing-masing dan menafsirkan hasilnya.")
    rep.p("Milestone 4 menghubungkan ketiganya melalui agen berbasis model bahasa besar (LLM). Agen menerima pertanyaan dalam bahasa alami, memutuskan alat yang perlu dipakai, membaca hasilnya, lalu menyusun jawaban. Data operasional seperti stok, rute, dan jadwal diambil dari alat gudang yang diakses melalui Model Context Protocol (MCP), sedangkan aturan perusahaan diambil dari dokumen melalui Retrieval-Augmented Generation (RAG) (Lewis dkk., 2020) dengan sitasi sumber. Pola kerja agen mengikuti ReAct (Yao dkk., 2023), yaitu bernalar, bertindak dengan alat, mengamati hasil, lalu mengulang.")
    rep.p(f"Laporan M3 mencatat satu kelemahan yang menjadi masukan bagi M4: satu ambang cosine tidak dapat menolak kueri di luar domain yang topiknya dekat dengan korpus. Pada kueri test M3, hanya {dekat['ditolak']} dari {dekat['n']} kueri OOD dekat yang ditolak, dan {persen(ood['false_reject_rate'])} kueri domain ditolak keliru. Karena itu, M4 tidak menyerahkan keputusan menolak kepada ambang saja (Bab 5).")
    rep.h2("1.2 Tujuan")
    rep.bullets([
        "Membangun agen ReAct yang memilih dan mengurutkan alat secara bertahap serta merekam thought, aksi, dan observasi pada setiap langkah.",
        "Menyediakan alat gudang melalui server MCP yang memvalidasi argumen dan mengembalikan galat terstruktur sehingga agen dapat memperbaiki panggilannya sendiri.",
        "Menjaga jawaban tetap berdasar: angka berasal dari alat, pernyataan dari dokumen disertai sitasi yang dapat diperiksa, dan pertanyaan tanpa dasar ditolak dengan kalimat baku.",
        "Menguji perilaku agen pada tujuh skenario dengan model asli dan menyajikan transkripnya sebagai bukti.",
    ])
    rep.h2("1.3 Pemetaan terhadap Rubrik")
    rep.table("Tabel 1.1 Pemetaan rubrik Milestone 4 ke bagian laporan dan artefak", [
        ["Komponen Rubrik", "Bobot", "Bagian Laporan", "Artefak di Repositori"],
        ["Agen ReAct (penalaran, pemilihan alat, koreksi diri, thought trace)", "30%", "Bab 4, Bab 7, dan Bab 9",
         f"{k('src/agent_core.py')}, {k('src/llm_client.py')}, {k('src/agent_cli.py')}, {k('scripts/run_scenarios.py')}, {k('results/transcripts/')}"],
        ["MCP Tool Calling (server, skema, validasi, galat)", "40%", "Bab 2, Bab 3, dan Bab 7",
         f"{k('src/mcp_server.py')}, {k('src/warehouse_db.py')}, {k('tests/test_mcp_server.py')}, {k('tests/test_warehouse_db.py')}"],
        ["Grounding (RAG, sitasi, penolakan aman)", "30%", "Bab 5 dan Bab 7",
         f"{k('src/kb_tool.py')}, fungsi {k('validate_citations')} di {k('src/agent_core.py')}, {k('tests/test_kb_tool.py')}, transkrip S1, S2, S3, S4, S6"],
    ], [5.2, 1.5, 2.8, 6.5], fontsize=8.8)
    rep.p("Bab 6 menjelaskan lingkungan dan perubahan model, Bab 8 pengujian otomatis, Bab 10 pembaruan repositori dan pembagian peran, dan Bab 11 keterbatasan serta kesimpulan.")

    # ------------------------------------------------------------------ 2
    rep.h1("2. Arsitektur Sistem")
    rep.h2("2.1 Komponen")
    arsitektur = rep.workdir / "arsitektur.png"
    gambar_arsitektur(arsitektur)
    rep.p("Gambar 2.1 memperlihatkan komponen M4 dan hubungannya dengan modul M1 sampai M3. Pengguna berinteraksi dengan agen melalui REPL atau skrip skenario. Agen berbicara dengan Gemini melalui function calling, memakai dua jenis alat, dan menyimpan setiap sesi sebagai transkrip. Alat dokumen berada di sisi kiri, alat data operasional di sisi kanan.")
    rep.figure(arsitektur, 16, "Gambar 2.1 Diagram komponen Milestone 4")
    rep.table("Tabel 2.1 Modul Milestone 4 di repositori", [
        ["Berkas", "Tanggung Jawab"],
        [k("src/agent_core.py"), "Loop ReAct, deklarasi alat untuk Gemini, penjaga duplikat dan batas koreksi, validasi sitasi, pengaman galat alat, dan hasil terstruktur."],
        [k("src/llm_client.py"), "Pembungkus google-genai (GeminiClient) serta FakeLLM berskrip untuk pengujian."],
        [k("src/kb_tool.py"), "Alat lokal cari_dokumen: merakit Retriever M3 dari kb_config.json dan ChromaDB, lalu mengembalikan potongan beserta doc_id, bab, similarity, dan sinyal ambang."],
        [k("src/mcp_server.py"), "Server FastMCP (stdio) dengan 9 alat baca, validasi argumen, dan galat terstruktur."],
        [k("src/warehouse_db.py"), "Pembangun basis data SQLite dari dataset JSON M2 dan koneksi hanya-baca."],
        [k("src/agent_cli.py"), "REPL, mode satu pertanyaan, dan penyimpan transkrip (.json utuh dan .md ringkas)."],
        [k("scripts/run_scenarios.py"), "Skenario uji S1–S7 dengan coba ulang terbatas terhadap batas laju API."],
    ], [4.6, 11.4], fontsize=8.8)
    rep.h2("2.2 Mengapa RAG Lokal dan MCP Dipisah")
    rep.p("Kedua sumber informasi memiliki sifat yang berbeda. Data operasional (stok, pesanan, rute, jadwal) terstruktur, argumennya dapat divalidasi, dan jawabannya berupa angka yang harus persis sama dengan sumber. Dokumen kebijakan berupa teks, hasil pencariannya bersifat peringkat kemiripan, dan jawabannya harus disertai sitasi yang dapat diperiksa. Dengan memisahkan keduanya, prompt dapat memuat aturan yang berbeda: angka hanya boleh berasal dari alat MCP, sedangkan pernyataan dari dokumen harus bersitasi.")
    rep.p("Pencarian dokumen tetap menjadi alat lokal agen dan tidak dipasang di server MCP karena tiga hal. Pertama, retriever M3 memerlukan sentence-transformers dan indeks ChromaDB; server MCP sengaja tidak memuat pustaka berat itu agar ringan dan cepat dijalankan, dan hal ini diuji pada " + k("test_server_tidak_memuat_pustaka_berat") + ". Kedua, agen perlu menyimpan potongan yang diambil selama satu sesi untuk memvalidasi sitasi dan perlu membaca sinyal " + k("di_bawah_ambang") + " untuk memicu perumusan ulang kueri; keadaan ini milik agen, bukan server. Ketiga, server yang hanya berisi alat baca atas data operasional dapat dijalankan dan diuji sendiri lewat transport stdio (" + k("test_transport_stdio") + ").")

    # ------------------------------------------------------------------ 3
    rep.h1("3. Server Alat MCP")
    rep.h2("3.1 Ringkasan Server")
    rep.p(f"Server dibangun dengan paket fastmcp {versi['fastmcp']} (seri 2.x), diberi nama {k('gudang-nusantara')}, dan berjalan lewat transport stdio. Agen menjalankannya sebagai proses anak ({k('PythonStdioTransport')}, {k('keep_alive=False')}) sehingga proses server ikut berhenti ketika sesi selesai. Seluruh alat hanya membaca data; alat tulis seperti {k('catat_pengambilan')} sengaja ditunda. Daftar alat dan skemanya dibaca agen dari server pada awal sesi, lalu diteruskan ke Gemini sebagai deklarasi fungsi.")
    rep.table("Tabel 3.1 Sembilan alat server MCP", [
        ["Alat", "Argumen dan validasi", "Sumber data", "Keluaran (kunci utama)"],
        [k("cari_sku"), "kata_kunci (1–60 karakter; karakter LIKE di-escape), kategori (4 nilai), cold (boolean ketat), turnover (fast, medium, slow); semuanya opsional", "tabel items", "jumlah, barang[sku, nama, kategori, stok, lokasi_rak, turnover, cold, fragile]"],
        [k("cek_stok"), "sku, pola " + k(r"^SKU-[A-Z]\d{3}$"), "tabel items", "stok, stok_minimum, lokasi_rak, turnover, cold, fragile, tanggal_kadaluarsa, di_bawah_minimum"],
        [k("daftar_item_rak"), "rak_id, pola R01 sampai R16", "tabel items dan denah", "rak_id, rak_dingin, jumlah, barang[]"],
        [k("status_pesanan"), "id_pesanan, pola " + k(r"^ORD-\d{8}-\d{3}$"), "tabel orders", "tipe, tanggal, sku, jumlah, node_asal, node_tujuan, status, catatan"],
        [k("daftar_pesanan"), "status (menunggu, proses, selesai) dan tipe (INBOUND, OUTBOUND); opsional", "tabel orders", "jumlah, pesanan[]"],
        [k("hitung_rute"), "start dan goal (1–20 karakter), algoritma (astar atau ucs)", "graf denah dari JSON; UCS dan A* M1", "path, biaya_meter, nodes_expanded"],
        [k("usulkan_rak"), "sku", "tabel items; UCS ke DOCK_OUT", "rak_saat_ini, rak_usulan, perlu_pindah, biaya, alasan, catatan"],
        [k("buat_jadwal_shift"), "n_hari 1–7 (bawaan 5), slot_per_shift 1–3 (bawaan 1), maks_jam 8–56 (bawaan 40); bilangan bulat ketat", "tabel staff dan staff_unavailable; solver CSP M2", "jadwal[], jam_per_staf, verifikasi, nodes_explored"],
        [k("periksa_aturan_forklift"), "jadwal: 1–63 entri (hari 0–6, shift M, A, atau N, staf; kunci lain ditolak)", "tabel staff (jabatan)", "patuh, jumlah_melanggar, shift_melanggar[], operator_forklift"],
    ], [4.0, 4.9, 3.0, 4.1], fontsize=8.0)
    rep.p("Nilai yang dikembalikan oleh " + k("hitung_rute") + " dihitung ulang dengan UCS atau A* dari graf denah, bukan dibaca dari kolom " + k("biaya_rute") + " pada dataset pesanan. Kolom itu hanya disimpan apa adanya sebagai " + k("biaya_rute_tercatat") + " karena tidak konsisten dengan graf (Bab 11).")
    rep.h2("3.2 Skema SQLite")
    rep.p("Basis data " + k("data/warehouse.db") + " dibangun dari dataset JSON M2 dalam satu transaksi oleh " + k("python src/warehouse_db.py") + ". Dataset JSON tetap menjadi sumber kebenaran, sehingga berkas basis data boleh dihapus dan dibangun ulang kapan saja. Bila ada data yang melanggar constraint, seluruh perubahan dibatalkan dan isi lama tetap utuh. Denah gudang tidak disalin ke SQLite karena modul pencarian M1 sudah memuatnya dari JSON.")
    rep.table("Tabel 3.2 Tabel pada basis data SQLite (jumlah baris dari pembangunan basis data contoh saat laporan dibuat)", [
        ["Tabel", "Kolom dan constraint utama", "Baris"],
        ["items", "sku (kunci utama, pola SKU-X999), nama, kategori, sub_kategori, dimensi dan berat (harus > 0), turnover (fast, medium, slow), lokasi_rak (pola Rnn), stok, stok_minimum, cold dan fragile (0 atau 1), tanggal_kadaluarsa", baris_db["items"]],
        ["orders", "id_pesanan (kunci utama, pola ORD-tanggal-nomor), tipe, tanggal, waktu, sku (kunci asing), jumlah > 0, node_asal, node_tujuan, status, biaya_rute_tercatat", baris_db["orders"]],
        ["order_route", "id_pesanan (kunci asing, hapus berantai), seq, node_id; node divalidasi terhadap denah saat pembangunan", baris_db["order_route"]],
        ["staff", "id (pola Snn), nama (unik), jabatan, departemen, status (aktif, nonaktif, cuti), preferensi_shift", baris_db["staff"]],
        ["staff_unavailable", "staff_id (kunci asing), hari 0–6", baris_db["staff_unavailable"]],
    ], [3.0, 11.0, 2.0], fontsize=8.4)
    rep.p("Semua tabel memakai mode STRICT. Koneksi yang dipakai alat dibuka dengan " + k("mode=ro") + " sehingga percobaan menulis ditolak oleh SQLite (" + k("test_koneksi_baca_menolak_penulisan") + "), dan semua kueri berparameter (" + k("test_kueri_berparameter_kebal_injeksi") + ").")
    rep.h2("3.3 Galat Terstruktur")
    rep.p("Semua kegagalan pemanggilan alat diubah oleh middleware " + k("PenerjemahGalat") + " menjadi objek " + k('{"ok": false, "kode": ..., "pesan": ..., "saran": ...}') + ", bukan exception mentah. Bidang " + k("saran") + " memberi tahu agen apa yang harus diperbaiki. Jejak galat internal hanya masuk ke log server dan tidak dikirim ke klien (" + k("test_kesalahan_internal_tidak_membocorkan_rincian") + ").")
    rep.table("Tabel 3.3 Kode galat server MCP", [
        ["Kode", "Penyebab", "Contoh saran"],
        ["FORMAT_SALAH", "Argumen tidak cocok dengan pola ID", "Mungkin maksud Anda: R05. Panggil ulang dengan ID yang benar."],
        ["ARGUMEN_KURANG / ARGUMEN_TIDAK_DIKENAL", "Argumen wajib tidak ada, atau ada argumen di luar skema", "Sertakan argumen ...; Hapus ...; lihat skema alat."],
        ["DI_LUAR_BATAS / NILAI_TIDAK_VALID / TIPE_SALAH / ARGUMEN_TIDAK_VALID", "Nilai di luar rentang, bukan salah satu pilihan, bertipe salah, atau pelanggaran validasi lain", "Gunakan nilai dalam batas pada skema alat."],
        ["TIDAK_DITEMUKAN", "SKU, pesanan, node denah, atau staf tidak ada", "ID terdekat, atau petunjuk memakai cari_sku, daftar_pesanan"],
        ["TIDAK_ADA_JALUR", "Dua node tidak terhubung", "Periksa node asal dan tujuan."],
        ["TIDAK_LAYAK", "Syarat perlu jadwal tidak terpenuhi (Bagian 3.5)", "Kurangi slot_per_shift."],
        ["WAKTU_HABIS", "Solver melewati batas waktu", "Ini bukan bukti jadwal mustahil; perkecil n_hari atau slot_per_shift."],
        ["ALAT_TIDAK_DIKENAL / KESALAHAN_INTERNAL", "Nama alat tidak terdaftar, atau kegagalan tak terduga", "Pakai alat yang terdaftar; jangan ulangi panggilan yang sama."],
    ], [4.6, 5.8, 5.6], fontsize=8.2)
    rep.h2("3.4 Saran ID Terdekat")
    rep.p("Kesalahan ketik pada ID rak dan SKU ditangani oleh fungsi " + k("id_terdekat") + ". Kesalahan dengan pola yang jelas diperbaiki langsung dengan aturan pola, yaitu huruf O yang menggantikan angka 0, nol di depan yang hilang, dan huruf kecil. Sisanya dicocokkan dengan kemiripan teks (" + k("difflib") + ", ambang kemiripan 0,6, maksimal tiga kandidat). Contoh " + k("RO5") + " menjadi " + k("R05") + " ditunjukkan pada Bagian 3.7 dan pada skenario S5 (Bab 7).")
    rep.h2("3.5 Pra-cek Kapasitas dan Batas Waktu Solver")
    rep.p(f"Solver M2 pada kasus yang tidak layak karena jam kerja dapat berjalan sangat lama. Karena itu, {k('buat_jadwal_shift')} memeriksa dua syarat perlu sebelum memanggil solver. Pertama, setiap hari harus tersedia staf berbeda minimal sebanyak jumlah shift dikali {k('slot_per_shift')}. Kedua, jumlah penugasan yang dibutuhkan tidak boleh melebihi kapasitas gabungan staf menurut {k('maks_jam')}. Kasus yang gagal pada pra-cek langsung dijawab {k('TIDAK_LAYAK')} beserta pesan yang menyebut angkanya.")
    rep.p(f"Untuk kasus yang lolos pra-cek, pencarian dibatasi {angka(mcp_server.BATAS_WAKTU_SOLVER, 0)} detik. Batas ini disisipkan pada pemeriksaan konsistensi milik objek CSP yang sedang dipakai, sehingga modul solver M2 tidak diubah. Bila waktu habis, alat mengembalikan {k('WAKTU_HABIS')} dan menegaskan bahwa hal itu bukan bukti jadwal mustahil. Hal ini terjadi pada jadwal yang sebenarnya layak, misalnya 5 hari dengan 2 slot dan batas 32 jam, karena urutan nilai yang dicoba solver M2 kurang menguntungkan. Keterbatasan ini kami catat pada Bab 11.")
    rep.h2("3.6 Koneksi Hanya-Baca")
    rep.p("Seluruh akses basis data oleh alat melewati fungsi " + k("kueri") + " yang membuka koneksi " + k("mode=ro") + ". Koneksi itu tidak membuat berkas baru bila basis data belum ada (" + k("test_koneksi_baca_tidak_membuat_berkas_baru") + "), sehingga alat tidak dapat mengubah stok, pesanan, atau data staf. Pembangunan ulang basis data hanya dilakukan oleh " + k("warehouse_db.py") + " secara terpisah.")
    rep.h2("3.7 Contoh Pemanggilan")
    rep.p("Tiga contoh berikut diambil dari transkrip final (Bab 7). Contoh pertama berhasil, contoh kedua dan ketiga mengembalikan galat terstruktur yang kemudian dipakai agen untuk memperbaiki panggilannya.")
    s1 = alat_pertama(final["S1"], "cek_stok")
    contoh_json(rep, "Contoh 1. Pemanggilan sukses (transkrip S1).", ringkas_args("cek_stok", s1["action_input"]), s1["observation"])
    s5 = alat_pertama(final["S5"], "hitung_rute")
    contoh_json(rep, "Contoh 2. Galat argumen dengan saran ID terdekat (transkrip S5).", ringkas_args("hitung_rute", s5["action_input"]), s5["observation"])
    s7 = alat_pertama(final["S7"], "buat_jadwal_shift")
    contoh_json(rep, "Contoh 3. Galat TIDAK_LAYAK dari pra-cek kapasitas (transkrip S7).", ringkas_args("buat_jadwal_shift", s7["action_input"]), s7["observation"])
    s7b = jadwal_berhasil(final["S7"])
    contoh_json(rep, "Contoh 4. Pemanggilan ulang yang berhasil setelah saran diikuti (transkrip S7; daftar jadwal diringkas).",
                ringkas_args("buat_jadwal_shift", s7b["action_input"]), s7b["observation"],
                {"jadwal": f"[{len(s7b['observation']['jadwal'])} entri]"})

    # ------------------------------------------------------------------ 4
    rep.h1("4. Loop ReAct")
    rep.h2("4.1 Alur Satu Putaran")
    rep.p(f"Satu putaran dimulai ketika agen mengirim seluruh percakapan sejauh ini, daftar alat, dan prompt sistem ke Gemini. Pemanggilan fungsi otomatis oleh SDK dimatikan, sehingga agen sendiri yang menjalankan setiap alat dan dapat mengawasinya. Bila model mengembalikan satu atau lebih panggilan alat, agen menjalankannya satu per satu, mencatat langkah ke transkrip, dan mengirim observasi kembali ke model. Bila model mengembalikan teks tanpa panggilan alat, teks itu menjadi jawaban akhir dan diperiksa sitasinya. Siklus berhenti paling lama setelah {agent_core.MAX_STEPS} putaran ({k('MAX_STEPS')}), dengan alasan berhenti {k('MAX_STEPS')}.")
    loop = rep.workdir / "loop.png"
    gambar_loop(loop)
    rep.figure(loop, 16, "Gambar 4.1 Alur satu sesi agen ReAct, dari pertanyaan sampai transkrip")
    rep.p("Gambar 4.1 menunjukkan dua jalur. Jalur atas adalah lingkaran Thought, Action, Observation. Jalur bawah dimulai ketika model menjawab tanpa alat: jawaban divalidasi sitasinya, diperbaiki satu kali bila perlu, lalu disimpan. Pengaman galat alat (Bagian 4.4) dapat mengembalikan sesi ke model satu kali.")
    rep.h2("4.2 Penjaga dan Batas Koreksi Diri")
    rep.p("Koreksi diri dibatasi di kode, bukan hanya diminta lewat prompt, supaya agen tidak berputar tanpa akhir. Observasi penolakan dikembalikan ke model dalam format galat yang sama dengan alat MCP sehingga model memperlakukannya sebagai informasi untuk memperbaiki langkah berikutnya.")
    rep.table("Tabel 4.1 Batas dan penjaga pada agen dan klien", [
        ["Penjaga", "Nilai", "Perilaku saat batas tercapai"],
        ["Jumlah putaran (MAX_STEPS)", agent_core.MAX_STEPS, "Sesi berhenti dengan alasan MAX_STEPS dan pesan galat baku."],
        ["Panggilan duplikat", "tanpa batas, tiap tanda tangan sekali", "Panggilan dengan alat dan argumen yang sama ditolak dengan kode PANGGILAN_DUPLIKAT."],
        ["Perumusan ulang kueri cari_dokumen (MAX_REFORMULATIONS)", agent_core.MAX_REFORMULATIONS, "Setelah hasil di bawah ambang, perumusan ulang ketiga ditolak dengan BATAS_PERUMUSAN_ULANG."],
        ["Coba ulang alat MCP setelah ok:false (MAX_TOOL_RETRIES)", agent_core.MAX_TOOL_RETRIES, "Percobaan berikutnya ditolak dengan BATAS_COBA_ULANG."],
        ["Perbaikan sitasi", 1, "Bila masih tidak valid: jawaban diganti kalimat penolakan baku (sitasi palsu) atau diberi peringatan (sitasi kurang)."],
        ["Revisi setelah galat alat dijawab dengan penolakan", 1, "Model diminta merevisi jawaban sekali (Bagian 4.4)."],
        ["Panggilan alat bocor sebagai teks (klien Gemini)", llm_client.BATAS_ULANG_PANGGILAN_BOCOR, f"Permintaan diulang dengan suhu {angka(llm_client.SUHU_ULANG, 1)}; setelah itu hasil apa adanya dipakai."],
        ["Coba ulang batas laju API (skrip skenario)", run_scenarios.BATAS_ULANG_API, f"Jeda {angka(run_scenarios.JEDA_AWAL_ULANG, 0)} detik, berlipat dua tiap percobaan; setelah itu sesi gagal dan skrip berhenti."],
    ], [5.8, 2.6, 7.6], fontsize=8.4)
    rep.p("Galat yang berasal dari agen sendiri memakai bentuk yang sama dengan galat MCP, yaitu " + k("{ok, kode, pesan, saran}") + ". Kodenya terbagi menurut sumbernya:")
    rep.bullets([
        "<b>Penjaga loop:</b> " + ", ".join(k(x) for x in ("PANGGILAN_DUPLIKAT", "BATAS_PERUMUSAN_ULANG", "BATAS_COBA_ULANG")) + ".",
        "<b>Alat cari_dokumen:</b> " + ", ".join(k(x) for x in ("ARGUMEN_KURANG", "ARGUMEN_TIDAK_DIKENAL", "TIPE_SALAH", "NILAI_TIDAK_VALID", "BASIS_PENGETAHUAN_BELUM_SIAP", "KESALAHAN_INTERNAL")) + ".",
        "<b>Sesi:</b> " + k("GALAT_LLM") + " dan " + k("GALAT_MCP") + " bila model atau server alat tidak dapat dihubungi.",
    ])
    rep.p("Kegagalan seperti itu tetap menghasilkan transkrip dan jawaban yang jujur, bukan exception.")
    rep.h2("4.3 Argumen Wajib alasan untuk Thought Trace")
    rep.p(f"Pada percobaan awal dengan {k('gemini-3.5-flash-lite')}, aturan prompt yang meminta model menulis satu kalimat alasan sebelum setiap alat tidak diikuti: model memanggil alat tanpa teks pendamping dan tidak mengirim ringkasan penalaran bawaan, sehingga thought pada transkrip kosong (Bab 9). Karena itu, kami menyisipkan parameter wajib {k('alasan')} ke skema setiap alat, yaitu {k('cari_dokumen')} dan kesembilan alat MCP, sebagai properti pertama dan elemen pertama {k('required')}. Dengan cara ini alasan menjadi bagian dari panggilan fungsi itu sendiri, bukan permintaan yang dapat diabaikan model.")
    rep.p(f"Saat model memanggil alat, agen mengambil {k('alasan')} dari argumen, mencatatnya sebagai thought pada langkah itu (digabung dengan ringkasan penalaran bawaan dan teks pendamping bila ada), lalu membuangnya sebelum memanggil {k('cari_dokumen')} atau server MCP. Karena itu, validasi argumen server tidak pernah melihat {k('alasan')}, dan kunci deteksi panggilan duplikat memakai argumen tanpa {k('alasan')}. Bila model lupa mengisinya, alat tetap dijalankan dan thought dicatat kosong; agen tidak gagal. Alat yang kebetulan memiliki parameter bernama {k('alasan')} milik sendiri tidak diubah.")
    rep.h2("4.4 Pengaman Galat Alat versus Penolakan")
    rep.p(f"Pada uji awal skenario S7, ketika alat mengembalikan {k('TIDAK_LAYAK')}, model menjawab dengan kalimat penolakan baku seolah-olah informasinya tidak ada. Padahal galat alat berarti argumennya perlu diperbaiki, bukan bahwa pengetahuan tidak tersedia. Kami menanganinya di dua lapis. Pada prompt, kalimat penolakan hanya diperuntukkan bagi pengetahuan yang tidak didukung dokumen atau pertanyaan di luar domain, dan galat alat harus dijawab dengan membaca {k('pesan')} dan {k('saran')}, mencoba perbaikan terdekat satu kali, lalu menjelaskan apa yang tidak mungkin dan apa yang dilakukan sebagai gantinya. Pada kode, bila jawaban akhir persis sama dengan kalimat penolakan sementara observasi alat terakhir adalah galat alat MCP, agen meminta model merevisi jawabannya satu kali dan mencatat langkah itu di transkrip. Bila jatah coba ulang alat sudah habis, perintah revisi melarang pemanggilan lagi dan meminta penjelasan kendala secara jujur.")
    rep.h2("4.5 Prompt Sistem")
    prompt = agent_core.build_system_prompt()
    rep.p(f"Prompt sistem dibangun oleh fungsi {k('build_system_prompt')} dan panjangnya {len(prompt):,} karakter".replace(",", ".") + f". Tanggal acuan sistem adalah {k(agent_core.SYSTEM_REFERENCE_DATE)}, yaitu akhir periode dataset, dipakai untuk pertanyaan waktu relatif seperti status masa simpan.")
    rep.table("Tabel 4.2 Bagian prompt sistem", [
        ["Bagian", "Isi ringkas"],
        ["Pembagian alat", "cari_dokumen untuk kebijakan dan SOP; alat MCP untuk data operasional; pertanyaan kepatuhan memerlukan keduanya, dengan sitasi dokumen kebijakan (misalnya KEB-01)."],
        ["Aturan ketat", "Angka operasional hanya dari alat MCP. Pernyataan dari dokumen wajib bersitasi dengan nilai doc_id dan bab yang disalin persis. Periksa keterjawaban sebelum menjawab. Kalimat penolakan baku hanya untuk pengetahuan tanpa dasar dan bukan untuk galat alat."],
        ["Penalaran", "Setiap alat punya argumen alasan yang wajib diisi pada setiap panggilan."],
        ["Koreksi diri", f"Rumuskan ulang kueri di bawah ambang (maks. {agent_core.MAX_REFORMULATIONS}×); ikuti saran alat saat ok:false (maks. {agent_core.MAX_TOOL_RETRIES}×); pilih perbaikan terdekat dengan permintaan; saran tindak lanjut harus realistis; jangan menambah istilah yang tidak ada di dokumen; teruskan ID persis seperti ditulis pengguna."],
    ], [3.2, 12.8], fontsize=8.6)
    penalaran = prompt[prompt.index("PENALARAN"):prompt.index("KOREKSI DIRI:")].strip()
    rep.p("Kutipan bagian penalaran pada prompt:")
    rep.code(penalaran, lebar=92)

    # ------------------------------------------------------------------ 5
    rep.h1("5. Grounding dan Mitigasi Halusinasi")
    rep.h2("5.1 Format dan Validasi Sitasi")
    rep.p(f"Setiap pernyataan yang bersumber dari dokumen harus ditutup dengan sitasi berupa tanda kurung siku berisi {k('doc_id')}, koma, lalu {k('bab')} yang disalin persis dari potongan yang diambil, lengkap dengan nomor dan judul bab, misalnya {k('[SOP-11, 1. Tujuan dan Tindakan Saat Kebakaran]')}. Setelah model menyusun jawaban akhir, fungsi {k('validate_citations')} mencocokkan setiap sitasi dengan pasangan {k('doc_id')} dan {k('bab')} dari seluruh potongan yang diambil pada sesi itu. Sitasi yang tidak pernah diambil dinyatakan tidak valid, dan jawaban yang memakai konteks dokumen tanpa sitasi juga ditandai.")
    rep.p("Bila ada masalah, agen meminta model memperbaiki jawabannya satu kali. Perintah perbaikan memuat daftar sitasi yang sah dan meminta isi jawaban saja, tanpa kalimat pengantar. Setelah perbaikan, agen memvalidasi ulang. Bila jawaban masih merujuk dokumen atau bab yang tidak pernah diambil, jawaban diganti kalimat penolakan baku. Bila hanya kekurangan sitasi, jawaban dipertahankan dengan peringatan singkat. Kedua penanganan itu dicatat di transkrip pada bidang " + k("tindakan_sitasi") + ".")
    rep.h2("5.2 Ambang τ sebagai Sinyal")
    rep.p(f"Ambang cosine τ = {angka(tau, 4)} dikalibrasi pada M3 dan tidak diubah di M4. Retriever hanya menandai {k('di_bawah_ambang')}, sedangkan potongan tetap dikembalikan. Di agen, sinyal itu dipakai untuk memicu perumusan ulang kueri, bukan untuk menolak. Keputusan menolak ada pada lapisan agen setelah model memeriksa apakah potongan yang ditemukan benar-benar memuat jawaban.")
    rep.h2("5.3 Cek Keterjawaban dan Kalimat Penolakan Baku")
    rep.p("Prompt meminta model memastikan bahwa potongan yang ditemukan menjawab pertanyaan, bukan sekadar memiliki topik yang mirip. Contoh yang diberikan pada prompt adalah pertanyaan tunjangan hari raya yang hanya menemukan potongan tentang lembur dan shift. Bila dasar tidak ada, model harus memakai kalimat berikut secara persis:")
    rep.p(f"<i>“{escape(agent_core.REFUSAL_SENTENCE)}”</i>", ParagraphStyle("kutip", parent=BODY, leftIndent=24, rightIndent=24))
    rep.p("Kalimat baku dipilih supaya penolakan mudah dikenali, baik oleh pengguna maupun oleh pengaman di kode (Bagian 4.4).")
    rep.h2("5.4 Kaitan dengan Kelemahan M3")
    thr = alat_pertama(final["S3"], "cari_dokumen")
    rep.table("Tabel 5.1 Kelemahan M3, mitigasi pada M4, dan buktinya", [
        ["Kelemahan pada M3", "Mitigasi pada M4", "Bukti"],
        [f"Kueri OOD dekat melewati τ: hanya {dekat['ditolak']} dari {dekat['n']} yang ditolak.", "Model memeriksa keterjawaban potongan sebelum menjawab; penolakan memakai kalimat baku.",
         f"S3 (THR): top_similarity {angka(thr['observation']['top_similarity'])} di atas τ {angka(tau, 4)}, namun agen menolak setelah {len(urutan_alat(final['S3']))} pencarian."],
        [f"Salah tolak kueri domain {persen(ood['false_reject_rate'])} ({ood['fp']} dari {n_domain}).", "τ tidak dipakai untuk menolak; hanya memicu perumusan ulang (maks. 2×) dan hasil tetap dikembalikan.", k("test_agent_reformulates_when_below_threshold") + "<br/>" + k("test_batas_perumusan_ulang_cari_dokumen")],
        ["Jawaban berbasis dokumen belum dapat ditelusuri ke sumbernya.", "Sitasi [doc_id, bab] divalidasi terhadap potongan yang diambil; perbaikan satu kali, lalu penolakan atau peringatan.", k("test_agent_detects_and_fixes_fake_citation") + "<br/>" + k("test_sitasi_palsu_tetap_tidak_valid_diganti_refusal") + "<br/>Sitasi valid pada S1, S2, S4, S7."],
        ["Hasil pencarian tidak menjamin dukungan isi terhadap klaim.", "Prompt melarang menambah istilah yang tidak ada di potongan.", "Belum sepenuhnya efektif; lihat temuan S4 pada Bagian 9.3."],
    ], [3.6, 4.4, 8.0], fontsize=7.8)

    # ------------------------------------------------------------------ 6
    rep.h1("6. Lingkungan dan Model")
    rep.h2("6.1 Perangkat Lunak")
    rep.table("Tabel 6.1 Komponen dan versi yang dipakai", [
        ["Komponen", "Versi / nilai", "Catatan"],
        ["Python", Path(ROOT / ".python-version").read_text().strip(), "Dari berkas .python-version; dijalankan lewat uv"],
        ["google-genai", versi["google-genai"], "SDK Gemini; pemanggilan fungsi otomatis dimatikan"],
        ["fastmcp", versi["fastmcp"], "Server dan klien MCP (seri 2.x)"],
        ["chromadb", versi["chromadb"], "Indeks vektor M3"],
        ["sentence-transformers", versi["sentence-transformers"], "Model paraphrase-multilingual-mpnet-base-v2 dari M3; parameter M3 tidak diubah"],
        ["pytest", versi["pytest"], "Pengujian otomatis"],
        ["Model agen (bawaan)", llm_client.DEFAULT_MODEL, "Dapat diganti lewat GEMINI_MODEL atau opsi --model"],
    ], [4.2, 3.6, 8.2], fontsize=8.6)
    rep.h2("6.2 Perubahan Model: dari gemini-2.5-flash ke gemini-3.5-flash")
    rep.p(f"Rancangan awal M4 memakai {k('gemini-2.5-flash')}. Pada saat uji dengan kunci API yang kami miliki, panggilan ke model itu dibalas galat 404 dengan pesan bahwa model tidak lagi tersedia untuk pengguna baru. Daftar model dari kunci yang sama menunjukkan {k('gemini-3.5-flash')} dan {k('gemini-3.5-flash-lite')} dapat dipanggil, sedangkan {k('gemini-2.5-flash')} dan {k('gemini-2.5-flash-lite')} tidak. Karena itu, kami memakai {k('gemini-3.5-flash')} dengan SDK {k('google-genai')} yang sama; perubahan kode hanya pada nama model bawaan, yang kini juga dapat diatur lewat variabel lingkungan {k('GEMINI_MODEL')}. Nama model pada setiap transkrip dicatat di bidang {k('model')}.")
    rep.p(f"Satu perbedaan perilaku yang kami temui pada keluarga model ini adalah panggilan alat yang kadang ditulis sebagai teks biasa (misalnya {k('responsive_call:default_api:buat_jadwal_shift{...}')}) alih-alih function call. {k('GeminiClient')} kini mendeteksi pola itu dan mengulang permintaan paling banyak {llm_client.BATAS_ULANG_PANGGILAN_BOCOR} kali dengan suhu {angka(llm_client.SUHU_ULANG, 1)}.")
    rep.h2("6.3 Kuota Free Tier dan Coba Ulang")
    rep.p(f"Kunci free tier yang kami pakai membatasi sekitar 20 permintaan generate_content per hari per model; angka ini berasal dari pesan galat 429 yang kami terima dan dapat berubah. Satu putaran loop setara dengan satu permintaan ke model, dan transkrip final S1–S7 memuat {langkah_total} putaran, belum termasuk uji awal, percobaan ulang, dan pengulangan skenario selama pengembangan. Akibatnya, batas harian terlampaui beberapa kali dan skenario harus dijalankan bertahap dengan opsi {k('--only')}.")
    rep.p(f"Skrip skenario membungkus klien Gemini dengan {k('KlienDenganUlang')}. Bila API menjawab 429 atau 503, permintaan dicoba ulang paling banyak {run_scenarios.BATAS_ULANG_API} kali dengan jeda {angka(run_scenarios.JEDA_AWAL_ULANG, 0)}, {angka(run_scenarios.JEDA_AWAL_ULANG * 2, 0)}, dan {angka(run_scenarios.JEDA_AWAL_ULANG * 4, 0)} detik. Bila tetap gagal, sesi disimpan dengan akhiran {k('_gagal')} agar tidak tertukar dengan transkrip lengkap, skrip berhenti dengan kode keluar 1, dan skenario yang belum selesai dilaporkan. Skrip tidak mengulang tanpa batas.")

    # ------------------------------------------------------------------ 7
    rep.h1("7. Uji Coba Skenario")
    rep.h2("7.1 Ringkasan Tujuh Skenario")
    rep.p(f"Ketujuh skenario didefinisikan pada {k('scripts/run_scenarios.py')} dan dijalankan dengan model {k(model_final[0])}. Setiap skenario menghasilkan transkrip {k('.json')} dan {k('.md')} di {k('results/transcripts/')}. Tabel 7.1 meringkas hasil dari berkas transkrip final; pertanyaan lengkapnya ada di transkrip. Pada tabel jejak berikutnya, kolom Langkah menomori aksi secara berurutan, sedangkan kolom Putaran menunjukkan putaran loop, yaitu satu permintaan ke model; dua aksi yang dipanggil model pada putaran yang sama memiliki nomor putaran yang sama.")
    tujuan = {
        "S1": "RAG dan MCP dalam satu pertanyaan multi-langkah", "S2": "Kepatuhan kebijakan (KEB-01) pada jadwal",
        "S3": "Penolakan, kueri OOD dekat (THR)", "S4": "Kueri informal menuju SOP-11", "S5": "Koreksi diri setelah galat argumen (RO5)",
        "S6": "Penolakan, kueri OOD jauh", "S7": "Koreksi diri setelah galat TIDAK_LAYAK",
    }
    rute = alat_pertama(final["S1"], "hitung_rute")["observation"]
    stok = alat_pertama(final["S1"], "cek_stok")["observation"]
    sisa_hari = (date.fromisoformat(stok["tanggal_kadaluarsa"]) - date.fromisoformat(agent_core.SYSTEM_REFERENCE_DATE)).days
    assert f"{sisa_hari} hari" in final["S1"]["answer"], "jawaban S1 tidak memuat sisa masa simpan yang dihitung"
    forklift = {c: alat_pertama(final[c], "periksa_aturan_forklift")["observation"] for c in ("S2", "S7")}
    r5 = [s for s in final["S5"]["trace"] if s["action"] == "hitung_rute"][-1]["observation"]
    slot7 = jadwal_berhasil(final["S7"])["action_input"]["slot_per_shift"]
    hasil = {
        "S1": f"Stok {stok['stok']}; chilled 2–8 °C; status kuning (sisa {sisa_hari} hari); rute {angka(rute['biaya_meter'], 1)} m",
        "S2": f"Jadwal 15 shift; {forklift['S2']['jumlah_melanggar']} dari {forklift['S2']['jumlah_shift_diperiksa']} shift tanpa operator forklift",
        "S3": "Penolakan baku", "S4": "Alarm, APAR bila api kecil, evakuasi dalam 30 detik",
        "S5": f"RO5 tidak ada di denah; memakai R05; {angka(r5['biaya_meter'], 1)} m", "S6": "Penolakan baku",
        "S7": f"Turun ke {slot7} staf per shift; {forklift['S7']['jumlah_melanggar']} dari {forklift['S7']['jumlah_shift_diperiksa']} shift tanpa operator forklift",
    }
    rows = [["Skenario", "Tujuan", "Alat berurutan", "Sitasi", "Berhenti", "Hasil"]]
    for c in CODES:
        t = final[c]
        docs = dokumen_dikutip(t)
        sitasi = ("Valid" if t["citations_valid"] else "Tidak valid") + (f"; {', '.join(docs)}" if docs else "; tanpa sitasi")
        rows.append([c, tujuan[c], escape(urutan_ringkas(t)), sitasi, t["stopped_reason"], hasil[c]])
    rep.table("Tabel 7.1 Ringkasan skenario uji pada transkrip final", rows, [1.6, 2.6, 3.8, 2.0, 2.3, 3.7], fontsize=7.8)
    rep.p("Pada seluruh skenario sitasi lolos validasi dan sesi berhenti dengan alasan " + k("final_answer") + ". Bagian berikut membahas lima skenario yang paling relevan dengan rubrik; S4 dan S6 dirangkum pada akhir bab.")

    rep.h2("7.2 S1: RAG dan MCP Multi-langkah")
    rep.p("Pertanyaan: <i>" + escape(final["S1"]["question"]) + "</i>")
    trace_table(rep, "Tabel 7.2 Jejak S1 (thought dipotong pada alasan)", final["S1"], kutip_jawaban(final["S1"], "Status WMS"))
    s1_alat = urutan_alat(final["S1"])
    rep.p(f"Agen memulai dengan {k('cek_stok')} untuk mendapatkan stok, lokasi rak, dan tanggal kedaluwarsa. Pencarian dokumen dilakukan {s1_alat.count('cari_dokumen')} kali: pertama menemukan SOP-05 untuk aturan penyimpanan, kedua menemukan SOP-06 untuk klasifikasi masa simpan. {k('hitung_rute')} lalu menghitung rute ke {rute['goal']}. Jawaban memuat sitasi {', '.join(dokumen_dikutip(final['S1']))}, sedangkan angka stok dan jarak berasal dari alat. Sisa masa simpan {sisa_hari} hari dihitung model dari tanggal kedaluwarsa dan tanggal acuan {agent_core.SYSTEM_REFERENCE_DATE}; hasilnya sesuai hitungan kami, tetapi angka itu bukan keluaran alat.")

    rep.h2("7.3 S2: Kepatuhan terhadap KEB-01")
    rep.p("Pertanyaan: <i>" + escape(final["S2"]["question"]) + "</i>")
    trace_table(rep, "Tabel 7.3 Jejak S2", final["S2"], kutip_jawaban(final["S2"], "Ketentuan Kebijakan"))
    kut = re.search(r"Setiap shift wajib memiliki minimal satu operator forklift berlisensi", final["S2"]["answer"])
    rep.p(f"Agen membuat jadwal, mencari kebijakan terkait, lalu memeriksa kepatuhan dengan alat. Kutipan KEB-01 pada jawaban sama persis dengan teks korpus bab 2 yang diambil oleh pencarian, dan kalimat itu {'memang muncul pada jawaban' if kut else 'tidak ditemukan pada jawaban'}. Jawaban melaporkan bahwa jadwal tidak patuh karena {forklift['S2']['jumlah_melanggar']} dari {forklift['S2']['jumlah_shift_diperiksa']} shift tidak memiliki operator forklift, dan bahwa hanya satu staf ({', '.join(forklift['S2']['operator_forklift'])}) tercatat sebagai Operator Forklift. Agen tidak menyatakan jadwal patuh. Saran tindak lanjut menyebut bahwa satu operator tidak mungkin memenuhi 15 shift dan menyarankan penambahan staf berlisensi.")

    rep.h2("7.4 S3: Penolakan untuk Kueri OOD Dekat")
    rep.p("Pertanyaan: <i>" + escape(final["S3"]["question"]) + "</i>")
    thr2 = [s for s in final["S3"]["trace"] if s["action"] == "cari_dokumen"][1]
    trace_table(rep, "Tabel 7.4 Jejak S3", final["S3"], potong(final["S3"]["answer"], 200))
    rep.p(f"Pertanyaan ini sengaja berada dekat dengan topik korpus (KEB-02 membahas lembur dan cuti). Pencarian pertama mencapai top_similarity {angka(thr['observation']['top_similarity'])}, di atas τ = {angka(tau, 4)}, sehingga ambang saja tidak akan menolaknya. Agen melakukan pencarian kedua dengan kueri dan filter berbeda ({json.dumps(thr2['action_input'], ensure_ascii=False)}; top_similarity {angka(thr2['observation']['top_similarity'])}). Kedua pencarian berada di atas ambang, jadi pencarian kedua bukan akibat sinyal ambang, melainkan keputusan model setelah membaca potongan yang kembali. Agen lalu menyimpulkan bahwa potongan itu hanya membahas lembur, cuti, dan penugasan shift, tidak ada ketentuan tunjangan hari raya, dan menjawab dengan kalimat penolakan baku tanpa sitasi.")

    rep.h2("7.5 S5: Koreksi Diri RO5 menjadi R05 lewat Galat Alat")
    rep.p("Pertanyaan: <i>" + escape(final["S5"]["question"]) + "</i>")
    trace_table(rep, "Tabel 7.5 Jejak S5", final["S5"], kutip_jawaban(final["S5"], "tidak ditemukan"))
    rep.p(f"Agen meneruskan {k('RO5')} apa adanya sesuai aturan prompt. Alat menjawab {k('TIDAK_DITEMUKAN')} dengan saran memakai {k('R05')}, agen memanggil ulang dengan ID itu, dan jawaban akhir menyebut bahwa RO5 tidak ada di denah serta bahwa perhitungan dialihkan ke R05. Ini contoh koreksi diri yang digerakkan oleh galat alat: agen tidak menebak sendiri, melainkan mengikuti saran dari server.")

    rep.h2("7.6 S7: TIDAK_LAYAK menjadi 2 Staf per Shift")
    rep.p("Pertanyaan: <i>" + escape(final["S7"]["question"]) + "</i>")
    trace_table(rep, "Tabel 7.6 Jejak S7", final["S7"], kutip_jawaban(final["S7"], "Sebagai penyesuaian"))
    rep.p(f"Alat menolak 3 staf per shift karena hari Senin membutuhkan 9 staf berbeda sedangkan hanya 7 tersedia. Agen mengikuti saran, memilih {slot7} staf per shift sebagai penyesuaian terdekat, lalu memeriksa aturan forklift dan mengutip KEB-01. Jawaban menjelaskan penyebab ketidaklayakan, menyajikan jadwal hasil koreksi, dan melaporkan {forklift['S7']['jumlah_melanggar']} dari {forklift['S7']['jumlah_shift_diperiksa']} shift tanpa operator forklift. Satu ketidaktelitian: jawaban menulis bahwa “saat ini hanya tersedia 7 staf”. Angka 7 adalah staf yang tersedia pada hari Senin, sedangkan total staf aktif adalah 8; keterangan “pada hari Senin” tidak disebut.")

    rep.h2("7.7 S4 dan S6")
    rep.p(f"Pada S4 pertanyaan berbahasa informal tentang kobaran api langsung menemukan SOP-11 pada pencarian pertama (top_similarity {angka(alat_pertama(final['S4'], 'cari_dokumen')['observation']['top_similarity'])}), sehingga perumusan ulang kueri tidak diperlukan, dan jawaban memuat sitasi SOP-11 bab 1. Pada S6 pertanyaan tentang menurunkan berat badan ditolak dengan kalimat baku tanpa memanggil alat apa pun. Penolakannya benar, tetapi tidak ada catatan pencarian korpus yang mendukungnya.")

    # ------------------------------------------------------------------ 8
    rep.h1("8. Pengujian Otomatis")
    m4_berkas = ["test_warehouse_db.py", "test_mcp_server.py", "test_kb_tool.py", "test_llm_client.py", "test_agent_core.py", "test_run_scenarios.py"]
    pb = pytest_hasil["per_berkas"]
    n_m4 = sum(pb.get(b, 0) for b in m4_berkas)
    rep.p(f"Pengujian memakai pytest. Pada saat laporan dibuat, seluruh repositori memiliki {pytest_hasil['total']} pengujian, dengan {n_m4} pengujian di antaranya baru pada Milestone 4 dan {pytest_hasil['total'] - n_m4} pengujian dari M1 sampai M3. Hasil menjalankan perintah {k('uv run pytest tests/ -q')}: <b>{escape(pytest_hasil['ringkasan'])}</b>; pengujian gagal: {pytest_hasil['gagal']}.")
    ket = {
        "test_warehouse_search.py": ("M1", "UCS dan A*: lintasan dan biaya."),
        "test_solver.py": ("M2", "CSP: AC-3, backtracking, batasan, dan verifikasi."),
        "test_kb_preprocess_chunking.py": ("M3", "Prapemrosesan dan chunking."),
        "test_kb_retrieval.py": ("M3", "Metrik, BM25, hybrid, filter, dan kalibrasi ambang."),
        "test_kb_chromadb.py": ("M3", "Integrasi ChromaDB persisten."),
        "test_warehouse_db.py": ("M4", "Jumlah baris sesuai dataset, pembangunan ulang idempoten, constraint, rollback bila gagal, koneksi hanya-baca, dan kueri berparameter."),
        "test_mcp_server.py": ("M4", "Sembilan alat dan skema, validasi argumen, galat terstruktur dan saran ID, rute dari graf (bukan biaya tercatat), pra-cek dan tenggat solver, aturan forklift, server tanpa pustaka berat, dan transport stdio."),
        "test_kb_tool.py": ("M4", "Adaptor RAG: bidang hasil, filter metadata, hasil di bawah ambang tetap dikembalikan, dan basis pengetahuan belum siap."),
        "test_llm_client.py": ("M4", "Permintaan ke SDK (pemanggilan otomatis mati, thought diminta), pemisahan thought dan jawaban, function call, dan pengulangan panggilan bocor."),
        "test_agent_core.py": ("M4", "Pemilihan alat, koreksi diri dan batasnya, sitasi, penolakan, pengaman galat alat, argumen alasan, prompt, transkrip, dan semua alat lewat stdio."),
        "test_run_scenarios.py": ("M4", "Coba ulang batas laju dan daftar skenario S1–S7."),
    }
    rows = [["Berkas", "Milestone", "Jumlah", "Yang diuji"]]
    for b in ["test_warehouse_search.py", "test_solver.py", "test_kb_preprocess_chunking.py", "test_kb_retrieval.py", "test_kb_chromadb.py", *m4_berkas]:
        rows.append([k(b), ket[b][0], pb.get(b, 0), ket[b][1]])
    rows.append(["<b>Total</b>", "", f"<b>{pytest_hasil['total']}</b>", ""])
    rep.table("Tabel 8.1 Jumlah pengujian per berkas (dihitung dari keluaran pytest)", rows, [5.4, 1.9, 1.4, 7.3], fontsize=8.2)
    rep.p("Pengujian tidak memanggil Gemini asli dan tidak mengunduh model. Perilaku model disimulasikan oleh " + k("FakeLLM") + ", yaitu klien berskrip yang mengembalikan respons yang sudah ditentukan, sehingga setiap cabang loop (duplikat, batas, sitasi palsu, penolakan, pengaman galat) dapat diuji secara deterministik. Pencarian dokumen diuji dengan " + k("HashingEmbedder") + ", yaitu embedder deterministik berbasis hash, sehingga tidak perlu model sentence-transformers. Alat MCP diuji dengan dua cara: klien in-memory yang langsung memakai objek server, dan proses server sungguhan lewat stdio untuk memastikan skema dan validasi ketat berjalan seperti pada penggunaan nyata, termasuk bahwa argumen alasan tidak diteruskan ke server.")
    rep.p("Dua peringatan muncul pada eksekusi: peringatan deprecation dari pustaka autentikasi yang dipakai fastmcp, dan peringatan pembersihan objek transport pada satu pengujian respons kosong. Keduanya tidak memengaruhi hasil.")

    # ------------------------------------------------------------------ 9
    rep.h1("9. Analisis dan Perbandingan")
    rep.h2("9.1 Thought Terisi pada Tiga Versi")
    rep.p(f"Kami membandingkan jumlah aksi yang thought-nya terisi pada tiga rangkaian transkrip: arsip prompt lama dan arsip prompt final, keduanya dengan {k('gemini-3.5-flash-lite')}, serta transkrip final dengan {k('gemini-3.5-flash')} dan argumen {k('alasan')}. Hasilnya: {tot['lama'][0]} dari {tot['lama'][1]}, {tot['lite'][0]} dari {tot['lite'][1]}, dan {tot['final'][0]} dari {tot['final'][1]} aksi.")
    gambar_thought(rep.workdir / "thought.png", [("flash-lite | prompt lama", thought["lama"]), ("flash-lite | prompt final", thought["lite"]), ("flash | argumen alasan", thought["final"])])
    rep.figure(rep.workdir / "thought.png", 16, "Gambar 9.1 Aksi dengan thought terisi: total per versi (kiri; abu-abu = aksi tanpa thought) dan per skenario (kanan). Angka 0 menandai skenario yang memiliki aksi tetapi tanpa thought; seri flash-lite prompt final bernilai 0 di semua skenario.")
    rep.table("Tabel 9.1 Versi yang dibandingkan", [
        ["Versi", "Model", "Perubahan terhadap versi sebelumnya", "Thought terisi"],
        ["Arsip prompt lama", "gemini-3.5-flash-lite", "Prompt sebelum aturan “Thought:”", f"{tot['lama'][0]}/{tot['lama'][1]}"],
        ["Arsip prompt final", "gemini-3.5-flash-lite", "Prompt memuat aturan “Thought:” sebelum setiap alat", f"{tot['lite'][0]}/{tot['lite'][1]}"],
        ["Final", model_final[0], "Model diganti, dan argumen wajib alasan pada setiap alat", f"{tot['final'][0]}/{tot['final'][1]}"],
    ], [3.2, 3.6, 6.8, 2.4], fontsize=8.6)
    rep.p(f"Pada arsip prompt final, aturan “Thought:” tidak diikuti sama sekali: {tot['lite'][0]} dari {tot['lite'][1]} aksi bertought, lebih rendah daripada arsip prompt lama ({tot['lama'][0]} dari {tot['lama'][1]}), yang thought-nya (pada S2 dan S7) berupa satu kalimat yang ditulis model sebelum memanggil alat, sesuai aturan prompt lama yang meminta satu kalimat alasan. Pada transkrip final, seluruh {tot['final'][1]} aksi bertought dan baris terakhir tiap thought adalah satu kalimat alasan yang khas argumen {k('alasan')}. Namun {k(model_final[0])} juga mengirim ringkasan penalaran bawaan, sehingga angka {tot['final'][0]}/{tot['final'][1]} tidak memisahkan sumbangan {k('alasan')} dari thought bawaan.")
    rep.p("<b>Perbandingan ini mencampur perubahan model dan perubahan kode.</b> Versi final berbeda dari arsip prompt final pada dua hal sekaligus (model dan argumen alasan), sehingga kenaikan tidak dapat dikaitkan ke salah satunya. Kami belum menjalankan argumen alasan pada gemini-3.5-flash-lite, dan setiap skenario hanya dijalankan satu kali per versi sehingga variasi antar-eksekusi tidak terukur.")
    rep.h2("9.2 Perbedaan Perilaku flash-lite dan flash")
    for c in ("S2", "S7"):  # thought arsip prompt lama: kalimat biasa dari model, bukan ringkasan bawaan berjudul tebal
        assert all(not (x["thought"] or "").lstrip().startswith("**") for x in lama[c]["trace"] if x["action"]), c
    slot_lama = jadwal_berhasil(lama["S7"])["action_input"]["slot_per_shift"]
    slot_lite = jadwal_berhasil(lite["S7"])["action_input"]["slot_per_shift"]
    slot_fin = jadwal_berhasil(final["S7"])["action_input"]["slot_per_shift"]
    s5_lite = alat_pertama(lite["S5"], "hitung_rute")
    s5_fin = alat_pertama(final["S5"], "hitung_rute")
    def doc_terambil(tr):
        return {c["doc_id"] for s in tr["trace"] if s["action"] == "cari_dokumen" and isinstance(s["observation"], dict)
                for c in s["observation"].get("potongan", [])}
    assert "SOP-06" not in doc_terambil(lite["S1"]) and "SOP-06" in doc_terambil(final["S1"])
    assert "mendistribusikan ulang" in lite["S2"]["answer"] and "sertifikasi" not in lite["S2"]["answer"].lower()
    assert "tidak dapat memenuhi" in final["S2"]["answer"]
    rep.table("Tabel 9.2 Perbedaan perilaku pada empat skenario (arsip prompt final dengan flash-lite versus final dengan flash)", [
        ["Skenario", "flash-lite (arsip prompt final)", "flash (final)"],
        ["S1 status kuning", f"Dokumen dikutip: {', '.join(dokumen_dikutip(lite['S1']))}. SOP-06 tidak muncul pada hasil pencarian; status masa simpan hanya “belum kedaluwarsa”.", f"Dokumen dikutip: {', '.join(dokumen_dikutip(final['S1']))}. Status kuning (31–90 hari) dan sisa {sisa_hari} hari disebut."],
        ["S2 saran", f"Menyarankan “mendistribusikan ulang” operator forklift agar tiap shift terisi, padahal hanya ada satu operator.", "Menyatakan satu operator tidak dapat memenuhi 15 shift dan menyarankan menambah staf berlisensi."],
        ["S5 RO5", f"Mengirim goal {s5_lite['action_input']['goal']} sejak panggilan pertama (menormalkan sendiri); galat tidak muncul.", f"Mengirim goal {s5_fin['action_input']['goal']}, menerima {s5_fin['observation'].get('kode')}, lalu memakai saran R05."],
        ["S7 slot", f"Turun ke {slot_lite} staf per shift.", f"Turun ke {slot_fin} staf per shift, lebih dekat dengan permintaan 3 staf."],
    ], [2.6, 6.8, 6.6], fontsize=8.4)
    rep.p(f"Pada S5, perilaku {model_final[0]} lebih sesuai dengan tujuan skenario karena koreksi terjadi lewat galat dan saran alat. Pada S7, arsip prompt lama dengan flash-lite memilih {slot_lama} staf per shift, sehingga pilihan {slot_lite} staf pada arsip prompt final tidak dapat dijelaskan oleh model saja; variasi antar-eksekusi mungkin ikut berperan. Seperti pada Bagian 9.1, perbedaan di atas tidak dapat dipastikan disebabkan oleh model atau oleh perubahan prompt dan kode.")
    rep.h2("9.3 Temuan Lain pada Transkrip Final")
    rep.bullets([
        "<b>S4, tambahan di luar korpus:</b> jawaban menulis “arahkan ke pangkal api” dan “sapu dari sisi ke sisi” dengan sitasi SOP-11, sedangkan korpus hanya menulis “tarik pin, arahkan, tekan, lalu sapu”. Validasi sitasi memeriksa keberadaan sumber, bukan kesesuaian isi, sehingga tambahan semacam ini tidak tertangkap.",
        "<b>S2 dan S7, sitasi pada rekomendasi:</b> sitasi KEB-01 ditempelkan pada kalimat yang menyarankan menambah operator forklift, padahal KEB-01 tidak memuat saran itu.",
        "<b>S6, penolakan tanpa pencarian:</b> model menolak tanpa memanggil cari_dokumen, sehingga tidak ada bukti pencarian korpus di balik penolakan itu.",
        "<b>S7, “7 staf”:</b> angka 7 adalah staf tersedia pada hari Senin, bukan total staf aktif (8).",
    ])

    # ------------------------------------------------------------------ 10
    rep.h1("10. Pembaruan Repositori dan Pembagian Peran")
    rep.h2("10.1 Struktur Folder")
    rep.code("""smart-warehouse-agent/
|-- src/
|   |-- warehouse_search.py, solver.py, data_loader.py      <- M1, M2
|   |-- kb_pipeline.py, kb/                                 <- M3
|   |-- warehouse_db.py       <- M4: SQLite dari dataset JSON
|   |-- mcp_server.py         <- M4: server FastMCP (9 alat)
|   |-- kb_tool.py            <- M4: alat lokal cari_dokumen (RAG)
|   |-- llm_client.py         <- M4: klien Gemini dan FakeLLM
|   |-- agent_core.py         <- M4: loop ReAct, sitasi, transkrip
|   `-- agent_cli.py          <- M4: REPL dan penyimpan transkrip
|-- scripts/run_scenarios.py  <- M4: skenario uji S1-S7
|-- data/
|   |-- raw/                  <- dataset M2 dan corpus M3 (tidak diubah)
|   |-- processed/kb_config.json, data/vectorstore/         <- M3
|   `-- warehouse.db          <- M4: dibangun, tidak di-commit
|-- results/
|   |-- benchmark_results.json                              <- M3
|   `-- transcripts/          <- M4: S1-S7, RINGKASAN.md, dua arsip pembanding
|-- tests/test_*.py           <- M1-M4 (jumlah pada Tabel 8.1)
|-- docs/build_report_m3.py, build_report_m4.py
`-- .env.example, pyproject.toml, requirements.txt, uv.lock, README.md""")
    rep.p("Cara menjalankan, dari root repositori:")
    rep.code("""uv sync
uv run python src/warehouse_db.py
uv run python src/agent_cli.py "Berapa stok SKU-M003 dan di rak mana?"
uv run python scripts/run_scenarios.py --only S2 S7
uv run pytest tests/ -q""")
    rep.h2("10.2 Commit Utama dan Tag")
    semua_commit = git("log", "v0.3-milestone3..HEAD", "--reverse", "--format=%h|%ad|%s", "--date=short").splitlines()
    pemulihan = ("1176c24", "c76ad1f")  # commit pemulihan data yang relevan dengan keterbatasan data
    daftar = [b for b in semua_commit if "(m4)" in b or b.split("|")[0] in pemulihan]
    assert all(any(b.startswith(h) for b in daftar) for h in pemulihan), "commit pemulihan tidak ditemukan"
    rows = [["Commit", "Tanggal", "Pesan"]] + [[k(b.split("|")[0]), b.split("|")[1], escape(b.split("|", 2)[2])] for b in daftar]
    rep.p(f"Sejak tag {k('v0.3-milestone3')}, branch milestone-4 memuat {len(semua_commit)} commit. Tabel 10.1 hanya memuat {len(daftar)} commit utama; daftar lengkapnya ada di riwayat repositori ({k('git log v0.3-milestone3..HEAD')}). Dua commit pemulihan data ({k('1176c24')} dan {k('c76ad1f')}) ikut dimuat karena relevan dengan keterbatasan data: keduanya mengembalikan berkas korpus (KEB-01 sampai KEB-03), kueri benchmark, versi Python, dan berkas laporan M3 yang sempat terhapus dari repositori.", BODYL)
    rep.table(f"Tabel 10.1 Commit utama Milestone 4 ({len(daftar)} dari {len(semua_commit)} commit sejak tag v0.3-milestone3)", rows, [2.0, 2.4, 11.6], fontsize=8.0)
    tag_hash = git("rev-parse", "--short", f"{TAG}^{{commit}}")
    tag_pesan = git("tag", "-n1", TAG)
    rep.p(f"Rilis ditandai dengan tag beranotasi {k(TAG)} yang menunjuk ke commit {k(tag_hash or '(belum dibuat)')}; pesan tag: {escape(tag_pesan.replace(TAG, '', 1).strip())}. Versi paket pada {k('pyproject.toml')} adalah 0.4.0. Tautan repositori: {REPO_URL}.", BODYL)
    rep.h2("10.3 Pembagian Peran")
    rep.table("Tabel 10.2 Pembagian peran Milestone 4 (sesuai tabel Anggota Tim pada README)",
              [["Anggota", "NIM", "Peran Milestone 4"]] + [[escape(n), nim, escape(r)] for n, nim, r in peran], [4.4, 2.2, 9.4], fontsize=8.8)

    # ------------------------------------------------------------------ 11
    rep.h1("11. Keterbatasan, Rencana Lanjutan, dan Kesimpulan")
    rep.h2("11.1 Keterbatasan")
    rep.bullets([
        f"<b>Model bukan 2.5 Flash.</b> Rancangan awal memakai gemini-2.5-flash, tetapi model itu dibalas 404 untuk kunci baru, sehingga seluruh transkrip final memakai {model_final[0]} dan dua arsip pembanding memakai gemini-3.5-flash-lite. Hasil pada 2.5 Flash tidak pernah kami ukur.",
        f"<b>Kuota free tier.</b> Batas harian sekitar 20 permintaan per model membatasi jumlah skenario dan pengulangan yang dapat dijalankan; {langkah_total} putaran pada transkrip final saja sudah mendekati batas itu, dan uji awal serta pengulangan membuatnya terlampaui. Kami tidak mengulang setiap skenario untuk mengukur variasi antar-eksekusi.",
        "<b>Satu eksekusi per skenario.</b> Perilaku model tidak deterministik. Perbedaan antar versi pada Bab 9 adalah pengamatan dari satu eksekusi dan tidak diuji secara statistik, serta mencampur perubahan model dan kode.",
        "<b>Validasi sitasi memeriksa keberadaan, bukan kesesuaian isi.</b> Sitasi yang benar dapat menempel pada kalimat yang isinya tidak ada di dokumen (temuan S2, S4, dan S7).",
        "<b>Penolakan tanpa pencarian.</b> Model dapat menolak tanpa memanggil cari_dokumen (S6); penolakannya benar, tetapi tidak berdasar catatan pencarian.",
        f"<b>Solver M2.</b> {k('buat_jadwal_shift')} dapat mengembalikan WAKTU_HABIS walau jadwal sebenarnya layak (misalnya 5 hari, 2 slot, 32 jam); ini keterbatasan urutan nilai solver, bukan bukti jadwal mustahil.",
        "<b>Data.</b> Kolom biaya_rute pada orders.json tidak cocok dengan hasil UCS pada 15 dari 20 pesanan, sehingga rute selalu dihitung ulang. Meta warehouse_layout.json (5000 m², 20 rak) tidak sesuai isinya (16 rak) dan laporan M1 (3000 m²). Dataset tidak kami ubah. Heuristik Manhattan tidak admissible secara formal pada satu sisi graf, walau A* sama dengan UCS pada semua pasangan node graf ini.",
        "<b>Alat hanya membaca.</b> Alat tulis seperti catat_pengambilan ditunda, sehingga agen belum dapat mengubah data gudang.",
        "<b>Korpus dan PDF.</b> Korpus bersifat sintetis. PDF korpus di-checkout dengan akhir baris CRLF sehingga pypdf memperingatkan startxref; hasil ekstraksi dan indeks identik dengan M3.",
    ])
    rep.h2("11.2 Rencana Lanjutan")
    rep.bullets([
        "Menjalankan setiap skenario berulang kali pada beberapa model dan membandingkan hasilnya dengan metrik otomatis, termasuk argumen alasan pada flash-lite.",
        "Memeriksa dukungan isi pada sitasi, misalnya dengan pemeriksaan kutipan atau reranker, bukan hanya keberadaan sumber.",
        "Mewajibkan pencarian dokumen sebelum penolakan pengetahuan sehingga setiap penolakan memiliki catatan pencarian.",
        "Menambahkan alat tulis dengan konfirmasi pengguna, misalnya pencatatan pengambilan barang.",
        "Memakai kunci dengan kuota yang lebih besar agar skenario dapat diulang dan transkrip dapat dibandingkan secara adil.",
    ])
    rep.h2("11.3 Kesimpulan")
    lulus = (f"Seluruh {pytest_hasil['total']} pengujian otomatis lulus pada saat laporan dibuat." if pytest_hasil["gagal"] == 0
             else f"Terdapat {pytest_hasil['gagal']} pengujian yang gagal pada saat laporan dibuat; lihat Bab 8.")
    rep.p(f"Milestone 4 menghubungkan modul pencarian rute (M1), penjadwalan (M2), dan basis pengetahuan (M3) melalui agen ReAct dengan Gemini. Pada tujuh skenario dengan {model_final[0]}, semua sesi berhenti dengan jawaban akhir dan sitasi valid: S5 dan S7 memperlihatkan koreksi diri dari galat alat, S3 dan S6 menolak, serta S1 dan S2 memakai dokumen dan alat sekaligus. {lulus}")
    rep.p(f"Terhadap tiga komponen rubrik, hasilnya sebagai berikut. <b>Agen ReAct (30%):</b> loop dengan batas koreksi diri dan pengaman galat alat dijelaskan pada Bab 4 (Tabel 4.1), thought terisi pada {tot['final'][0]} dari {tot['final'][1]} aksi di transkrip final (Tabel 9.1), dan {pb.get('test_agent_core.py', 0)} pengujian pada {k('test_agent_core.py')} menguji cabang-cabang loop. <b>MCP Tool Calling (40%):</b> server menyediakan 9 alat dengan validasi argumen dan galat terstruktur (Bab 3, Tabel 3.1 dan 3.3), diuji oleh {pb.get('test_mcp_server.py', 0)} pengujian pada {k('test_mcp_server.py')} dan {pb.get('test_warehouse_db.py', 0)} pada {k('test_warehouse_db.py')}, serta dipakai pada transkrip S1, S2, S5, dan S7. <b>Grounding (30%):</b> sitasi {k('[doc_id, bab]')} divalidasi terhadap potongan yang diambil (Bab 5), sitasi valid pada S1, S2, S4, dan S7, S3 dan S6 ditolak dengan kalimat baku, dan {pb.get('test_kb_tool.py', 0)} pengujian pada {k('test_kb_tool.py')} bersama pengujian sitasi pada {k('test_agent_core.py')} menjaga perilaku itu.")
    rep.p(f"Keterbatasan utama adalah model bukan 2.5 Flash, kuota free tier yang membatasi pengulangan, satu eksekusi per skenario, dan validasi sitasi yang memeriksa keberadaan sumber tetapi belum kesesuaian isinya (temuan pada S2, S4, dan S7). Penolakan pada S6 juga tidak didukung catatan pencarian. Peningkatan thought terisi dari {tot['lite'][0]}/{tot['lite'][1]} menjadi {tot['final'][0]}/{tot['final'][1]} belum dapat dikaitkan ke model atau ke argumen alasan saja. Rincian keterbatasan dan rencana lanjutan ada pada Bagian 11.1 dan 11.2.")

    rep.story.append(CondPageBreak(7 * cm))
    rep.h1("Daftar Pustaka")
    for ref in (
        "Lewis, P., dkk. (2020). Retrieval-augmented generation for knowledge-intensive NLP tasks. <i>Advances in Neural Information Processing Systems 33</i>.",
        "Yao, S., Zhao, J., Yu, D., Du, N., Shafran, I., Narasimhan, K., &amp; Cao, Y. (2023). ReAct: Synergizing reasoning and acting in language models. <i>International Conference on Learning Representations (ICLR 2023)</i>.",
        "Model Context Protocol. (t.t.). <i>Model Context Protocol specification</i>. https://modelcontextprotocol.io/specification",
        "Google. (t.t.). <i>Gemini API: Function calling</i>. https://ai.google.dev/gemini-api/docs/function-calling",
        "FastMCP. (t.t.). <i>FastMCP documentation</i>. https://gofastmcp.com",
        "Laporan Milestone 3 kelompok 19. (2026). <i>Basis Pengetahuan Korpus dan Vector Semantic Search</i> (Grup19-Tugas03.pdf).",
    ):
        rep.p(ref, ParagraphStyle("ref", parent=BODYL, leftIndent=16, firstLineIndent=-16, fontSize=10, leading=13.5, spaceAfter=5))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "Grup19-Tugas04.pdf")
    parser.add_argument("--workdir", type=Path, default=ROOT / "docs" / "_report_build")
    parser.add_argument("--pytest-log", type=Path, default=None,
                        help="Simpan/baca keluaran `pytest -v` pada berkas ini (mempercepat pembangunan ulang).")
    args = parser.parse_args()
    args.workdir.mkdir(parents=True, exist_ok=True)
    rep = Report(args.workdir)
    build(rep, args)

    def decorate(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT, 8.5)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(2.5 * cm, 1.3 * cm, "Grup 19 – Tugas 4 (Milestone 4) – 10S3001 Kecerdasan Buatan")
        canvas.drawRightString(A4[0] - 2.5 * cm, 1.3 * cm, f"Halaman {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(str(args.output), pagesize=A4, leftMargin=2.5 * cm, rightMargin=2.5 * cm, topMargin=2.0 * cm,
                      bottomMargin=2.0 * cm, title="Grup19-Tugas04", author="Kelompok 19").build(
        rep.story, onFirstPage=decorate, onLaterPages=decorate)
    print(args.output)


if __name__ == "__main__":
    main()
