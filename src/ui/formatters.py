"""Fungsi murni pemformatan tampilan UI (tanpa ketergantungan Gradio)."""

from __future__ import annotations

import html
import json
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Set, Tuple
from zoneinfo import ZoneInfo

CITATION_RE = re.compile(r"\[([A-Za-z0-9_-]+)\s*,\s*([^\]]+)\]")
MAX_INPUT_CHARS = 2000
LABEL_RE = re.compile(r"(?<![`\w-])(SKU-[A-Z]\d{3}|ORD-\d{8}-\d{3})(?![`\w-])")
# Model kadang menulis panah dengan notasi LaTeX; chat tidak merender $...$ sehingga tampil mentah.
PANAH_LATEX = {"rightarrow": "→", "to": "→", "Rightarrow": "⇒", "leftarrow": "←"}
PANAH_LATEX_RE = re.compile(
    r"\$[ \t]*\\(rightarrow|to|Rightarrow|leftarrow)[ \t]*\$"  # diapit tanda dolar
    r"|\\(rightarrow|Rightarrow|leftarrow)(?![A-Za-z])"  # tanpa dolar; \to polos dibiarkan
)


def titik_status(tingkat: str, teks: str) -> str:
    """Lampu status berupa titik warna CSS diikuti teks (tingkat: ok, run, err)."""
    return f'<span class="swa-dot swa-dot-{tingkat}" aria-hidden="true"></span>{html.escape(teks)}'


def _label_kiriman(teks_escape: str) -> str:
    """Membungkus ID barang/pesanan pada teks biasa sebagai label bergaya kiriman."""
    return LABEL_RE.sub(r'<span class="swa-label">\1</span>', teks_escape)


def ubah_panah_latex(teks: Optional[str]) -> str:
    """Mengganti notasi panah LaTeX sederhana dengan karakter Unicode; teks lain tidak diubah."""
    return PANAH_LATEX_RE.sub(lambda m: PANAH_LATEX[m.group(1) or m.group(2)], teks or "")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def validasi_input(teks: Optional[str], maks_karakter: int = MAX_INPUT_CHARS) -> Tuple[bool, str]:
    """Memvalidasi input pengguna sebelum dikirim ke runtime agen."""
    bersih = (teks or "").strip()
    if not bersih:
        return False, "Pertanyaan tidak boleh kosong."
    if len(bersih) > maks_karakter:
        return False, f"Pertanyaan terlalu panjang (maksimal {maks_karakter} karakter)."
    return True, bersih


def konversi_sitasi(teks: str, sumber: List[Dict[str, Any]]) -> str:
    """Mengganti sitasi [doc_id, bab] dengan penanda interaktif [n] secara aman (escape HTML)."""
    if not teks:
        return ""
    teks = ubah_panah_latex(teks)
    peta: Dict[Tuple[str, str], Tuple[int, Dict[str, Any]]] = {}
    for idx, item in enumerate(sumber, start=1):
        kunci = (_norm(str(item.get("doc_id", ""))), _norm(str(item.get("bab", ""))))
        if kunci not in peta:
            nomor = int(item.get("nomor", idx))
            peta[kunci] = (nomor, item)

    bagian: List[str] = []
    pos = 0
    for match in CITATION_RE.finditer(teks):
        if match.start() > pos:
            bagian.append(_label_kiriman(html.escape(teks[pos : match.start()], quote=False)))
        doc_id, bab = match.group(1), match.group(2)
        kunci = (_norm(doc_id), _norm(bab))
        if kunci not in peta:
            bagian.append(html.escape(match.group(0), quote=False))
        else:
            nomor, item = peta[kunci]
            judul = html.escape(str(item.get("judul", doc_id)), quote=True)
            bab_esc = html.escape(str(item.get("bab", bab)), quote=True)
            bagian.append(
                f'<a href="#sumber-{nomor}" class="swa-cite" data-sumber="{nomor}" '
                f'title="{judul} — {bab_esc}">[{nomor}]</a>'
            )
        pos = match.end()
    if pos < len(teks):
        bagian.append(_label_kiriman(html.escape(teks[pos:], quote=False)))
    return "".join(bagian)


