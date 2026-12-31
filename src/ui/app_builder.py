"""Pembangun antarmuka Gradio 6.33.1 dan handler streaming untuk Smart Warehouse Agent."""

from __future__ import annotations

import html
import inspect
import queue
import threading
import time
import uuid
from typing import Any, Dict, Generator, List, Optional, Tuple

import gradio as gr

import agent_core
from agent_runtime import buat_llm_demo
from ui.formatters import (
    format_jejak,
    format_kartu_sumber,
    format_pesan_galat,
    format_status_sistem,
    konversi_sitasi,
    label_mode,
    titik_status,
    ubah_panah_latex,
    validasi_input,
)
from ui.tema import APP_CSS  # noqa: F401  (diekspor untuk app.py)

APP_JS = """
document.addEventListener('click', function(e) {
  const link = e.target.closest('a.swa-cite');
  if (!link) return;
  e.preventDefault();
  const href = link.getAttribute('href') || '';
  const match = href.match(/^#sumber-(\\d+)$/);
  const num = link.getAttribute('data-sumber') || (match ? match[1] : null);
  if (!num) return;

  const tabBtn =
    document.querySelector('#swa-btn-tab-sumber button, button#swa-btn-tab-sumber') ||
    document.getElementById('swa-btn-tab-sumber') ||
    document.querySelector('[data-tab-id="tab-sumber"]') ||
    document.getElementById('swa-tab-sumber-button') ||
    Array.from(document.querySelectorAll('button[role="tab"]')).find(
      (b) => (b.textContent || '').trim() === 'Sumber Dokumen'
    );
  if (tabBtn) {
    console.debug('swa: pindah tab');
    tabBtn.click();
    if (tabBtn.getAttribute('aria-selected') === 'false') {
      tabBtn.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
    }
  }

  // Isi tab yang tidak aktif baru dipasang Gradio setelah tab dipilih, jadi kartu dicari berulang.
  let percobaan = 0;
  const cari = () => {
    const target = document.getElementById('sumber-' + num);
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'center' });
      target.classList.add('swa-highlight');
      setTimeout(() => target.classList.remove('swa-highlight'), 1800);
    } else if (percobaan++ < 30) {
      setTimeout(cari, 100);
    }
  };
  setTimeout(cari, 60);
});

(function() {
  let tip = null;
  function getTip() {
    if (!tip) {
      tip = document.createElement('div');
      tip.id = 'swa-tooltip';
      tip.className = 'swa-tooltip';
      tip.style.display = 'none';
      document.body.appendChild(tip);
    }
    return tip;
  }
  function showTip(link) {
    const num = link.getAttribute('data-sumber') || ((link.getAttribute('href') || '').match(/^#sumber-(\\d+)$/) || [])[1];
    let text = '';
    if (num) {
      const card = document.getElementById('sumber-' + num);
      if (card) {
        const j = card.querySelector('.swa-source-title');
        const b = card.querySelector('.swa-source-bab');
        if (j || b) text = [j ? j.textContent.trim() : '', b ? b.textContent.trim() : ''].filter(Boolean).join(' — ');
      }
    }
    if (!text) text = link.getAttribute('title') || ('Sumber ' + (num || ''));
    const el = getTip();
    el.textContent = text;
    const r = link.getBoundingClientRect();
    el.style.left = Math.min(window.innerWidth - 330, Math.max(8, r.left)) + 'px';
    el.style.top = Math.max(8, r.top - 38) + 'px';
    el.style.display = 'block';
  }
  function hideTip() {
    if (tip) tip.style.display = 'none';
  }
  document.addEventListener('mouseover', (e) => { const l = e.target.closest('a.swa-cite'); if (l) showTip(l); });
  document.addEventListener('focusin', (e) => { const l = e.target.closest('a.swa-cite'); if (l) showTip(l); });
  document.addEventListener('mouseout', (e) => { if (e.target.closest('a.swa-cite')) hideTip(); });
  document.addEventListener('focusout', (e) => { if (e.target.closest('a.swa-cite')) hideTip(); });

  const toastMap = { Warning: 'Peringatan', Error: 'Galat', Info: 'Info' };
  const obs = new MutationObserver(() => {
    document.querySelectorAll('.toast-title, [class*="toast"] [class*="title"]').forEach((el) => {
      const t = (el.textContent || '').trim();
      if (toastMap[t]) el.textContent = toastMap[t];
    });
  });
  if (document.body) obs.observe(document.body, { childList: true, subtree: true });
})();
"""

