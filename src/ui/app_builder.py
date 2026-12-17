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
    validasi_input,
)

APP_CSS = """
.swa-header {
  display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
  gap: 12px; padding: 14px 18px; border-radius: 12px;
  background: linear-gradient(135deg, #0f2942 0%, #0d5c63 100%);
  color: #f8fafc; margin-bottom: 10px;
}
.swa-header h1 { margin: 0; font-size: 1.35rem; font-weight: 700; color: #ffffff; }
.swa-header p { margin: 2px 0 0; font-size: 0.88rem; color: #cbd5e1; }
.swa-badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
.swa-pill {
  padding: 4px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
  background: rgba(255,255,255,0.14); color: #f8fafc; border: 1px solid rgba(255,255,255,0.22);
}
.swa-source-card {
  border: 1px solid rgba(148, 163, 184, 0.35); border-radius: 10px;
  padding: 10px 12px; margin-bottom: 10px; transition: box-shadow 0.25s, border-color 0.25s;
}
.swa-source-card.swa-highlight {
  border-color: #0d9488; box-shadow: 0 0 0 3px rgba(13, 148, 136, 0.28);
}
.swa-source-head { display: flex; align-items: center; gap: 8px; margin-bottom: 4px; }
.swa-source-num { font-weight: 700; color: #0d9488; }
.swa-source-id { font-family: monospace; font-size: 0.85rem; opacity: 0.85; }
.swa-badge { margin-left: auto; font-size: 0.72rem; padding: 2px 8px; border-radius: 999px; font-weight: 600; }
.swa-badge-cited { background: #0d9488; color: #ffffff; }
.swa-badge-fetched { background: rgba(148, 163, 184, 0.25); }
.swa-source-title { font-weight: 600; font-size: 0.92rem; }
.swa-source-bab { font-size: 0.82rem; opacity: 0.8; margin-bottom: 6px; }
.swa-sim-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.swa-sim-bar { flex: 1; height: 6px; border-radius: 999px; background: rgba(148, 163, 184, 0.25); overflow: hidden; }
.swa-sim-fill { height: 100%; background: #0d9488; }
.swa-sim-val { font-size: 0.78rem; font-family: monospace; }
.swa-cite {
  display: inline-block; padding: 0 5px; border-radius: 4px; font-weight: 600;
  background: rgba(13, 148, 136, 0.16); color: #0d9488; text-decoration: none;
}
.swa-alert { border-radius: 10px; padding: 10px 12px; border-left: 4px solid; margin: 4px 0; }
.swa-msg-error { border-color: #dc2626; background: rgba(220, 38, 38, 0.08); }
.swa-msg-refusal { border-color: #0284c7; background: rgba(2, 132, 199, 0.08); }
.swa-alert-title { font-weight: 700; margin-bottom: 4px; }
.swa-tool-table { width: 100%; border-collapse: collapse; font-size: 0.82rem; margin-top: 8px; }
.swa-tool-table th, .swa-tool-table td {
  border-bottom: 1px solid rgba(148, 163, 184, 0.25); padding: 5px 6px; text-align: left;
}
@media (max-width: 900px) {
  .swa-main-row { flex-direction: column !important; }
}
"""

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
    document.querySelector('[data-tab-id="tab-sumber"]') ||
    document.getElementById('swa-tab-sumber-button') ||
    Array.from(document.querySelectorAll('button[role="tab"]')).find(
      (b) => (b.textContent || '').trim() === 'Sumber Dokumen'
    );
  if (tabBtn && tabBtn.getAttribute('aria-selected') !== 'true') {
    tabBtn.click();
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
    mode = html.escape(str(llm.get("mode", "demo")))
    model = html.escape(str(llm.get("model", "-")))
    badge_siap = "🟢 Siap" if siap else "🟡 Memuat…"
    return (
        '<div class="swa-header">'
        '  <div><h1>Smart Warehouse Agent</h1><p>Kelompok 19 • Asisten Operasional &amp; Kebijakan Gudang</p></div>'
        '  <div class="swa-badges">'
        f'    <span class="swa-pill">Mode: {mode} ({model})</span>'
        f'    <span class="swa-pill">{badge_siap}</span>'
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


def _bangun_pesan_jejak(langkah: List[Dict[str, Any]], status: str, durasi: Optional[float] = None) -> gr.ChatMessage:
    meta: Dict[str, Any] = {"title": "Jejak Berpikir", "status": status}
    if durasi is not None:
        meta["duration"] = round(float(durasi), 2)
    return gr.ChatMessage(
        role="assistant",
        content=format_jejak(langkah, status_keseluruhan=status, durasi_detik=durasi),
        metadata=meta,
    )


def _potong_giliran_terakhir(ch: List[Any]) -> List[Any]:
    items = list(ch or [])
    for i in range(len(items) - 1, -1, -1):
        role = items[i].get("role") if isinstance(items[i], dict) else getattr(items[i], "role", None)
        if role == "user":
            return items[:i]
    return []


def chat_handler(
    message: str,
    chat_history: List[Any],
    history_state: List[Dict[str, Any]],
    prior_chunks_state: List[Dict[str, Any]],
    sesi_id_state: str,
    runtime: Any,
    cancel_event: Optional[threading.Event] = None,
    mode_pilihan: Optional[str] = None,
) -> Generator[Tuple[List[Any], str, List[Dict[str, Any]], List[Dict[str, Any]], Any, Any, Any], None, None]:
    """Generator sinkron untuk streaming jawaban agen ke UI Gradio."""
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
            gr.Warning(bersih)
        except Exception:
            pass
        yield (
            chat_history,
            format_kartu_sumber([]),
            history_state,
            prior_chunks_state,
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

        msgs = base_chat + [_bangun_pesan_jejak(langkah, "pending")]
        if etype == "answer_checking":
            msgs.append(gr.ChatMessage(role="assistant", content=f"_memeriksa sitasi…_\n\n{draf}"))
        elif draf:
            label = "_draf • sedang ditulis_\n\n" if etype == "answer_delta" else ""
            msgs.append(gr.ChatMessage(role="assistant", content=f"{label}{draf}"))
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
            base_chat + [_bangun_pesan_jejak(langkah, "done", durasi), gr.ChatMessage(role="assistant", content=err_html)],
            format_kartu_sumber([]),
            history_state,
            prior_chunks_state,
            gr.update(interactive=siap_akhir),
            gr.update(interactive=siap_akhir),
            gr.update(interactive=False),
        )
        return

    sumber = _kumpulkan_sumber_dari_hasil(res)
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
        base_chat + [_bangun_pesan_jejak(langkah, "done", durasi), gr.ChatMessage(role="assistant", content=final_tampil)],
        format_kartu_sumber(sumber),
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
            with gr.Column(scale=13):
                chatbot = gr.Chatbot(
                    height=500,
                    buttons=["copy", "copy_all"],
                    group_consecutive_messages=True,
                    sanitize_html=True,
                    render_markdown=True,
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

            with gr.Column(scale=7):
                with gr.Tabs():
                    with gr.Tab("Sumber Dokumen", id="tab-sumber", elem_id="swa-tab-sumber"):
                        sumber_html = gr.HTML(format_kartu_sumber([]))
                    with gr.Tab("Status Sistem", id="tab-status", elem_id="swa-tab-status"):
                        status_html = gr.HTML(format_status_sistem(st_init))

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

        def _submit(msg, ch, hs, pc, sid, mode_sel):
            yield from chat_handler(msg, ch, hs, pc, sid, runtime, cancel_event, mode_pilihan=mode_sel)

        ev_send = btn_kirim.click(
            _submit,
            inputs=[msg_box, chatbot, history_state, prior_chunks_state, sesi_id_state, mode_radio],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
            api_name="kirim",
        )
        ev_enter = msg_box.submit(
            _submit,
            inputs=[msg_box, chatbot, history_state, prior_chunks_state, sesi_id_state, mode_radio],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
            api_name="submit",
        )

        def _stop():
            cancel_event.set()

        btn_stop.click(_stop, cancels=[ev_send, ev_enter], api_name="stop")

        def _baru():
            return [], format_kartu_sumber([]), [], [], str(uuid.uuid4())

        btn_baru.click(
            _baru,
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, sesi_id_state],
            api_name="baru",
        )

        def _ulangi(hs, ch, pc, sid, mode_sel):
            last_q = next((m["content"] for m in reversed(hs or []) if m.get("role") == "user"), "")
            if not last_q:
                siap = _runtime_siap(runtime.status())
                yield ch, format_kartu_sumber([]), hs, pc, gr.update(interactive=siap), gr.update(interactive=siap), gr.update(interactive=False)
                return
            yield from chat_handler(
                last_q,
                _potong_giliran_terakhir(ch),
                hs[:-2] if len(hs) >= 2 else [],
                pc,
                sid,
                runtime,
                cancel_event,
                mode_pilihan=mode_sel,
            )

        btn_ulangi.click(
            _ulangi,
            inputs=[history_state, chatbot, prior_chunks_state, sesi_id_state, mode_radio],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
            api_name="ulangi",
        )

    return demo
