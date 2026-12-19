"""Membangun laporan Grup19-Tugas05.pdf (Milestone 5) dari kode, pengujian, dan riwayat repositori.

    uv run --extra report python docs/build_report_m5.py

Dibaca saat pembangunan: konstanta pada src/, palet tema, daftar alat server MCP, keluaran `pytest`,
`git log`, dan tabel peran pada README.md. Angka pengukuran latensi dan hasil uji browser dicatat
manual di bagian atas berkas ini (LATENSI dan UJI_BROWSER). Gambar dibaca dari docs/img/m5/; gambar
yang belum ada diganti kotak kosong bernomor. Tautan video demo bawaan ada di VIDEO_DEMO_URL; ENV bernama sama menimpanya.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import subprocess
import sys
import tempfile
import textwrap
from collections import Counter
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (CondPageBreak, Image, KeepTogether, PageBreak, Paragraph, Preformatted,
                                SimpleDocTemplate, Spacer, Table, TableStyle)

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import agent_core  # noqa: E402
import agent_runtime  # noqa: E402
import llm_client  # noqa: E402
import mcp_server  # noqa: E402
from ui import formatters, tema  # noqa: E402
from ui.app_builder import CONTOH_PERTANYAAN  # noqa: E402

REPO_URL = "https://github.com/NicolasButarbutar/Smart-Warehouse-Agent"
VIDEO_DEMO_URL = "https://youtu.be/3vQ41E_QIZA"
DIR_GAMBAR = ROOT / "docs" / "img" / "m5"
MUTED = "#52514e"
HEADER = colors.HexColor("#1f3a5f")
GARIS = colors.HexColor("#b9b8b2")

GAMBAR = [  # (nama berkas, keterangan); nomor gambar mengikuti urutan ini
    ("tampilan-awal", "Dashboard dalam keadaan Siap, Mode: gemini (gemini-3.5-flash-lite)"),
    ("startup", "Terminal saat app.py dijalankan"),
    ("g1-jejak", "G1: stok SKU-M003 dengan Jejak Berpikir terbuka (gemini-3.5-flash, tema gelap; "
                 "total 275 detik sebelum beralih ke flash-lite)"),
    ("status-sistem", "Panel Status Sistem setelah cek_stok dipanggil (tema gelap); versi sebelum perbaikan "
                      "tampilan waktu lokal dan format ms"),
    ("g2-tooltip", "G2: tooltip pada sitasi [1]"),
    ("g2-sumber", "G2: panel Sumber Dokumen setelah sitasi [1] diklik"),
    ("g3-multiturn", "G3: pertanyaan lanjutan; agen merumuskan ulang kueri cari_dokumen lalu menolak karena "
                     "prosedur stok habis tidak ada di korpus (gemini-3.5-flash-lite)"),
    ("g4-stop-ulangi", "G4: rute DOCK_IN ke R15 lewat hitung_rute setelah dikirim ulang (tanda panah LaTeX belum "
                       "dirender; diperbaiki setelah tangkapan layar ini)"),
    ("galat-timeout", "Kartu galat saat model melewati batas waktu (judul sebelum diperbarui menjadi "
                      "\"Layanan terlalu lama merespons\")"),
    ("pytest", "Hasil seluruh pengujian pytest (494 tes, diambil sebelum tes perbaikan panah LaTeX ditambahkan)"),
]

# Pengukuran latensi (detik), satu sampel per sel, dari keluaran scripts/cek_latensi.py.
LATENSI = [
    # (skenario, pengukuran 1: 18 Des, pengukuran 2: 18 Des 15.11 WIB)
    ("gemini-3.5-flash, non-stream", "5,2", "58,8"),
    ("gemini-3.5-flash, stream", "123", "27,5"),
    ("gemini-3.5-flash-lite, non-stream", "2,7", "1,0"),
    ("gemini-3.5-flash-lite, stream", "tidak diukur", "1,2"),
]

# Uji browser manual (17-18 Desember, sebagian dengan mode demo): (kode, skenario, hasil yang diharapkan, status).
STATUS_KHUSUS = {"B13": "Lulus pada uji otomatis; di browser baru terlihat judul versi lama (Gambar 9)"}
UJI_BROWSER = [(kode, skenario, harapan, STATUS_KHUSUS.get(kode, "Lulus")) for kode, skenario, harapan in (
    ("B1", "Membuka dashboard saat pemuatan", "Lencana Memuat… lalu Siap; masukan terkunci sampai siap"),
    ("B2", "Bertanya stok SKU-M003", "Alat cek_stok dipanggil; jawaban dan Jejak Berpikir tampil"),
    ("B3", "Mengarahkan kursor ke sitasi [n]", "Tooltip judul — bab tampil"),
    ("B4", "Mengeklik sitasi [n]", "Tab Sumber Dokumen terbuka; kartu disorot"),
    ("B5", "Kartu sumber", "Satu kartu per dokumen dan bab, tanpa duplikat"),
    ("B6", "Penomoran sumber", "Dimulai dari [1] pada tiap giliran"),
    ("B7", "Panel sumber lintas giliran",
     "Hanya sumber giliran ini; kutipan lama diberi lencana \"dari pertanyaan sebelumnya\""),
    ("B8", "Jawaban stok tanpa dokumen",
     "Tidak ada catatan sitasi keliru; panel menampilkan \"Giliran ini tidak memakai dokumen.\""),
    ("B9", "Mengirim masukan kosong", "Peringatan berjudul \"Peringatan\"; chat dan panel tidak berubah"),
    ("B10", "Pertanyaan lanjutan \"barang itu\"", "Dirujuk ke SKU-M003"),
    ("B11", "Pertanyaan di luar domain (THR)", "Kalimat penolakan baku"),
    ("B12", "Tabel Status Sistem", "Nama alat tidak terpotong; satuan ms"),
    ("B13", "Kartu galat saat model terlalu lama",
     "Judul awam \"Layanan terlalu lama merespons\", tanpa exception"),
    ("B14", "Percakapan baru", "Chat, sumber, dan riwayat kosong"),
    ("B15", "Mode Sesi Gemini/Demo", "Mode dapat dipilih per sesi"),
    ("B16", "Tema ?__theme=light atau dark", "Warna terbaca pada kedua mode"),
)] + [
    ("G1", "Menanyakan stok SKU-M003 dan membuka Jejak Berpikir",
     "Alat cek_stok dipanggil, jawaban memuat stok, jejak menampilkan alasan, alat, dan durasi",
     "Lulus (4,8 detik dengan flash-lite)"),
    ("G2", "Mengarahkan kursor lalu mengeklik sitasi [1]",
     "Tooltip judul dan bab tampil; klik membuka panel Sumber Dokumen dan menyorot kartu",
     "Lulus (direkam pada video demo)"),
    ("G3", "Pertanyaan lanjutan yang menyebut \"barang itu\"",
     "Rujukan dipahami sebagai SKU-M003 dari giliran sebelumnya",
     "Lulus sebagian: penolakan aman dan koreksi kueri terlihat; rujukan SKU-M003 tidak tampak pada kueri, "
     "pemakaian riwayat dibuktikan uji otomatis dan B10"),
    ("G4", "Menekan Stop saat jawaban berjalan, lalu Ulangi",
     "Pertanyaan yang sama dikirim ulang dan giliran lama diganti, tidak ganda",
     "Lulus: pengiriman ulang dan hitung_rute terlihat; perilaku Stop di tengah jawaban dibuktikan uji otomatis "
     "(tests/test_app.py, tests/test_stream_cadangan.py)"),
]


# ---------------------------------------------------------------------------
# Font dan gaya (sama dengan laporan M3 dan M4)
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
BODYL = ParagraphStyle("bodyl", parent=BODY, alignment=TA_LEFT)
BULLET = ParagraphStyle("bullet", parent=BODY, leftIndent=16, bulletIndent=5, spaceAfter=4, bulletFontName=FONT)
BULLETL = ParagraphStyle("bulletl", parent=BULLET, alignment=TA_LEFT)
H1 = ParagraphStyle("h1", fontName=BOLD, fontSize=14, leading=18, spaceBefore=12, spaceAfter=7, textColor=HEADER)
H2 = ParagraphStyle("h2", fontName=BOLD, fontSize=11.5, leading=15, spaceBefore=8, spaceAfter=4, textColor=HEADER)
CAP = ParagraphStyle("cap", fontName=FONT, fontSize=9.5, leading=12, alignment=TA_CENTER,
                     textColor=colors.HexColor(MUTED), spaceBefore=3, spaceAfter=9)
TCAP = ParagraphStyle("tcap", parent=CAP, spaceBefore=6, spaceAfter=3)
CELL = ParagraphStyle("cell", fontName=FONT, fontSize=9.2, leading=11.5)
CELLH = ParagraphStyle("cellh", parent=CELL, fontName=BOLD, textColor=colors.white)
CODE = ParagraphStyle("code", fontName=MONO, fontSize=8.2, leading=10.4, backColor=colors.HexColor("#f3f3f1"),
                      borderPadding=6, spaceBefore=5, spaceAfter=10, leftIndent=6)
CENTER = ParagraphStyle("center", fontName=FONT, fontSize=11.5, leading=16, alignment=TA_CENTER)


def k(teks: object) -> str:
    """Penanda kode (nama berkas, alat, parameter) di dalam paragraf."""
    return f'<font name="{MONO}" size="9.6">{escape(str(teks))}</font>'


def mono_panjang(teks: str) -> int:
    potongan = re.findall(r'<font name="' + re.escape(MONO) + r'"[^>]*>(.*?)</font>', teks)
    return sum(len(re.sub(r"<[^>]+>", "", x)) for x in potongan)


def detik(x: float) -> str:
    return f"{x:g}".replace(".", ",")


class Report:
    def __init__(self) -> None:
        self.story: list = []

    def p(self, text: str, style=BODY) -> None:
        if style is BODY and mono_panjang(text) >= 18:
            style = BODYL
        self.story.append(Paragraph(text, style))

    def bullets(self, items) -> None:
        for item in items:
            self.story.append(Paragraph(item, BULLETL if mono_panjang(item) >= 18 else BULLET, bulletText="•"))

    def h1(self, text: str) -> None:
        self.story.append(CondPageBreak(5.5 * cm))
        self.p(text, H1)

    def h2(self, text: str) -> None:
        self.story.append(CondPageBreak(5.5 * cm))  # cukup untuk judul beserta awal tabelnya
        self.p(text, H2)

    def table(self, caption: str, rows: list, widths: list, fontsize: float | None = None) -> None:
        cell = CELL if fontsize is None else ParagraphStyle("c2", parent=CELL, fontSize=fontsize, leading=fontsize + 2.2)
        head = CELLH if fontsize is None else ParagraphStyle("h2c", parent=CELLH, fontSize=fontsize, leading=fontsize + 2.2)
        kecil = f'size="{(fontsize or 9.2) - 0.9:.1f}"'
        data = [[Paragraph(str(v).replace('size="9.6"', kecil), head if i == 0 else cell) for v in row]
                for i, row in enumerate(rows)]
        table = Table(data, colWidths=[w * cm for w in widths], repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), HEADER),
            ("GRID", (0, 0), (-1, -1), 0.4, GARIS),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f6f6f4")]),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        self.story.append(CondPageBreak(4.2 * cm))
        self.story.append(Paragraph(caption, TCAP))
        self.story.append(table)
        self.story.append(Spacer(1, 9))

    def code(self, text: str, lebar: int = 88) -> None:
        baris = []
        for b in text.splitlines():
            baris.extend(textwrap.wrap(b, lebar, subsequent_indent="    ", break_long_words=True,
                                       drop_whitespace=False, replace_whitespace=False) or [""])
        self.story.append(Preformatted("\n".join(baris), CODE))

    def gambar(self, nomor: int) -> None:
        """Gambar bernomor dari docs/img/m5/; bila berkasnya belum ada, kotak kosong berbingkai."""
        nama, keterangan = GAMBAR[nomor - 1]
        berkas = DIR_GAMBAR / f"{nama}.png"
        if berkas.is_file():
            from PIL import Image as PILImage

            w, h = PILImage.open(berkas).size
            lebar = 16 * cm
            tinggi = lebar * h / w
            if tinggi > 11 * cm:
                lebar, tinggi = 11 * cm * w / h, 11 * cm
            isi = Image(str(berkas), width=lebar, height=tinggi)
        else:
            teks = f"[Tempat Gambar {nomor}: {escape(keterangan)}]<br/>– docs/img/m5/{nama}.png"
            isi = Table([[Paragraph(teks, ParagraphStyle("tg", parent=CENTER, fontSize=10, leading=14,
                                                         textColor=colors.HexColor(MUTED)))]],
                        colWidths=[16 * cm], rowHeights=[6 * cm])
            isi.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1, GARIS), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
        self.story.append(KeepTogether([isi, Paragraph(f"Gambar {nomor}. {escape(keterangan)}", CAP)]))


# ---------------------------------------------------------------------------
# Data dari repositori
# ---------------------------------------------------------------------------

def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.strip()


def commit_milestone_5() -> list:
    """[(hash, tanggal, pesan)] sejak cabang milestone-4, urut lama ke baru."""
    for dasar in ("milestone-4", "origin/milestone-4", "v0.4-milestone4"):
        if git("rev-parse", "--verify", "--quiet", dasar):
            keluaran = git("log", f"{dasar}..HEAD", "--reverse", "--format=%h|%ad|%s", "--date=short")
            return [tuple(b.split("|", 2)) for b in keluaran.splitlines()]
    raise SystemExit("Cabang atau tag Milestone 4 tidak ditemukan.")


def peran_dari_readme() -> list:
    """Tabel Anggota Tim pada README.md: (nama, NIM, kolom "Peran M5"), urut NIM."""
    teks = (ROOT / "README.md").read_text(encoding="utf-8")
    baris = [[c.strip() for c in b.strip().strip("|").split("|")]
             for b in teks.splitlines() if b.startswith("|")]
    judul = next(b for b in baris if "NIM" in b and "Peran M5" in b)
    nama, nim, kolom = (judul.index(j) for j in ("Nama", "NIM", "Peran M5"))
    peran = [(b[nama], b[nim], b[kolom]) for b in baris
             if len(b) == len(judul) and re.fullmatch(r"\d{2}S\d{5}", b[nim])]
    return sorted(peran, key=lambda p: p[1])


def alat_mcp() -> list:
    from fastmcp import Client

    async def daftar(sementara):
        async with Client(mcp_server.buat_server(Path(sementara) / "laporan.db")) as klien:
            return [t.name for t in await klien.list_tools()]

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as sementara:
        return asyncio.run(daftar(sementara))


def jalankan_pytest(log: Path | None) -> dict:
    """Menjalankan (atau membaca log) `pytest -v`; jumlah per berkas dan ringkasannya."""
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


# ---------------------------------------------------------------------------
# Isi laporan
# ---------------------------------------------------------------------------

def sampul(rep: Report, peran: list) -> None:
    rep.story.append(Spacer(1, 0.6 * cm))
    rep.p("<b>Purwarupa Antarmuka Web Interaktif Berbasis Gradio &amp; Integrasi Sistem</b>",
          ParagraphStyle("t", parent=CENTER, fontSize=17, leading=23, textColor=HEADER, spaceAfter=10))
    rep.p("<b>Tugas 05 / Milestone 5 – Smart Warehouse Management Agent</b>",
          ParagraphStyle("t2", parent=CENTER, fontSize=13, leading=18, spaceAfter=16))
    video = escape(os.getenv("VIDEO_DEMO_URL", "").strip() or VIDEO_DEMO_URL)
    meta = [["Mata Kuliah", "10S3001 – Kecerdasan Buatan"], ["Kelompok", "19"],
            ["Institusi", "Institut Teknologi Del, 2026"],
            ["Repositori GitHub", f"{REPO_URL} (branch milestone-5)"],
            ["Video demo", f'<link href="{video}" color="blue">{video}</link>']]
    t = Table([[Paragraph(f"<b>{a}</b>", CELL), Paragraph(b, CELL)] for a, b in meta], colWidths=[3.8 * cm, 11.7 * cm])
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, GARIS), ("TOPPADDING", (0, 0), (-1, -1), 5),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                           ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#eef3f9"))]))
    rep.story.append(t)
    rep.story.append(Spacer(1, 18))
    rep.p("Disusun oleh:", CENTER)
    rep.story.append(Spacer(1, 5))
    nim = {nim_: nama for nama, nim_, _ in peran}
    urut = ["12S24038", "12S24052", "12S24030"]
    rows = [["Nama", "NIM"]] + [[escape(nim[n]), n] for n in urut]
    data = [[Paragraph(v, CELLH if i == 0 else CELL) for v in row] for i, row in enumerate(rows)]
    tim = Table(data, colWidths=[7.5 * cm, 3.0 * cm])
    tim.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), HEADER), ("GRID", (0, 0), (-1, -1), 0.4, GARIS),
                             ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    rep.story.append(tim)
    rep.story.append(Spacer(1, 2.2 * cm))
    for line in ("PROGRAM STUDI SARJANA SISTEM INFORMASI", "FAKULTAS INFORMATIKA DAN TEKNIK ELEKTRO",
                 "INSTITUT TEKNOLOGI DEL", "2026"):
        rep.p(f"<b>{line}</b>", CENTER)
    rep.story.append(PageBreak())


def bab_pendahuluan(rep: Report) -> None:
    rep.h1("1. Pendahuluan")
    rep.h2("1.1 Tujuan Milestone 5")
    rep.p("Milestone 5 membungkus agen gudang yang dibangun pada milestone sebelumnya ke dalam dashboard web berbasis Gradio, lalu memastikan seluruh rangkaiannya berjalan utuh dari peramban sampai alat gudang. Tujuannya:")
    rep.bullets([
        "Menyediakan antarmuka chat multi-giliran yang dapat dikendalikan pengguna: mengirim, menghentikan, mengulang, dan memulai percakapan baru.",
        "Membuat kerja agen dapat diperiksa: jejak berpikir, sitasi yang dapat diklik, panel sumber dokumen, dan status alat.",
        "Menjaga sistem tetap stabil ketika model lambat, kuota habis, koneksi putus, atau masukan tidak wajar.",
    ])
    rep.h2("1.2 Posisi terhadap Milestone 1 sampai 4")
    rep.table("Tabel 1.1 Hasil tiap milestone dan pemakaiannya pada Milestone 5", [
        ["Milestone", "Hasil", "Dipakai di Milestone 5 sebagai"],
        ["M1", "Pencarian rute gudang dengan UCS dan A*", "Alat " + k("hitung_rute") + " dan " + k("usulkan_rak")],
        ["M2", "Penjadwalan shift staf dengan CSP", "Alat " + k("buat_jadwal_shift") + " dan " + k("periksa_aturan_forklift")],
        ["M3", "Basis pengetahuan 18 dokumen (245 vektor) di ChromaDB", "Alat lokal " + k("cari_dokumen") + " beserta sitasi"],
        ["M4", "Agen ReAct dengan Gemini, RAG, dan MCP", "Inti agen yang ditambah event, riwayat, dan pembatalan"],
        ["M5", "Dashboard web dan integrasi ujung ke ujung", "Laporan ini"],
    ], [2.0, 6.4, 7.6], fontsize=8.8)
    rep.table("Tabel 1.2 Pemetaan rubrik ke bagian laporan", [
        ["Komponen rubrik", "Bobot", "Bagian"],
        ["Desain interaksi manusia-AI dan UX", "30%", "Bab 3"],
        ["Fitur cerdas dan transparansi", "40%", "Bab 4"],
        ["Stabilitas integrasi ujung ke ujung", "30%", "Bab 5 dan Bab 6"],
    ], [9.0, 2.0, 5.0], fontsize=8.8)
    rep.h2("1.3 Cara Menjalankan Singkat")
    rep.p("Diperlukan Python 3.12 dan uv. Perintah berikut dijalankan dari clone baru:")
    rep.code(f"""git clone {REPO_URL}.git
