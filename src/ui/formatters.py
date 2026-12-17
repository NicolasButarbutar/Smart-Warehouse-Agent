"""Fungsi murni pemformatan tampilan UI (tanpa ketergantungan Gradio)."""

from __future__ import annotations

import html
import json
import re
from typing import Any, Dict, List, Optional, Set, Tuple

CITATION_RE = re.compile(r"\[([A-Za-z0-9_-]+)\s*,\s*([^\]]+)\]")
MAX_INPUT_CHARS = 2000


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
    """Mengganti sitasi [doc_id, bab] dengan penanda interaktif [n]."""
    if not teks:
        return ""
    peta: Dict[Tuple[str, str], Tuple[int, Dict[str, Any]]] = {}
    for idx, item in enumerate(sumber, start=1):
        kunci = (_norm(str(item.get("doc_id", ""))), _norm(str(item.get("bab", ""))))
        if kunci not in peta:
            nomor = int(item.get("nomor", idx))
            peta[kunci] = (nomor, item)

    def _ganti(match: re.Match[str]) -> str:
        doc_id, bab = match.group(1), match.group(2)
        kunci = (_norm(doc_id), _norm(bab))
        if kunci not in peta:
            return match.group(0)
        nomor, item = peta[kunci]
        judul = html.escape(str(item.get("judul", doc_id)), quote=True)
        bab_esc = html.escape(str(item.get("bab", bab)), quote=True)
        return (
            f'<a href="#sumber-{nomor}" class="swa-cite" data-sumber="{nomor}" '
            f'title="{judul} — {bab_esc}">[{nomor}]</a>'
        )

    return CITATION_RE.sub(_ganti, teks)


def format_jejak(
    langkah: List[Dict[str, Any]],
    status_keseluruhan: str = "pending",
    durasi_detik: Optional[float] = None,
) -> str:
    """Memformat daftar langkah penalaran menjadi Markdown/HTML ringkas untuk accordion."""
    if not langkah:
        return "_Menunggu langkah penalaran…_" if status_keseluruhan == "pending" else "_Tidak ada langkah alat._"

    baris: List[str] = []
    for item in langkah:
        no = item.get("step", "?")
        status = item.get("status", "ok")
        ikon = "⏳" if status == "running" else ("❌" if status == "error" else "✅")
        dur = item.get("durasi_ms")
        dur_str = f" ({dur:.0f} ms)" if isinstance(dur, (int, float)) else ""
        baris.append(f"**Langkah {no}** {ikon}{dur_str}")
        if item.get("thought"):
            baris.append(f"- *Alasan*: {item['thought']}")
        if item.get("action"):
            args_str = json.dumps(item.get("action_input") or {}, ensure_ascii=False)
            baris.append(f"- *Alat*: `{item['action']}({args_str})`")
        if item.get("summary"):
            baris.append(f"- *Hasil*: {item['summary']}")
        baris.append("")

    if durasi_detik is not None and status_keseluruhan == "done":
        baris.append(f"_Total durasi: {durasi_detik:.2f} detik_")
    return "\n".join(baris).strip()


def format_kartu_sumber(
    sumber: List[Dict[str, Any]],
    dikutip_set: Optional[Set[Tuple[str, str]]] = None,
) -> str:
    """Merender kartu HTML untuk daftar sumber dokumen giliran terakhir."""
    if not sumber:
        return '<div class="swa-empty">Belum ada sumber dokumen pada giliran ini.</div>'

    kartu: List[str] = []
    for idx, item in enumerate(sumber, start=1):
        nomor = int(item.get("nomor", idx))
        doc_id = html.escape(str(item.get("doc_id", "")))
        judul = html.escape(str(item.get("judul", "")))
        bab = html.escape(str(item.get("bab", "")))
        teks = html.escape(str(item.get("teks", "")))
        sim = item.get("similarity")
        pct = max(0, min(100, int(round((sim or 0.0) * 100))))
        sim_label = f"{sim:.3f}" if isinstance(sim, (int, float)) else "-"

        kunci = (_norm(str(item.get("doc_id", ""))), _norm(str(item.get("bab", ""))))
        dikutip = bool(item.get("dikutip")) or (dikutip_set is not None and kunci in dikutip_set)
        lencana_cls = "swa-badge-cited" if dikutip else "swa-badge-fetched"
        lencana_txt = "dikutip" if dikutip else "diambil"

        kartu.append(
            f'<div id="sumber-{nomor}" class="swa-source-card">'
            f'  <div class="swa-source-head">'
            f'    <span class="swa-source-num">[{nomor}]</span>'
            f'    <span class="swa-source-id">{doc_id}</span>'
            f'    <span class="swa-badge {lencana_cls}">{lencana_txt}</span>'
            f'  </div>'
            f'  <div class="swa-source-title">{judul}</div>'
            f'  <div class="swa-source-bab">{bab}</div>'
            f'  <div class="swa-sim-row">'
            f'    <div class="swa-sim-bar"><div class="swa-sim-fill" style="width:{pct}%"></div></div>'
            f'    <span class="swa-sim-val">{sim_label}</span>'
            f'  </div>'
            f'  <details class="swa-source-details">'
            f'    <summary>Lihat potongan teks</summary>'
            f'    <p>{teks}</p>'
            f'  </details>'
            f'</div>'
        )
    return "\n".join(kartu)