CONTOH_PERTANYAAN = [
    ("Cek stok SKU-M003", "Berapa stok SKU-M003 saat ini di gudang?"),
    ("Rute DOCK_IN ke R15", "Berikan rute terpendek dari DOCK_IN ke R15."),
    ("Shift & forklift", "Apakah jadwal shift saat ini sudah patuh terhadap aturan operator forklift?"),
    ("Aturan rantai dingin", "Apa aturan suhu untuk penyimpanan barang rantai dingin?"),
    ("Lanjutan multi-turn", "Kalau barang itu stoknya habis, apa prosedurnya?"),
    ("Di luar domain", "Berapa besaran tunjangan hari raya (THR) karyawan gudang?"),
]


def _runtime_siap(st: Dict[str, Any]) -> bool:
    if "runtime" in st and isinstance(st["runtime"], dict):
        return bool(st["runtime"].get("siap", False))
    return bool(st.get("siap", True))


def _runtime_sibuk(st: Dict[str, Any]) -> bool:
    if "runtime" in st and isinstance(st["runtime"], dict):
        return bool(st["runtime"].get("sedang_menjawab", False))
    return bool(st.get("sibuk", False))


def _render_header(st: Dict[str, Any]) -> str:
    siap = _runtime_siap(st)
    llm = st.get("llm", {})
    label = html.escape(label_mode(llm.get("mode", "demo"), llm.get("model", "-")))
    badge_siap = titik_status("ok", "Siap") if siap else titik_status("run", "Memuat…")
    return (
        '<div class="swa-header">'
        '  <div><h1>Smart Warehouse Agent</h1><p><span class="swa-kel">Kelompok 19</span> • Asisten Operasional &amp; Kebijakan Gudang</p></div>'
        '  <div class="swa-badges">'
        f'    <span class="swa-pill">Mode: {label}</span>'
        f'    <span class="swa-pill swa-pill-status">{badge_siap}</span>'
        '  </div>'
        '</div>'
    )


def _ringkas_observasi(obs: Any, ok: bool) -> str:
    if isinstance(obs, dict):
        if not ok:
            return str(obs.get("pesan") or obs.get("kode") or "Gagal")
        if "potongan" in obs:
            n = len(obs.get("potongan") or [])
            ambang = " (di bawah ambang)" if obs.get("di_bawah_ambang") else ""
            return f"{n} potongan ditemukan{ambang}"
        if "stok" in obs:
            return f"stok {obs.get('sku', '')}: {obs['stok']}"
        if "biaya_meter" in obs:
            return f"jarak {obs['biaya_meter']} m ({len(obs.get('path', []))} titik)"
        if "jadwal" in obs:
            return f"{len(obs['jadwal'])} shift disusun"
        if "patuh" in obs:
            return "patuh" if obs["patuh"] else f"{obs.get('jumlah_melanggar', '?')} shift melanggar"
        return "ok"
    if obs is None:
        return "ok" if ok else "gagal"
    return str(obs)[:120]


def _kumpulkan_sumber_dari_hasil(res: agent_core.AgentResult) -> List[Dict[str, Any]]:
    if res.retrieved_chunks:
        return agent_core.kumpulkan_sumber(res)
    potongan_trace: List[Dict[str, Any]] = []
    for st in res.trace:
        if isinstance(st.observation, dict) and st.observation.get("potongan"):
            potongan_trace = agent_core.gabung_potongan(potongan_trace, st.observation["potongan"])
    if not potongan_trace:
        return []
    salinan = agent_core.AgentResult(
        question=res.question,
        answer=res.answer,
        retrieved_chunks=potongan_trace,
    )
    return agent_core.kumpulkan_sumber(salinan)