cd Smart-Warehouse-Agent
git checkout milestone-5
uv sync
cp .env.example .env                      # isi GEMINI_API_KEY (opsional)
uv run python src/kb_pipeline.py ingest   # wajib, sekali saja
uv run python app.py                      # buka http://127.0.0.1:7860""")
    rep.p(f"Opsi {k('--demo')} memaksa mode demo tanpa memanggil Gemini dan {k('--port')} mengganti port. Tanpa {k('GEMINI_API_KEY')} aplikasi otomatis berjalan dalam mode demo. Pemuatan pertama dapat memakan waktu 1 sampai 3 menit sampai lencana status berubah menjadi <b>Siap</b>.")


def bab_arsitektur(rep: Report, alat: list) -> None:
    rep.h1("2. Arsitektur Sistem")
    rep.h2("2.1 Alur Komponen")
    rep.code("""Peramban  http://127.0.0.1:7860
   |  teks dan klik                         ^  tampilan bertahap
   v                                        |
UI Gradio          app.py, src/ui/ (app_builder, formatters, tema)
   |  ask(pertanyaan, riwayat, on_event, cancel_event)
   v
AgentRuntime       src/agent_runtime.py  (satu thread dan event loop persisten)
   |
   v
agent_core         src/agent_core.py     (loop ReAct, sitasi, transkrip)
   |-- MCP stdio --> src/mcp_server.py : 9 alat --> SQLite, UCS/A*, CSP
   |-- lokal ------> cari_dokumen (src/kb_tool.py) : ChromaDB + BM25
   `-- model ------> src/llm_client.py --> Gemini API
                                           (FakeLLM pada mode demo)""", lebar=92)
    rep.p(f"Sembilan alat server MCP yang terbaca dari kode saat laporan dibangun: {', '.join(k(a) for a in alat)}. Pencarian dokumen {k('cari_dokumen')} adalah alat lokal agen, bukan alat MCP.")
    rep.table("Tabel 2.1 Modul utama Milestone 5", [
        ["Berkas", "Tanggung jawab"],
        [k("app.py"), "Titik masuk: membuat runtime, memulai pemuatan tanpa menahan antarmuka, dan meluncurkan Gradio di 127.0.0.1."],
        [k("src/ui/app_builder.py"), "Tata letak, penanganan tombol, penerjemahan event agen menjadi tampilan, dan JavaScript sitasi."],
        [k("src/ui/formatters.py"), "Fungsi murni: validasi masukan, sitasi, jejak berpikir, kartu sumber, panel status, dan kartu galat."],
        [k("src/ui/tema.py"), "Token warna, tema Gradio, dan CSS."],
        [k("src/agent_runtime.py"), "Runtime persisten: koneksi MCP, pemuatan basis pengetahuan, antrean, status, transkrip, dan mode demo."],
        [k("src/agent_core.py"), "Ditambah riwayat percakapan, potongan lintas giliran, event, pembatalan, dan pesan galat awam."],
        [k("src/llm_client.py"), "Ditambah streaming, coba ulang, batas waktu, jalur cadangan, dan log durasi."],
        [k("scripts/cek_latensi.py"), "Mengukur latensi dasar model tanpa alat dan tanpa prompt agen."],
    ], [4.6, 11.4], fontsize=8.6)
    rep.h2("2.2 Aliran Event")
    rep.p(f"Antarmuka tidak menunggu jawaban selesai. Agen mengirim event melalui fungsi {k('on_event')}, dan tampilan diperbarui setiap kali event yang relevan tiba.")
    rep.table("Tabel 2.2 Event dari awal sampai akhir satu pertanyaan", [
        ["Event", "Arti", "Tanggapan antarmuka"],
        [k("run_start"), "Pertanyaan mulai diproses", "Tidak ditampilkan tersendiri"],
        [k("mcp_status"), "Perubahan koneksi server alat", "Status dibaca lewat panel Status Sistem"],
        [k("step_start"), "Satu putaran loop dimulai", "Tidak ditampilkan tersendiri"],
        [k("thought"), "Ringkasan penalaran model", "Disimpan sebagai alasan langkah"],
        [k("tool_start"), "Alat mulai dijalankan, beserta alasan dan argumen", "Langkah baru pada Jejak Berpikir"],
        [k("tool_end"), "Alat selesai: berhasil atau gagal, durasi, observasi", "Hasil dan durasi pada langkah itu"],
        [k("llm_cadangan"), "Jawaban diambil lewat jalur cadangan", "Catatan kecil pada Jejak Berpikir"],
        [k("answer_delta"), "Potongan teks jawaban", "Draf bertambah di chat"],
        [k("answer_reset"), "Draf dibuang (alat, revisi, coba ulang, batal, galat)", "Draf dikosongkan"],
        [k("answer_checking"), "Sitasi sedang diperiksa", "Label \"memeriksa sitasi\""],
        [k("answer_final"), "Jawaban akhir", "Draf diganti jawaban akhir"],
        [k("run_end"), "Pertanyaan selesai", "Tidak ditampilkan tersendiri"],
    ], [3.2, 6.8, 6.0], fontsize=8.6)