def format_jejak(
    langkah: List[Dict[str, Any]],
    status_keseluruhan: str = "pending",
    durasi_detik: Optional[float] = None,
    catatan: Optional[List[str]] = None,
) -> str:
    """Memformat daftar langkah penalaran menjadi Markdown/HTML ringkas untuk accordion."""
    if not langkah and not catatan:
        return "_Menunggu langkah penalaran…_" if status_keseluruhan == "pending" else "_Tidak ada langkah alat._"

    baris: List[str] = []
    for item in langkah:
        no = item.get("step", "?")
        status = item.get("status", "ok")
        if status == "running":
            ikon = '<span class="swa-st swa-st-run">⏳</span>'
        elif status == "error":
            ikon = '<span class="swa-st swa-st-err">✕</span>'
        else:
            ikon = '<span class="swa-st swa-st-ok">✓</span>'
        dur = item.get("durasi_ms")
        dur_str = f" ({dur:.0f} ms)" if isinstance(dur, (int, float)) else ""
        baris.append(f"**Langkah {no}** {ikon}{dur_str}")
        if item.get("thought"):
            baris.append(f"- *Alasan*: {html.escape(str(item['thought']), quote=False)}")
        if item.get("action"):
            args_str = json.dumps(item.get("action_input") or {}, ensure_ascii=False)
            baris.append(f"- *Alat*: `{item['action']}({args_str})`")
        if item.get("summary"):
            baris.append(f"- *Hasil*: {html.escape(str(item['summary']), quote=False)}")
        baris.append("")

    for teks in catatan or []:
        baris.append(f"_{html.escape(teks, quote=False)}_")
        baris.append("")

    if durasi_detik is not None and status_keseluruhan == "done":
        baris.append(f"_Total durasi: {durasi_detik:.2f} detik_")
    return "\n".join(baris).strip()


def format_kartu_sumber(
    sumber: List[Dict[str, Any]],
    dikutip_set: Optional[Set[Tuple[str, str]]] = None,
    penolakan: bool = False,
    pesan_kosong: str = "Belum ada sumber dokumen pada giliran ini.",
) -> str:
    """Merender satu kartu HTML per [n] (doc_id + bab) untuk sumber dokumen."""
    if not sumber:
        return f'<div class="swa-empty">{html.escape(pesan_kosong)}</div>'

    grup: Dict[Tuple[str, str], Dict[str, Any]] = {}
    urutan: List[Tuple[str, str]] = []
    for idx, item in enumerate(sumber, start=1):
        doc_id_raw = str(item.get("doc_id", ""))
        bab_raw = str(item.get("bab", ""))
        kunci = (_norm(doc_id_raw), _norm(bab_raw))
        if kunci not in grup:
            grup[kunci] = {
                "nomor": int(item.get("nomor", len(urutan) + 1)),
                "doc_id": doc_id_raw,
                "judul": str(item.get("judul", "")),
                "bab": bab_raw,
                "similarity": item.get("similarity"),
                "dikutip": bool(item.get("dikutip")) or (dikutip_set is not None and kunci in dikutip_set),
                "dari_sebelumnya": bool(item.get("dari_sebelumnya")),
                "teks_list": [],
            }
            urutan.append(kunci)
        else:
            sim_baru = item.get("similarity")
            sim_lama = grup[kunci]["similarity"]
            if isinstance(sim_baru, (int, float)) and (sim_lama is None or sim_baru > sim_lama):
                grup[kunci]["similarity"] = sim_baru
            if item.get("dikutip"):
                grup[kunci]["dikutip"] = True
        teks_item = str(item.get("teks", "")).strip()
        if teks_item:
            grup[kunci]["teks_list"].append(teks_item)

    ada_dikutip = any(g["dikutip"] for g in grup.values())
    catatan = ""
    if penolakan or not ada_dikutip:
        catatan = (
            '<div class="swa-sources-note">'
            "Tidak ada sumber yang dipakai. Potongan berikut ditemukan tetapi tidak relevan."
            "</div>"
        )

    kartu: List[str] = [catatan] if catatan else []
    for kunci in urutan:
        g = grup[kunci]
        nomor = g["nomor"]
        doc_id = html.escape(g["doc_id"])
        judul = html.escape(g["judul"])
        bab = html.escape(g["bab"])
        sim = g["similarity"]
        pct = max(0, min(100, int(round((sim or 0.0) * 100))))
        sim_label = f"{sim:.3f}" if isinstance(sim, (int, float)) else "-"
        lencana_cls = "swa-badge-cited" if g["dikutip"] else "swa-badge-fetched"
        lencana_txt = "dikutip" if g["dikutip"] else "diambil"
        prev_badge = '<span class="swa-badge swa-badge-fetched">dari pertanyaan sebelumnya</span>' if g.get("dari_sebelumnya") else ""
        k_pot = len(g["teks_list"])
        teks_html = "".join(f"<p>{html.escape(t)}</p>" for t in g["teks_list"])

        kartu.append(
            f'<div id="sumber-{nomor}" class="swa-source-card">'
            f'  <div class="swa-source-head">'
            f'    <span class="swa-source-num">[{nomor}]</span>'
            f'    <span class="swa-source-id">{doc_id}</span>'
            f'    {prev_badge}'
            f'    <span class="swa-badge {lencana_cls}">{lencana_txt}</span>'
            f'  </div>'
            f'  <div class="swa-source-title">{judul}</div>'
            f'  <div class="swa-source-bab">{bab}</div>'
            f'  <div class="swa-sim-row">'
            f'    <div class="swa-sim-bar"><div class="swa-sim-fill" style="width:{pct}%"></div></div>'
            f'    <span class="swa-sim-val">{sim_label}</span>'
            f'  </div>'
            f'  <details class="swa-source-details">'
            f'    <summary>Lihat potongan teks ({k_pot})</summary>'
            f'    {teks_html}'
            f'  </details>'
            f'</div>'
        )
    return "\n".join(kartu)