def _format_hasil_akhir(res: agent_core.AgentResult, sumber: List[Dict[str, Any]]) -> str:
    obs_galat: Dict[str, Any] = {}
    for st in reversed(res.trace):
        if isinstance(st.observation, dict) and st.observation.get("ok") is False:
            obs_galat = st.observation
            break

    if res.stopped_reason == "DIBATALKAN":
        return format_pesan_galat(
            "DIBATALKAN",
            res.answer or agent_core.PESAN_GALAT["DIBATALKAN"],
            str(obs_galat.get("saran") or ""),
        )
    if res.stopped_reason in {"GALAT_LLM", "GALAT_MCP", "GALAT_RUNTIME", "MAX_STEPS", "RESPONS_KOSONG"}:
        kode_detail = str(obs_galat.get("kode_detail") or "")
        if res.stopped_reason == "GALAT_LLM":
            if obs_galat.get("penyebab") == "TIMEOUT":
                judul = "KONEKSI_BERMASALAH (TIMEOUT)"
            else:
                judul = kode_detail or "GALAT_LLM"
            saran = str(obs_galat.get("saran") or agent_core.PESAN_LLM.get(kode_detail, ("", ""))[1])
        else:
            judul = res.stopped_reason
            saran = str(obs_galat.get("saran") or "")
        pesan = res.answer or str(obs_galat.get("pesan") or agent_core.PESAN_GALAT.get(res.stopped_reason, ""))
        return format_pesan_galat(judul, pesan, saran)
    if (res.answer or "").strip().lower() == agent_core.REFUSAL_SENTENCE.lower():
        return format_pesan_galat("PENOLAKAN", res.answer)
    return konversi_sitasi(res.answer, sumber)


def _bangun_pesan_jejak(
    langkah: List[Dict[str, Any]], status: str, durasi: Optional[float] = None, catatan: Optional[List[str]] = None
) -> gr.ChatMessage:
    meta: Dict[str, Any] = {"title": "Jejak Berpikir", "status": status}
    if durasi is not None:
        meta["duration"] = round(float(durasi), 2)
    return gr.ChatMessage(
        role="assistant",
        content=format_jejak(langkah, status_keseluruhan=status, durasi_detik=durasi, catatan=catatan),
        metadata=meta,
    )


def _teks_pesan(item: Any) -> str:
    """Teks sebuah pesan chat; Gradio mengirim balik isi sebagai daftar bagian, bukan string."""
    isi = item.get("content") if isinstance(item, dict) else getattr(item, "content", None)
    if isinstance(isi, str):
        return isi
    bagian = isi if isinstance(isi, list) else [isi]
    return "".join(str((b.get("text") if isinstance(b, dict) else getattr(b, "text", "")) or "") for b in bagian)


def _potong_giliran(ch: List[Any], pertanyaan: str) -> List[Any]:
    """Membuang giliran terakhir dari chat bila memang berisi `pertanyaan`; selain itu chat dibiarkan.

    Pemeriksaan teks mencegah giliran lain terhapus, misalnya bila Stop ditekan sebelum pertanyaan
    sempat tampil.
    """
    items = list(ch or [])
    for i in range(len(items) - 1, -1, -1):
        role = items[i].get("role") if isinstance(items[i], dict) else getattr(items[i], "role", None)
        if role == "user":
            return items[:i] if _teks_pesan(items[i]).strip() == pertanyaan else items
    return items