def bab_ux(rep: Report) -> None:
    t, g = tema.PALET_TERANG, tema.PALET_GELAP
    rep.h1("3. Desain Interaksi Human-AI dan UX")
    rep.h2("3.1 Tata Letak")
    rep.p("Halaman terdiri atas pita judul, lalu dua kolom. Kolom kiri yang lebih lebar memuat chat, kotak masukan, tombol kendali, pilihan mode, dan tombol contoh. Kolom kanan memuat dua panel yang dipilih dengan tombol <b>Sumber Dokumen</b> dan <b>Status Sistem</b>. Pita judul menampilkan mode dan model yang dipakai serta lampu status. Pada layar lebih sempit dari 900 piksel, kedua kolom menumpuk.")
    rep.gambar(1)
    rep.h2("3.2 Tema Warna")
    rep.p("Tema memakai gagasan kardus dan label pengiriman: datar, hangat, dan rapi seperti alat kerja gudang. Seluruh warna didefinisikan sekali pada " + k("src/ui/tema.py") + " dan dipakai oleh tema Gradio serta CSS. ID barang, nama alat, dan doc_id ditampilkan dengan huruf monospace berbingkai putus-putus seperti label.")
    rep.table("Tabel 3.1 Token warna utama", [
        ["Token", "Terang", "Gelap", "Pemakaian"],
        ["cocoa", t["cocoa"], g["cocoa"], "Pita judul, tombol utama"],
        ["sand", t["sand"], g["sand"], "Chip sitasi, lencana mode, sorotan"],
        ["taupe", t["taupe"], g["taupe"], "Garis dan bar similarity"],
        ["cream (latar)", t["cream"], g["cream"], "Latar halaman"],
        ["paper", t["paper"], g["paper"], "Kartu, pesan, kotak chat, masukan"],
        ["ink", t["ink"], g["ink"], "Teks utama"],
        ["ok", t["ok"], g["ok"], "Berhasil, sumber dikutip"],
        ["err", t["err"], g["err"], "Galat, tombol Stop"],
    ], [3.0, 2.4, 2.4, 8.2], fontsize=8.6)
    rep.p("Pengujian " + k("tests/test_tema.py") + " menjaga agar pasangan warna teks dan latar berkontras sekurang-kurangnya 4,5:1 pada kedua mode. Satu pengecualian adalah tulisan \"Kelompok 19\" berwarna sand di atas pita cocoa, yang dibuat besar dan tebal dengan ambang 3:1.")
    rep.h2("3.3 Kendali Pengguna")
    contoh = "; ".join(label for label, _ in CONTOH_PERTANYAAN)
    rep.table("Tabel 3.2 Kendali pada dashboard", [
        ["Kendali", "Perilaku"],
        ["<b>Kirim</b> (atau tombol Enter)", "Mengirim pertanyaan. Terkunci sampai sistem siap dan selama agen bekerja."],
        ["<b>Stop</b>", "Membatalkan jawaban yang sedang disusun. Hanya aktif selama agen bekerja."],
        ["<b>Ulangi</b>", "Mengirim ulang pertanyaan terakhir yang diajukan, baik yang berhasil, gagal, maupun dihentikan. Giliran itu diganti, bukan ditambah, dan riwayat model tetap hanya berisi giliran yang berhasil."],
        ["<b>Percakapan baru</b>", "Mengosongkan chat, sumber, riwayat, dan memulai sesi baru."],
        ["<b>Mode Sesi</b>", "Gemini atau Demo. Tanpa kunci API hanya Demo yang tersedia."],
        ["<b>Tombol contoh</b>", f"{escape(contoh)}. Hanya mengisi kotak masukan; pengguna tetap menekan Kirim."],
    ], [4.0, 12.0], fontsize=8.6)
    rep.h2("3.4 Umpan Balik Status")
    rep.bullets([
        "Saat pemuatan, spanduk \"Menyambungkan alat / Memuat basis pengetahuan\" menampilkan jumlah detik yang sudah berlalu, lampu status bertuliskan <b>Memuat</b>, dan masukan terkunci. Status diperbarui setiap 2 detik sampai menjadi <b>Siap</b>.",
        "Selama menjawab, draf diberi label \"draf, sedang ditulis\", lalu \"memeriksa sitasi\" sebelum jawaban akhir tampil. Pertanyaan yang menunggu giliran diberi keterangan menunggu antrean.",
        "Terminal mencatat satu baris untuk setiap permintaan model beserta durasinya.",
    ])
    rep.gambar(2)
    rep.h2("3.5 Pesan Galat Awam")
    rep.p("Galat tidak ditampilkan sebagai jejak teknis. Setiap galat menjadi kartu berjudul bahasa sehari-hari, penjelasan singkat, saran, dan kode untuk penelusuran. Penolakan karena tidak ada dasar di dokumen dibedakan warnanya dari galat.")
    judul = formatters.JUDUL_GALAT_AWAM
    rows = [["Kode", "Judul kartu", "Saran kepada pengguna"]]
    for kode in ("KUOTA_HABIS", "KUNCI_API_TIDAK_VALID", "MODEL_TIDAK_TERSEDIA", "LAYANAN_SIBUK", "KONEKSI_BERMASALAH"):
        rows.append([k(kode), judul[kode], escape(agent_core.PESAN_LLM[kode][1])])
    rows.append([k("TIMEOUT"), judul["TIMEOUT"], escape(agent_core.PESAN_LLM_TIMEOUT[1])])
    rep.table("Tabel 3.3 Judul dan saran kartu galat model bahasa", rows, [4.6, 4.0, 7.4], fontsize=8.0)
    rep.h2("3.6 Validasi Masukan")
    rep.p(f"Pertanyaan kosong atau lebih panjang dari {formatters.MAX_INPUT_CHARS} karakter ditolak dengan peringatan tanpa memanggil model. Teks dari model di-escape sebelum ditampilkan dan chat memakai sanitasi HTML, sehingga tag skrip atau gambar yang muncul pada teks tidak dijalankan.")