NAMA_BULAN = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
ZONA_TAMPIL = "Asia/Jakarta"
SINGKATAN_ZONA = {7: "WIB", 8: "WITA", 9: "WIT"}


def label_mode(mode: str, model: str) -> str:
    """Teks mode tanpa pengulangan: "demo (FakeLLM)" atau "gemini (gemini-3.5-flash)"."""
    mode, model = str(mode or "-"), str(model or "-")
    if model == "-" or model.lower() == mode.lower():
        return mode
    if model.lower().startswith(mode.lower() + " "):  # model sudah diawali nama mode: "demo (FakeLLM)"
        return model
    return f"{mode} ({model})"


def format_waktu(iso: Any) -> str:
    """Waktu ISO menjadi "18 Des 2026, 14.20 WIB". Nilai yang bukan ISO ditampilkan apa adanya.

    Memakai zona Asia/Jakarta; bila data zona tidak tersedia, memakai waktu lokal komputer.
    """
    if not iso:
        return "-"
    try:
        waktu = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return str(iso)
    if waktu.tzinfo is None:
        return str(iso)
    try:
        lokal = waktu.astimezone(ZoneInfo(ZONA_TAMPIL))
    except Exception:  # pragma: no branch - tzdata tidak terpasang
        lokal = waktu.astimezone()
    selisih = int(lokal.utcoffset().total_seconds() // 60)
    jam, menit = divmod(abs(selisih), 60)
    zona = SINGKATAN_ZONA.get(selisih / 60) or f"UTC{'-' if selisih < 0 else '+'}{jam:02d}.{menit:02d}"
    return f"{lokal.day} {NAMA_BULAN[lokal.month - 1]} {lokal.year}, {lokal:%H.%M} {zona}"


def _ms_bulat(nilai: Any) -> str:
    """Durasi milidetik sebagai bilangan bulat (0,5 dibulatkan ke atas); "-" bila belum ada."""
    if isinstance(nilai, (int, float)):
        return str(int(nilai + 0.5))
    return "-" if nilai is None else html.escape(str(nilai))


def format_status_sistem(status: Dict[str, Any]) -> str:
    """Merender panel status sistem (MCP, KB, LLM, dan tabel statistik alat)."""
    mcp = status.get("mcp", {})
    kb = status.get("kb", {})
    llm = status.get("llm", {})
    alat = status.get("alat", {})

    mcp_status = mcp.get("status")
    mcp_ok = (mcp_status == "connected") or bool(mcp.get("tersambung", False))
    if mcp_ok:
        mcp_lamp = titik_status("ok", "Tersambung")
    elif mcp_status in ("connecting", "reconnecting"):
        mcp_lamp = titik_status("run", "Menyambung…")
    else:
        mcp_lamp = titik_status("err", "Terputus")
    mcp_count = mcp["count"] if "count" in mcp else mcp.get("jumlah_alat", 0)

    kb_status = kb.get("status")
    kb_ok = (kb_status == "siap") or bool(kb.get("siap", False))
    if kb_ok:
        kb_lamp = titik_status("ok", "Siap")
    elif kb_status == "error":
        kb_lamp = titik_status("err", "Galat")
    else:
        kb_lamp = titik_status("run", "Belum siap")
    kb_dok = kb.get("jumlah_dokumen") if kb.get("jumlah_dokumen") is not None else kb.get("dokumen", 0)
    kb_chunk = kb.get("jumlah_chunk") if kb.get("jumlah_chunk") is not None else kb.get("chunk", 0)
    kb_model = kb.get("model_embedding") or kb.get("model") or "-"

    kunci_ada = "Ya" if llm.get("kunci_tersedia") else "Tidak"

    cadangan_teks = ""
    if "cadangan" in llm:
        cadangan_teks = (f'<br>Streaming: {html.escape(str(llm.get("stream", "auto")))}, '
                         f'jalur cadangan dipakai {int(llm.get("cadangan") or 0)} kali')

    rows = ""
    for nama, stat in sorted(alat.items()):
        terakhir = stat.get("durasi_terakhir_ms") if "durasi_terakhir_ms" in stat else stat.get("terakhir_ms", "-")
        rata = stat.get("rata2_ms") if "rata2_ms" in stat else stat.get("rata_ms", "-")
        rows += (
            f"<tr><td><code>{html.escape(nama)}</code></td>"
            f"<td>{stat.get('dipanggil', 0)}</td>"
            f"<td>{stat.get('gagal', 0)}</td>"
            f"<td>{_ms_bulat(terakhir)}</td>"
            f"<td>{_ms_bulat(rata)}</td></tr>"
        )
    if not rows:
        rows = '<tr><td colspan="5"><em>Belum ada alat dipanggil</em></td></tr>'

    return (
        '<div class="swa-status-panel">'
        f'  <div class="swa-status-block"><strong>MCP</strong>: {mcp_lamp} '
        f'({mcp_count} alat, sejak {html.escape(format_waktu(mcp.get("sejak")))})</div>'
        f'  <div class="swa-status-block"><strong>Basis Pengetahuan</strong>: {kb_lamp} '
        f'({kb_dok if kb_dok is not None else "-"} dok / {kb_chunk if kb_chunk is not None else "-"} chunk, '
        f'model: <code>{html.escape(str(kb_model))}</code>)</div>'
        f'  <div class="swa-status-block"><strong>LLM</strong>: '
        f'{html.escape(label_mode(llm.get("mode", "-"), llm.get("model", "-")))}, '
        f'kunci tersedia: {kunci_ada}{cadangan_teks}</div>'
        '  <div class="swa-table-wrap">'
        '  <table class="swa-tool-table">'
        '    <thead><tr><th>Alat</th><th>Dipanggil</th><th>Gagal</th><th>Terakhir</th><th>Rata-rata</th></tr></thead>'
        f'    <tbody>{rows}</tbody>'
        '  </table>'
        '  </div>'
        '  <div class="swa-table-note">Satuan waktu dalam milidetik (ms).</div>'
        '</div>'
    )


JUDUL_GALAT_AWAM = {
    "PENOLAKAN": "Informasi tidak tersedia",
    "DIBATALKAN": "Proses dihentikan",
    "KUOTA_HABIS": "Kuota model habis",
    "KONEKSI_BERMASALAH": "Koneksi bermasalah",
    "TIMEOUT": "Layanan terlalu lama merespons",
    "KUNCI_API_TIDAK_VALID": "Kunci API tidak valid",
    "LAYANAN_SIBUK": "Layanan sedang sibuk",
    "MODEL_TIDAK_TERSEDIA": "Model tidak tersedia",
    "GALAT_LAIN": "Layanan model bermasalah",
    "GALAT_LLM": "Layanan model bermasalah",
    "MAX_STEPS": "Batas langkah penalaran tercapai",
    "RESPONS_KOSONG": "Model tidak memberi jawaban",
    "GALAT_MCP": "Alat gudang tidak terhubung",
    "GALAT_RUNTIME": "Sistem belum siap",
}


def format_pesan_galat(kode_detail: str, pesan: str = "", saran: str = "") -> str:
    """Merender pesan galat atau penolakan dengan bahasa awam dan saran."""
    kode = (kode_detail or "GALAT").strip()
    is_refusal = kode in {"PENOLAKAN", "DIBATALKAN"}
    ikon = "i" if is_refusal else "!"
    cls = "swa-msg-refusal" if is_refusal else "swa-msg-error"
    # Waktu habis dikirim sebagai "KONEKSI_BERMASALAH (TIMEOUT)": judulnya mengikuti penyebab, bukan kode.
    kunci_judul = "TIMEOUT" if kode.endswith("(TIMEOUT)") else kode
    judul = html.escape(JUDUL_GALAT_AWAM.get(kunci_judul, "Terjadi kendala"))
    kode_esc = html.escape(kode, quote=True)
    pesan_esc = html.escape(pesan or "Terjadi kendala saat memproses permintaan.")
    saran_html = f'<div class="swa-msg-saran"><strong>Saran:</strong> {html.escape(saran)}</div>' if saran else ""
    return (
        f'<div class="swa-alert {cls}" data-kode="{kode_esc}">'
        f'  <div class="swa-alert-title"><span class="swa-alert-badge">{ikon}</span>{judul}</div>'
        f'  <div class="swa-alert-body">{pesan_esc}</div>'
        f'  {saran_html}'
        f'  <div class="swa-alert-kode">Kode: {kode_esc}</div>'
        f'</div>'
    )