def format_status_sistem(status: Dict[str, Any]) -> str:
    """Merender panel status sistem (MCP, KB, LLM, dan tabel statistik alat)."""
    mcp = status.get("mcp", {})
    kb = status.get("kb", {})
    llm = status.get("llm", {})
    alat = status.get("alat", {})

    mcp_ok = mcp.get("tersambung", False)
    mcp_lamp = "🟢 Tersambung" if mcp_ok else "🔴 Terputus"
    kb_ok = kb.get("siap", False)
    kb_lamp = "🟢 Siap" if kb_ok else "🟡 Belum siap"
    kunci_ada = "Ya" if llm.get("kunci_tersedia") else "Tidak"

    rows = ""
    for nama, stat in sorted(alat.items()):
        rows += (
            f"<tr><td><code>{html.escape(nama)}</code></td>"
            f"<td>{stat.get('dipanggil', 0)}</td>"
            f"<td>{stat.get('gagal', 0)}</td>"
            f"<td>{stat.get('terakhir_ms', '-')}</td>"
            f"<td>{stat.get('rata_ms', '-')}</td></tr>"
        )
    if not rows:
        rows = '<tr><td colspan="5"><em>Belum ada alat dipanggil</em></td></tr>'

    return (
        '<div class="swa-status-panel">'
        f'  <div class="swa-status-block"><strong>MCP</strong>: {mcp_lamp} '
        f'({mcp.get("jumlah_alat", 0)} alat, sejak {html.escape(str(mcp.get("sejak", "-")))})</div>'
        f'  <div class="swa-status-block"><strong>Basis Pengetahuan</strong>: {kb_lamp} '
        f'({kb.get("dokumen", 0)} dok / {kb.get("chunk", 0)} chunk, model: <code>{html.escape(str(kb.get("model", "-")))}</code>)</div>'
        f'  <div class="swa-status-block"><strong>LLM</strong>: {html.escape(str(llm.get("mode", "-")))} '
        f'(<code>{html.escape(str(llm.get("model", "-")))}</code>, kunci tersedia: {kunci_ada})</div>'
        '  <table class="swa-tool-table">'
        '    <thead><tr><th>Alat</th><th>Dipanggil</th><th>Gagal</th><th>Terakhir (ms)</th><th>Rata-rata (ms)</th></tr></thead>'
        f'    <tbody>{rows}</tbody>'
        '  </table>'
        '</div>'
    )


def format_pesan_galat(kode_detail: str, pesan: str = "", saran: str = "") -> str:
    """Merender pesan galat atau penolakan dengan ikon dan saran."""
    is_refusal = kode_detail in {"PENOLAKAN", "DIBATALKAN"}
    ikon = "ℹ️" if is_refusal else "⚠️"
    cls = "swa-msg-refusal" if is_refusal else "swa-msg-error"
    judul = html.escape(kode_detail or "GALAT")
    pesan_esc = html.escape(pesan or "Terjadi kendala saat memproses permintaan.")
    saran_html = f'<div class="swa-msg-saran"><strong>Saran:</strong> {html.escape(saran)}</div>' if saran else ""
    return (
        f'<div class="swa-alert {cls}">'
        f'  <div class="swa-alert-title">{ikon} {judul}</div>'
        f'  <div class="swa-alert-body">{pesan_esc}</div>'
        f'  {saran_html}'
        f'</div>'
    )