def bab_fitur(rep: Report) -> None:
    rep.h1("4. Fitur Cerdas dan Transparansi")
    rep.h2("4.1 Chat Streaming")
    rep.p(f"Jawaban diminta lewat {k('generate_content_stream')} dan teksnya ditampilkan bertahap sebagai draf. Draf dibuang bila model ternyata memanggil alat, bila jawaban direvisi, atau bila permintaan diulang, sehingga teks setengah jadi tidak tertinggal. Jejak berpikir dan sitasi tidak dicampurkan ke teks jawaban.")
    rep.h2("4.2 Jejak Berpikir")
    rep.p("Di atas setiap jawaban ada bagian lipat <b>Jejak Berpikir</b>. Tiap langkah memuat alasan, alat beserta argumennya, ringkasan hasil, status (berjalan, berhasil, atau gagal), dan durasi dalam milidetik, lalu ditutup total durasi giliran.")
    rep.gambar(3)
    rep.h2("4.3 Sitasi dan Grounding Interaktif")
    rep.p(f"Sitasi berformat {k('[doc_id, bab]')} dari model divalidasi terhadap potongan dokumen yang benar-benar diambil. Sitasi yang tidak sah diminta diperbaiki satu kali; bila tetap tidak sah, jawaban diganti kalimat penolakan atau diberi peringatan. Pada tampilan, sitasi yang sah berubah menjadi penanda {k('[n]')}:")
    rep.bullets([
        "Mengarahkan kursor atau memberi fokus menampilkan tooltip berisi judul dokumen dan bab.",
        "Mengeklik penanda membuka panel <b>Sumber Dokumen</b>, menggulir ke kartu terkait, dan menyorotnya.",
        "Panel memuat satu kartu per pasangan dokumen dan bab: nomor, doc_id, judul, bab, bar similarity, potongan teks, dan lencana <b>dikutip</b> atau <b>diambil</b>. Kutipan dari giliran sebelumnya diberi lencana tersendiri.",
    ])
    rep.gambar(5)
    rep.gambar(6)
    rep.h2("4.4 Status Alat MCP Secara Langsung")
    rep.p("Panel <b>Status Sistem</b> diperbarui setiap 2 detik. Isinya status koneksi server alat beserta waktu tersambung dalam waktu lokal, jumlah dokumen dan potongan pada basis pengetahuan, mode dan model, jumlah pemakaian jalur cadangan, serta tabel setiap alat: berapa kali dipanggil, berapa kali gagal, durasi terakhir, dan rata-rata durasi.")
    rep.gambar(4)
    rep.h2("4.5 Percakapan Multi-giliran")
    rep.p(f"Agen menerima paling banyak {agent_core.MAX_HISTORY_MESSAGES} pesan percakapan terakhir dan {agent_core.MAX_PRIOR_CHUNKS} potongan dokumen dari giliran sebelumnya, sehingga rujukan seperti \"barang itu\" dapat dipahami dan kutipan lama tetap dapat divalidasi.")
    rep.gambar(7)
    rep.gambar(8)
    rep.h2("4.6 Penolakan di Luar Domain")
    rep.p("Pertanyaan yang tidak didukung dokumen atau di luar domain gudang dijawab dengan kalimat baku berikut dan ditampilkan sebagai kartu informasi, bukan galat:")
    rep.p(f"<i>\"{escape(agent_core.REFUSAL_SENTENCE)}\"</i>",
          ParagraphStyle("kutip", parent=BODY, leftIndent=24, rightIndent=24))