def chat_handler(
    message: str,
    chat_history: List[Any],
    history_state: List[Dict[str, Any]],
    prior_chunks_state: List[Dict[str, Any]],
    sesi_id_state: str,
    runtime: Any,
    cancel_event: Optional[threading.Event] = None,
    mode_pilihan: Optional[str] = None,
    catatan_giliran: Optional[Dict[str, Any]] = None,
) -> Generator[Tuple[List[Any], str, List[Dict[str, Any]], List[Dict[str, Any]], Any, Any, Any], None, None]:
    """Generator sinkron untuk streaming jawaban agen ke UI Gradio."""
    if catatan_giliran is not None:
        ada, pertanyaan = validasi_input(message)
        if ada:
            # Dicatat di awal giliran supaya "Ulangi" tetap tahu pertanyaannya walau giliran ini gagal
            # atau dibatalkan Stop (generator dihentikan sebelum sampai ke akhir). Riwayat dan potongan
            # disimpan seperti sebelum giliran ini, sehingga pengulangan memakai konteks yang sama.
            catatan_giliran.update(pertanyaan=pertanyaan, riwayat=list(history_state or []),
                                   potongan=list(prior_chunks_state or []))

    st_now = runtime.status()
    siap_now = _runtime_siap(st_now)
    if not siap_now:
        err_html = format_pesan_galat(
            "GALAT_RUNTIME",
            "Sistem masih disiapkan (menyambungkan alat dan memuat basis pengetahuan). Coba lagi sebentar lagi.",
            "Tunggu hingga indikator berubah menjadi Siap.",
        )
        msgs = list(chat_history or [])
        _, bersih_draf = validasi_input(message)
        if message and message.strip():
            msgs.append(gr.ChatMessage(role="user", content=bersih_draf))
        msgs.append(gr.ChatMessage(role="assistant", content=err_html))
        yield (
            msgs,
            format_kartu_sumber([]),
            history_state,
            prior_chunks_state,
            gr.update(interactive=False),
            gr.update(interactive=False),
            gr.update(interactive=False),
        )
        return

    ok, bersih = validasi_input(message)
    if not ok:
        try:
            gr.Warning(bersih, title="Peringatan")
        except Exception:
            pass
        yield (
            gr.skip(),
            gr.skip(),
            gr.skip(),
            gr.skip(),
            gr.update(interactive=True),
            gr.update(interactive=True),
            gr.update(interactive=False),
        )
        return

    ev_q: queue.Queue[Dict[str, Any]] = queue.Queue()
    result_box: Dict[str, Any] = {}
    cancel_ev = cancel_event or threading.Event()
    cancel_ev.clear()

    def _on_event(ev: Dict[str, Any]) -> None:
        ev_q.put(ev)

    ask_kwargs: Dict[str, Any] = {
        "history": history_state,
        "prior_chunks": prior_chunks_state,
        "on_event": _on_event,
        "cancel_event": cancel_ev,
    }
    if (
        mode_pilihan == "Demo"
        and st_now.get("llm", {}).get("mode") == "gemini"
        and "llm" in inspect.signature(runtime.ask).parameters
    ):
        ask_kwargs["llm"] = buat_llm_demo()
    if "sesi_id" in inspect.signature(runtime.ask).parameters:
        ask_kwargs["sesi_id"] = sesi_id_state

    def _worker() -> None:
        try:
            result_box["res"] = runtime.ask(bersih, **ask_kwargs)
        except Exception as exc:
            result_box["err"] = str(exc)
        finally:
            ev_q.put({"type": "_eof"})

    base_chat = list(chat_history or []) + [gr.ChatMessage(role="user", content=bersih)]
    langkah: List[Dict[str, Any]] = []
    thought_per_step: Dict[int, str] = {}
    catatan: List[str] = []
    draf = ""
    t_mulai = time.perf_counter()

    antre_msg = "_menunggu antrean…_\n\n" if _runtime_sibuk(st_now) else ""
    awal_msgs = base_chat + ([gr.ChatMessage(role="assistant", content=antre_msg)] if antre_msg else []) + [_bangun_pesan_jejak(langkah, "pending")]
    yield (
        awal_msgs,
        format_kartu_sumber([]),
        history_state,
        prior_chunks_state,
        gr.update(interactive=False),
        gr.update(interactive=False),
        gr.update(interactive=True),
    )

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()

    while True:
        ev = ev_q.get()
        etype = ev.get("type")
        if etype == "_eof":
            break
        elif etype == "llm_cadangan":
            catatan.append(f"Langkah {ev.get('step', '?')}: {ev.get('text', '')}")
        elif etype == "thought":
            step_idx = int(ev.get("step") or 0)
            thought_per_step[step_idx] = str(ev.get("text") or "")
        elif etype == "tool_start":
            step_idx = int(ev.get("step") or len(langkah) + 1)
            langkah.append({
                "step": step_idx,
                "thought": ev.get("reason") or ev.get("thought") or thought_per_step.get(step_idx),
                "action": ev.get("action"),
                "action_input": ev.get("action_input"),
                "status": "running",
            })
        elif etype == "tool_end":
            step_idx = int(ev.get("step") or len(langkah) or 1)
            action_name = ev.get("action")
            ok_tool = bool(ev.get("ok", not ev.get("error", False)))
            obs = ev.get("observation")
            summary = ev.get("summary") or _ringkas_observasi(obs, ok_tool)
            durasi_ms = ev.get("duration_ms") if ev.get("duration_ms") is not None else ev.get("durasi_ms")

            target_idx = None
            for idx_item in range(len(langkah) - 1, -1, -1):
                if langkah[idx_item].get("status") == "running" and (
                    not action_name or langkah[idx_item].get("action") == action_name
                ):
                    target_idx = idx_item
                    break
            if target_idx is not None:
                langkah[target_idx].update({
                    "summary": summary,
                    "durasi_ms": durasi_ms,
                    "status": "ok" if ok_tool else "error",
                })
            else:
                langkah.append({
                    "step": step_idx,
                    "thought": ev.get("thought") or thought_per_step.get(step_idx),
                    "action": action_name,
                    "action_input": ev.get("action_input"),
                    "summary": summary,
                    "durasi_ms": durasi_ms,
                    "status": "ok" if ok_tool else "error",
                })
        elif etype == "step_start":
            if ev.get("thought") or ev.get("action"):
                langkah.append({
                    "step": ev.get("step", len(langkah) + 1),
                    "thought": ev.get("thought"),
                    "action": ev.get("action"),
                    "action_input": ev.get("action_input"),
                    "status": "running",
                })
        elif etype == "step_done":
            idx = ev.get("step", len(langkah))
            item = {
                "step": idx,
                "thought": ev.get("thought"),
                "action": ev.get("action"),
                "action_input": ev.get("action_input"),
                "summary": ev.get("summary", "ok"),
                "durasi_ms": ev.get("durasi_ms"),
                "status": "error" if ev.get("error") else "ok",
            }
            if 1 <= idx <= len(langkah):
                langkah[idx - 1] = item
            else:
                langkah.append(item)
        elif etype == "answer_delta":
            potongan = ev.get("text") if "text" in ev else ev.get("delta", "")
            draf += str(potongan or "")
        elif etype == "answer_reset":
            draf = ""
        elif etype == "answer_checking":
            if ev.get("text"):
                draf = str(ev["text"])
        elif etype == "answer_final":
            if "text" in ev:
                draf = str(ev.get("text") or "")
            elif "answer" in ev:
                draf = str(ev.get("answer") or "")

        msgs = base_chat + [_bangun_pesan_jejak(langkah, "pending", catatan=catatan)]
        tampil = ubah_panah_latex(draf)  # draf utuh diubah, jadi notasi yang terpotong antar-potongan ikut terganti
        if etype == "answer_checking":
            msgs.append(gr.ChatMessage(role="assistant", content=f"_memeriksa sitasi…_\n\n{tampil}"))
        elif draf:
            label = "_draf • sedang ditulis_\n\n" if etype == "answer_delta" else ""
            msgs.append(gr.ChatMessage(role="assistant", content=f"{label}{tampil}"))
        yield (
            msgs,
            format_kartu_sumber([]),
            history_state,
            prior_chunks_state,
            gr.update(interactive=False),
            gr.update(interactive=False),
            gr.update(interactive=True),
        )

    thread.join(timeout=2.0)
    durasi = time.perf_counter() - t_mulai
    res: Optional[agent_core.AgentResult] = result_box.get("res")
    siap_akhir = _runtime_siap(runtime.status())
    if res is None:
        err_html = format_pesan_galat("GALAT_RUNTIME", result_box.get("err", "Kesalahan tidak diketahui."))
        yield (
            base_chat + [_bangun_pesan_jejak(langkah, "done", durasi, catatan), gr.ChatMessage(role="assistant", content=err_html)],
            format_kartu_sumber([]),
            history_state,
            prior_chunks_state,
            gr.update(interactive=siap_akhir),
            gr.update(interactive=siap_akhir),
            gr.update(interactive=False),
        )
        return

    sumber_raw = _kumpulkan_sumber_dari_hasil(res)
    potongan_giliran_ini = {
        (str(p.get("doc_id", "")).strip().lower(), str(p.get("bab", "")).strip().lower())
        for st in res.trace
        if st.action == "cari_dokumen" and isinstance(st.observation, dict)
        for p in st.observation.get("potongan", [])
    }
    sumber = []
    for item in sumber_raw:
        kunci = (str(item.get("doc_id", "")).strip().lower(), str(item.get("bab", "")).strip().lower())
        if kunci in potongan_giliran_ini:
            sumber.append(item)
        elif item.get("dikutip"):
            sumber.append({**item, "dari_sebelumnya": True})
    sumber = [
        {**item, "nomor": idx}
        for idx, item in enumerate(sumber, start=1)
    ]
    final_tampil = _format_hasil_akhir(res, sumber)

    if res.stopped_reason == "final_answer":
        new_history = list(history_state or []) + [
            {"role": "user", "content": bersih},
            {"role": "assistant", "content": res.answer},
        ]
        new_prior = list(res.retrieved_chunks) if res.retrieved_chunks else [dict(p) for p in sumber]
    else:
        new_history = list(history_state or [])
        new_prior = list(prior_chunks_state or [])

    try:
        runtime.simpan_transkrip(res, sesi_id_state)
    except Exception:
        pass

    yield (
        base_chat + [_bangun_pesan_jejak(langkah, "done", durasi, catatan), gr.ChatMessage(role="assistant", content=final_tampil)],
        format_kartu_sumber(sumber, pesan_kosong="Giliran ini tidak memakai dokumen."),
        new_history,
        new_prior,
        gr.update(value="", interactive=siap_akhir),
        gr.update(interactive=siap_akhir),
        gr.update(interactive=False),
    )