def bab_stabilitas(rep: Report) -> None:
    rep.h1("5. Stabilitas Integrasi Ujung ke Ujung")
    rep.h2("5.1 Runtime Persisten")
    rep.p(f"{k('AgentRuntime')} berjalan pada thread tersendiri dengan satu event loop. Koneksi MCP dibuka sekali dan dipakai ulang, sedangkan ChromaDB dan model embedding dimuat sekali di latar, sehingga halaman sudah dapat dibuka selagi pemuatan berlangsung. Pertanyaan diproses bergiliran. Sebelum menjawab, koneksi alat diperiksa; bila mati, runtime menyambungkannya kembali satu kali.")
    rep.h2("5.2 Coba Ulang dan Batas Waktu")
    rep.table("Tabel 5.1 Batas dan kebijakan kegagalan (dibaca dari konstanta pada kode)", [
        ["Kejadian", "Perlakuan"],
        ["Galat jaringan atau layanan 503/504", f"Diulang paling banyak {llm_client.BATAS_ULANG_JARINGAN} kali dengan jeda {detik(llm_client.JEDA_ULANG_JARINGAN[0])} dan {detik(llm_client.JEDA_ULANG_JARINGAN[1])} detik."],
        ["Waktu permintaan habis", f"Batas {detik(llm_client.BATAS_WAKTU_PERMINTAAN_DETIK)} detik per permintaan; diulang paling banyak {llm_client.BATAS_ULANG_TIMEOUT} kali."],
        ["Kuota habis (429), kunci tidak valid", "Tidak diulang; langsung menjadi kartu galat."],
        ["Stream lambat", f"Bila potongan pertama belum datang dalam {detik(llm_client.BATAS_CHUNK_PERTAMA_DETIK)} detik, permintaan yang sama diulang tanpa stream dan teksnya dialirkan per kata."],
        ["Satu pertanyaan terlalu lama", f"Dihentikan setelah {detik(agent_runtime.BATAS_GILIRAN_DETIK)} detik."],
        ["Menyambungkan server alat", f"Dibatasi {detik(agent_runtime.BATAS_SAMBUNG_DETIK)} detik."],
        ["Loop agen", f"Paling banyak {agent_core.MAX_STEPS} putaran."],
    ], [5.0, 11.0], fontsize=8.6)
    rep.p(f"Jalur cadangan diatur dengan {k('GEMINI_STREAM')} ({k('auto')}, {k('on')}, atau {k('off')}) dan memakai satu permintaan kuota tambahan setiap kali aktif.")
    rep.h2("5.3 Penanganan Galat")
    rep.p("Kegagalan model, server alat, dan runtime diubah menjadi hasil terstruktur dengan alasan berhenti (misalnya " + ", ".join(k(x) for x in ("GALAT_LLM", "GALAT_MCP", "GALAT_RUNTIME", "DIBATALKAN")) + "), lalu ditampilkan sebagai kartu pesan. Alat MCP sendiri mengembalikan " + k("{ok, kode, pesan, saran}") + ", bukan exception mentah. Setiap giliran disimpan sebagai transkrip di " + k("results/transcripts/dashboard/") + " yang tidak ikut di-commit.")
    rep.gambar(9)
    rep.h2("5.4 Mode Demo")
    rep.p(f"Mode demo mengganti model dengan {k('FakeLLM')} berskrip, sedangkan alat MCP dan ChromaDB tetap asli. Mode ini memungkinkan demonstrasi tanpa kuota dan tanpa koneksi ke Gemini. Sitasinya selalu berasal dari potongan yang benar-benar diambil.")
    rep.h2("5.5 Diagnosis Latensi")
    rep.p(f"Pada uji antarmuka dengan {k('gemini-3.5-flash')}, satu pertanyaan stok memerlukan 166 sampai 275 detik walaupun alatnya selesai dalam 0,2 detik. Untuk memisahkan penyebabnya, {k('scripts/cek_latensi.py')} mengirim permintaan satu kata tanpa alat dan tanpa prompt agen.")
    rep.table("Tabel 5.2 Hasil pengukuran latensi dalam detik (satu sampel per sel)", [
        ["Skenario", "Pengukuran 1 (18 Des)", "Pengukuran 2 (18 Des, 15.11 WIB)"],
        *[[k(s.split(",")[0]) + "," + s.split(",")[1], a, b] for s, a, b in LATENSI],
    ], [7.4, 3.8, 4.8], fontsize=8.6)
    rep.p("Pada Pengukuran 1, header " + k("Server-Timing") + " dari Google mencatat sekitar 123 detik dari total permintaan stream, sehingga waktu itu dihabiskan di server, bukan di laptop. Pada Pengukuran 2 jaringan normal (TCP 94 ms, TLS 488 ms, tanpa proxy), tetapi Flash tanpa stream justru lebih lambat (58,8 detik) daripada Flash dengan stream (27,5 detik).")
    rep.p("Dengan demikian latensi Flash sangat berubah-ubah pada kedua jalur dan tidak dapat dikaitkan pada stream saja, sedangkan Flash-lite tetap di bawah 3 detik pada semua sampel. Jalur cadangan dibuat berdasarkan Pengukuran 1; jalur itu tidak membantu ketika permintaan tanpa stream juga lambat.")
    rep.p(f"<b>Keputusan:</b> kelompok memakai {k('gemini-3.5-flash-lite')} dengan streaming asli tetap dipakai, diatur lewat {k('GEMINI_MODEL')} pada {k('.env')}. Model bawaan di kode tetap {k(llm_client.DEFAULT_MODEL)}. Skenario G1 selesai dalam 4,8 detik, dibanding 166 sampai 275 detik dengan Flash. Ketepatan pemanggilan alat oleh Flash-lite belum diuji secara sistematis.")


def bab_pengujian(rep: Report, hasil: dict) -> None:
    rep.h1("6. Pengujian")
    rep.h2("6.1 Pengujian Otomatis")
    rep.p(f"Pada saat laporan dibuat terdapat {hasil['total']} pengujian dengan {hasil['gagal']} kegagalan. Ringkasan pytest: <b>{escape(hasil['ringkasan'])}</b>. Pengujian tidak memanggil Gemini asli dan tidak mengunduh model: perilaku model ditiru dengan {k('FakeLLM')} atau klien tiruan, embedding dengan {k('HashingEmbedder')}, dan {k('tests/conftest.py')} mengisolasi pengujian dari berkas {k('.env')} serta variabel lingkungan mesin.")
    ket = {
        "test_warehouse_search.py": ("M1", "UCS dan A*."),
        "test_solver.py": ("M2", "CSP: AC-3, backtracking, dan batasan."),
        "test_kb_preprocess_chunking.py": ("M3", "Prapemrosesan dan chunking."),
        "test_kb_retrieval.py": ("M3", "Metrik, BM25, hybrid, filter, dan ambang."),
        "test_kb_chromadb.py": ("M3", "ChromaDB persisten."),
        "test_warehouse_db.py": ("M4", "Basis data SQLite hanya-baca dan constraint."),
        "test_mcp_server.py": ("M4", "Sembilan alat, validasi, galat terstruktur, dan stdio."),
        "test_kb_tool.py": ("M4", "Adaptor RAG."),
        "test_run_scenarios.py": ("M4", "Skrip skenario dan coba ulang batas laju."),
        "test_agent_core.py": ("M4", "Loop ReAct, sitasi, penolakan, dan pengaman galat."),
        "test_llm_client.py": ("M4, M5", "Klien Gemini: streaming, coba ulang, batas waktu, tingkat berpikir, dan log."),
        "test_agent_dashboard.py": ("M5", "Riwayat, potongan lintas giliran, event, pembatalan, dan sumber."),
        "test_agent_runtime.py": ("M5", "Runtime persisten, sambung ulang, mode demo, status, dan transkrip."),
        "test_app.py": ("M5", "Handler dashboard, tombol, antrean, sanitasi, dan Ulangi."),
        "test_ui_format.py": ("M5", "Sitasi, jejak, kartu sumber, status, dan kartu galat."),
        "test_tema.py": ("M5", "Palet, kontras, variabel tema, dan kelas yang dipakai JavaScript."),
        "test_stream_cadangan.py": ("M5", "Jalur cadangan, mode stream, dan Stop saat menunggu."),
        "test_isolasi_lingkungan.py": ("M5", "Pengujian tidak terpengaruh pengaturan mesin."),
    }
    pb = hasil["per_berkas"]
    urut = list(ket) + sorted(set(pb) - set(ket))
    rows = [["Berkas", "Milestone", "Jumlah", "Yang diuji"]]
    rows += [[k(b), ket.get(b, ("-", "-"))[0], pb.get(b, 0), ket.get(b, ("-", "-"))[1]] for b in urut]
    rows.append(["<b>Total</b>", "", f"<b>{hasil['total']}</b>", ""])
    rep.table("Tabel 6.1 Jumlah pengujian per berkas (dihitung dari keluaran pytest)", rows, [5.4, 1.8, 1.4, 7.4], fontsize=8.2)
    rep.gambar(10)
    rep.h2("6.2 Uji Browser Manual")
    rep.p("Perilaku yang bergantung pada peramban, seperti klik sitasi, tooltip, dan tata letak, diuji secara manual pada 17 dan 18 Desember, sebagian dengan mode demo.")
    rows = [["No.", "Skenario", "Hasil yang diharapkan", "Status"]]
    rows += [[kode, escape(s), escape(h), escape(st)] for kode, s, h, st in UJI_BROWSER]
    rep.table("Tabel 6.2 Uji browser manual (skenario B1 sampai B16 dan G1 sampai G4)", rows, [1.1, 4.8, 6.6, 3.5], fontsize=8.0)