def build_blocks(runtime: Any) -> gr.Blocks:
    """Membangun antarmuka Gradio Blocks tanpa langsung meluncurkannya."""
    cancel_event = threading.Event()

    with gr.Blocks(title="Smart Warehouse Agent") as demo:
        history_state = gr.State([])
        prior_chunks_state = gr.State([])
        sesi_id_state = gr.State(str(uuid.uuid4()))
        catatan_state = gr.State({})  # pertanyaan terakhir per sesi browser, diubah di tempat

        st_init = runtime.status()
        siap_init = _runtime_siap(st_init)
        kunci_ada = bool(st_init.get("llm", {}).get("kunci_tersedia", False))
        mode_awal = "Gemini" if (str(st_init.get("llm", {}).get("mode", "")).lower() == "gemini" and kunci_ada) else "Demo"
        t_start_ui = time.monotonic()

        header_html = gr.HTML(_render_header(st_init))
        startup_banner = gr.Markdown(
            "" if siap_init else "⏳ Menyambungkan alat… / Memuat basis pengetahuan… (0 detik)",
            visible=not siap_init,
        )

        with gr.Row(elem_classes=["swa-main-row"]):
            with gr.Column(scale=13, min_width=520):
                chatbot = gr.Chatbot(
                    height=500,
                    buttons=["copy", "copy_all"],
                    group_consecutive_messages=True,
                    sanitize_html=True,
                    render_markdown=True,
                    elem_classes=["swa-chat"],
                )
                with gr.Row():
                    msg_box = gr.Textbox(
                        placeholder="Tanyakan stok, rute gudang, atau SOP/kebijakan…",
                        show_label=False,
                        interactive=siap_init,
                        scale=8,
                    )
                    btn_kirim = gr.Button("Kirim", variant="primary", interactive=siap_init, scale=1)
                    btn_stop = gr.Button("Stop", variant="stop", interactive=False, scale=1)
                with gr.Row():
                    mode_radio = gr.Radio(
                        choices=["Gemini", "Demo"] if kunci_ada else ["Demo"],
                        value=mode_awal,
                        label="Mode Sesi" if kunci_ada else "Mode Sesi (Gemini nonaktif: GEMINI_API_KEY tidak tersedia)",
                        interactive=kunci_ada,
                        scale=4,
                    )
                    btn_ulangi = gr.Button("Ulangi", size="sm", scale=1)
                    btn_baru = gr.Button("Percakapan baru", size="sm", scale=1)
                with gr.Row():
                    for label, q_text in CONTOH_PERTANYAAN:
                        b = gr.Button(label, size="sm")
                        b.click(lambda q=q_text: q, outputs=[msg_box], api_visibility="private")

            with gr.Column(scale=7, min_width=340):
                with gr.Row():
                    btn_tab_sumber = gr.Button("Sumber Dokumen", elem_id="swa-btn-tab-sumber", variant="primary", size="sm")
                    btn_tab_status = gr.Button("Status Sistem", elem_id="swa-btn-tab-status", variant="secondary", size="sm")
                col_sumber = gr.Column(visible=True)
                with col_sumber:
                    sumber_html = gr.HTML(format_kartu_sumber([]))
                col_status = gr.Column(visible=False)
                with col_status:
                    status_html = gr.HTML(format_status_sistem(st_init))

                btn_tab_sumber.click(
                    lambda: (gr.update(visible=True), gr.update(visible=False), gr.update(variant="primary"), gr.update(variant="secondary")),
                    outputs=[col_sumber, col_status, btn_tab_sumber, btn_tab_status],
                    api_visibility="private",
                )
                btn_tab_status.click(
                    lambda: (gr.update(visible=False), gr.update(visible=True), gr.update(variant="secondary"), gr.update(variant="primary")),
                    outputs=[col_sumber, col_status, btn_tab_sumber, btn_tab_status],
                    api_visibility="private",
                )

        timer = gr.Timer(2.0)

        def _tick_status():
            st = runtime.status()
            siap = _runtime_siap(st)
            detik = int(time.monotonic() - t_start_ui)
            banner_upd = gr.update(value="", visible=False) if siap else gr.update(
                value=f"⏳ Menyambungkan alat… / Memuat basis pengetahuan… ({detik} detik)", visible=True
            )
            return (
                _render_header(st),
                format_status_sistem(st),
                banner_upd,
                gr.update(interactive=siap),
                gr.update(interactive=siap),
            )

        timer.tick(_tick_status, outputs=[header_html, status_html, startup_banner, msg_box, btn_kirim], api_name="status_sistem")

        def _submit(msg, ch, hs, pc, sid, mode_sel, catatan=None):
            yield from chat_handler(msg, ch, hs, pc, sid, runtime, cancel_event, mode_pilihan=mode_sel,
                                    catatan_giliran=catatan)

        ev_send = btn_kirim.click(
            _submit,
            inputs=[msg_box, chatbot, history_state, prior_chunks_state, sesi_id_state, mode_radio, catatan_state],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
            api_name="kirim",
        )
        ev_enter = msg_box.submit(
            _submit,
            inputs=[msg_box, chatbot, history_state, prior_chunks_state, sesi_id_state, mode_radio, catatan_state],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
            api_name="submit",
        )

        def _stop():
            cancel_event.set()

        btn_stop.click(_stop, cancels=[ev_send, ev_enter], api_name="stop")

        def _baru(catatan=None):
            if catatan is not None:
                catatan.clear()
            return [], format_kartu_sumber([]), [], [], str(uuid.uuid4())

        btn_baru.click(
            _baru,
            inputs=[catatan_state],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, sesi_id_state],
            api_name="baru",
        )

        def _ulangi(hs, ch, pc, sid, mode_sel, catatan=None):
            pertanyaan = (catatan or {}).get("pertanyaan")
            if not pertanyaan:  # belum ada pertanyaan: tidak ada yang berubah
                yield tuple(gr.skip() for _ in range(7))
                return
            yield from chat_handler(
                pertanyaan,
                _potong_giliran(ch, pertanyaan),
                list(catatan.get("riwayat") or []),
                list(catatan.get("potongan") or []),
                sid,
                runtime,
                cancel_event,
                mode_pilihan=mode_sel,
                catatan_giliran=catatan,
            )

        btn_ulangi.click(
            _ulangi,
            inputs=[history_state, chatbot, prior_chunks_state, sesi_id_state, mode_radio, catatan_state],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
            api_name="ulangi",
        )

    return demo