def bab_kendala(rep: Report) -> None:
    rep.h1("7. Kendala dan Solusi")
    rep.table("Tabel 7.1 Kendala selama Milestone 5 dan penyelesaiannya", [
        ["Kendala", "Penyelesaian atau status"],
        ["Basis pengetahuan belum di-ingest di laptop lain, sehingga status menampilkan galat dengan 0 dokumen.", "Jalankan " + k("uv run python src/kb_pipeline.py ingest") + " sekali; langkah ini ditulis sebagai wajib di README."],
        [k("uv") + " gagal membuat hardlink pada folder OneDrive (os error 396).", k('link-mode = "copy"') + " ditambahkan pada " + k("pyproject.toml") + "."],
        ["Laptop dengan RAM kecil membutuhkan 1 sampai 3 menit untuk siap.", "Pemuatan berjalan di latar dengan keterangan detik; masukan dikunci sampai Siap."],
        ["Gemini Flash sangat lambat, sampai ratusan detik untuk satu pertanyaan.", "Batas waktu dinaikkan, jalur cadangan ditambahkan, durasi dicatat, lalu dipakai Flash-lite (Bagian 5.5)."],
        ["Setelah galat atau Stop, tombol Ulangi mengirim pertanyaan berhasil sebelumnya, bukan pertanyaan yang gagal.", "Diperbaiki: pertanyaan terakhir dicatat sejak awal giliran, dan giliran yang diulang menggantikan tampilan lama."],
        ["Mode demo bukan model bahasa.", "Alat dipilih dari kata kunci dan jawaban disusun dari hasil alat serta paling banyak dua kalimat potongan dokumen. Rujukan lanjutan hanya dikenali untuk frasa seperti \"itu\", \"tersebut\", atau \"barang ini\". Dipakai untuk demonstrasi alur, bukan menilai mutu jawaban."],
        ["Kuota Gemini habis saat uji ulang.", "Ditangani kartu galat \"Kuota model habis\" tanpa crash."],
    ], [7.0, 9.0], fontsize=8.6)
    rep.p("Keterbatasan yang masih ada: validasi sitasi memeriksa keberadaan sumber, belum kesesuaian isi kalimat dengan sumbernya; jalur cadangan memakai kuota tambahan; dan kuota gratis Gemini membatasi jumlah pengulangan uji (pada Milestone 4 teramati sekitar 20 permintaan per hari per model).")


def bab_penutup(rep: Report, peran: list, hasil: dict) -> None:
    rep.h1("8. Pembagian Peran Milestone 5")
    rep.table("Tabel 8.1 Pembagian peran (sesuai README)",
              [["Nama", "NIM", "Kontribusi"]] + [[escape(n), nim, escape(r)] for n, nim, r in peran],
              [4.0, 2.2, 9.8], fontsize=8.8)
    rep.h1("9. Kesimpulan dan Rencana Menuju UAS")
    rep.p(f"Milestone 5 menyatukan pencarian rute, penjadwalan, basis pengetahuan, dan agen ReAct dalam satu dashboard web. Pengguna dapat mengendalikan percakapan, memeriksa jejak berpikir dan sumber kutipan, serta melihat status alat. Kegagalan model dan alat ditampilkan sebagai pesan yang dapat dipahami. Seluruh {hasil['total']} pengujian otomatis " + ("lulus" if not hasil["gagal"] else f"dijalankan dengan {hasil['gagal']} kegagalan") + " pada saat laporan dibuat.")
    rep.p("Rencana menuju UAS (Showcase Live Demo dan Portfolio):")
    rep.bullets([
        "Menyiapkan alur demo langsung berisi skenario G1 sampai G4, dengan mode demo sebagai cadangan bila layanan model bermasalah.",
        "Menguji ketepatan pemanggilan alat Flash-lite pada seluruh skenario dan mengulang pengukuran latensi pada waktu yang berbeda.",
        "Melengkapi portofolio: README, tangkapan layar, video demo, dan laporan.",
        "Menambah pemeriksaan kesesuaian isi pada sitasi.",
    ])


def lampiran(rep: Report, commit: list) -> None:
    rep.h1("Lampiran. Daftar Commit Milestone 5")
    rep.p(f"Keluaran {k('git log milestone-4..HEAD')} pada saat laporan dibuat ({len(commit)} commit, urut dari yang terlama).")
    rep.table("Tabel L.1 Commit pada branch milestone-5",
              [["Commit", "Tanggal", "Pesan"]] + [[k(h), tgl, escape(pesan)] for h, tgl, pesan in commit],
              [1.9, 2.0, 12.1], fontsize=7.6)


def build(rep: Report, args) -> None:
    hasil = jalankan_pytest(args.pytest_log)
    peran = peran_dari_readme()
    sampul(rep, peran)
    bab_pendahuluan(rep)
    bab_arsitektur(rep, alat_mcp())
    bab_ux(rep)
    bab_fitur(rep)
    bab_stabilitas(rep)
    bab_pengujian(rep, hasil)
    bab_kendala(rep)
    bab_penutup(rep, peran, hasil)
    lampiran(rep, commit_milestone_5())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "Grup19-Tugas05.pdf")
    parser.add_argument("--pytest-log", type=Path, default=None,
                        help="Simpan/baca keluaran `pytest -v` pada berkas ini (mempercepat pembangunan ulang).")
    args = parser.parse_args()
    rep = Report()
    build(rep, args)

    def decorate(canvas, doc):
        canvas.saveState()
        canvas.setFont(FONT, 8.5)
        canvas.setFillColor(colors.HexColor(MUTED))
        canvas.drawString(2.5 * cm, 1.3 * cm, "Grup 19 – Tugas 5 (Milestone 5) – 10S3001 Kecerdasan Buatan")
        canvas.drawRightString(A4[0] - 2.5 * cm, 1.3 * cm, f"Halaman {doc.page}")
        canvas.restoreState()

    SimpleDocTemplate(str(args.output), pagesize=A4, leftMargin=2.5 * cm, rightMargin=2.5 * cm, topMargin=2.0 * cm,
                      bottomMargin=2.0 * cm, title="Grup19-Tugas05", author="Kelompok 19", creator="Kelompok 19",
                      subject="Tugas 05 / Milestone 5 – 10S3001 Kecerdasan Buatan").build(
        rep.story, onFirstPage=decorate, onLaterPages=decorate)
    print(args.output)


if __name__ == "__main__":
    main()
