"""Pembangun antarmuka Gradio 6.33.1 dan handler streaming untuk Smart Warehouse Agent."""

from __future__ import annotations

import os
import queue
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Generator, List, Optional, Tuple

import gradio as gr

import agent_cli
import agent_core
from llm_client import FakeLLM, LLMResponse, ToolCall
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
  const num = link.getAttribute('data-sumber');
  const target = document.getElementById('sumber-' + num);
  if (target) {
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    target.classList.add('swa-highlight');
    setTimeout(() => target.classList.remove('swa-highlight'), 1800);
  }
});
"""

CONTOH_PERTANYAAN = [
    ("Cek stok SKU-M003", "Berapa stok SKU-M003 saat ini di gudang?"),
    ("Rute DOCK_IN ke R15", "Berikan rute terpendek dari DOCK_IN ke R15."),
    ("Shift & forklift", "Apakah jadwal shift saat ini sudah patuh terhadap aturan operator forklift?"),
    ("Aturan rantai dingin", "Apa aturan suhu untuk penyimpanan barang rantai dingin?"),
    ("Lanjutan multi-turn", "Lalu bagaimana prosedur jika suhunya menyimpang?"),
    ("Di luar domain", "Berapa besaran tunjangan hari raya (THR) karyawan gudang?"),
]


class DemoRuntime:
    """Runtime ringan berbasis FakeLLM untuk mode demo & pengujian UI."""

    def __init__(self, mcp_target: Any = None, rag_fn: Any = None) -> None:
        self.mcp_target = mcp_target
        self.rag_fn = rag_fn or self._default_rag
        self.mode = "Demo"
        self.model = "FakeLLM-Demo"
        self._lock = threading.Lock()
        self.siap = True
        self.alat_stats: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def _default_rag(kueri: str, **_kwargs: Any) -> Dict[str, Any]:
        if "thr" in kueri.lower():
            return {"kueri": kueri, "top_similarity": 0.12, "di_bawah_ambang": True, "potongan": []}
        return {
            "kueri": kueri,
            "top_similarity": 0.88,
            "di_bawah_ambang": False,
            "potongan": [
                {
                    "doc_id": "SOP-03",
                    "judul": "SOP Rantai Dingin",
                    "bab": "2. Ketentuan Suhu Penyimpanan",
                    "chunk_id": "SOP-03_2",
                    "teks": "Produk chilled disimpan pada suhu 2–8 °C dan produk beku pada -18 °C.",
                    "similarity": 0.88,
                }
            ],
        }

    def status_ringkas(self) -> Dict[str, Any]:
        return {
            "mcp": {"tersambung": True, "jumlah_alat": 4, "sejak": "aktif"},
            "kb": {"siap": True, "dokumen": 6, "chunk": 42, "model": "demo-hash"},
            "llm": {"mode": self.mode, "model": self.model, "kunci_tersedia": bool(os.getenv("GEMINI_API_KEY"))},
            "alat": self.alat_stats,
        }

    def ask(
        self,
        question: str,
        *,
        history: Optional[List[Dict[str, Any]]] = None,
        prior_chunks: Optional[List[Dict[str, Any]]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> agent_core.AgentResult:
        emit = on_event or (lambda _ev: None)
        t0 = time.perf_counter()
        if cancel_event and cancel_event.is_set():
            return agent_core.AgentResult(
                question=question,
                answer=agent_core.PESAN_GALAT["DIBATALKAN"],
                stopped_reason="DIBATALKAN",
            )

        emit({"type": "step_start", "step": 1, "thought": "Mencari informasi terkait pertanyaan."})
        if cancel_event and cancel_event.is_set():
            return agent_core.AgentResult(
                question=question,
                answer=agent_core.PESAN_GALAT["DIBATALKAN"],
                stopped_reason="DIBATALKAN",
            )

        if "thr" in question.lower():
            llm = FakeLLM([
                LLMResponse(text="Cari kebijakan THR.", tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "tunjangan hari raya"})]),
                LLMResponse(text=agent_core.REFUSAL_SENTENCE),
            ])
        else:
            llm = FakeLLM([
                LLMResponse(text="Periksa SOP terkait.", tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": question})]),
                LLMResponse(text="Berdasarkan SOP, produk chilled disimpan pada suhu 2–8 °C [SOP-03, 2. Ketentuan Suhu Penyimpanan]."),
            ])

        if self.mcp_target is not None:
            res = agent_core.run_agent(question, llm, mcp_target=self.mcp_target, rag_fn=self.rag_fn)
        else:
            chunks = self.rag_fn(question).get("potongan", [])
            ans = agent_core.REFUSAL_SENTENCE if "thr" in question.lower() else (
                "Berdasarkan SOP, produk chilled disimpan pada suhu 2–8 °C [SOP-03, 2. Ketentuan Suhu Penyimpanan]."
            )
            res = agent_core.AgentResult(
                question=question,
                answer=ans,
                trace=[agent_core.TraceStep(step=1, thought="Periksa SOP terkait.", action="cari_dokumen", action_input={"kueri": question}, observation={"potongan": chunks})],
                tools_used=["cari_dokumen"],
                citations_valid=True,
                stopped_reason="final_answer",
            )

        for chunk_idx, step in enumerate(res.trace, start=1):
            emit({
                "type": "step_done",
                "step": chunk_idx,
                "thought": step.thought,
                "action": step.action,
                "action_input": step.action_input,
                "summary": "Selesai",
                "durasi_ms": 12.0,
            })
        emit({"type": "answer_delta", "delta": res.answer[:24]})
        emit({"type": "answer_checking"})
        emit({"type": "answer_final", "answer": res.answer})
        _ = time.perf_counter() - t0
        return res

    def simpan_transkrip(self, result: agent_core.AgentResult, sesi_id: str) -> Tuple[Path, Path]:
        return agent_cli.save_transcript(result, prefix=f"{sesi_id[:8]}_{int(time.time())}")


def _bangun_pesan_jejak(langkah: List[Dict[str, Any]], status: str, durasi: Optional[float] = None) -> gr.ChatMessage:
    return gr.ChatMessage(
        role="assistant",
        content=format_jejak(langkah, status_keseluruhan=status, durasi_detik=durasi),
        metadata={"title": "Jejak Berpikir", "status": status, "duration": durasi},
    )


def chat_handler(
    message: str,
    chat_history: List[Any],
    history_state: List[Dict[str, Any]],
    prior_chunks_state: List[Dict[str, Any]],
    sesi_id_state: str,
    runtime: Any,
    cancel_event: Optional[threading.Event] = None,
) -> Generator[Tuple[List[Any], str, List[Dict[str, Any]], List[Dict[str, Any]], Any, Any, Any], None, None]:
    """Generator sinkron untuk streaming jawaban agen ke UI Gradio."""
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

    def _worker() -> None:
        try:
            result_box["res"] = runtime.ask(
                bersih,
                history=history_state,
                prior_chunks=prior_chunks_state,
                on_event=_on_event,
                cancel_event=cancel_ev,
            )
        except Exception as exc:
            result_box["err"] = str(exc)
        finally:
            ev_q.put({"type": "_eof"})

    base_chat = list(chat_history or []) + [gr.ChatMessage(role="user", content=bersih)]
    langkah: List[Dict[str, Any]] = []
    draf = ""
    t_mulai = time.perf_counter()

    yield (
        base_chat + [_bangun_pesan_jejak(langkah, "pending")],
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
        if etype == "step_start":
            langkah.append({"step": ev.get("step"), "thought": ev.get("thought"), "status": "running"})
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
            if idx <= len(langkah):
                langkah[idx - 1] = item
            else:
                langkah.append(item)
        elif etype == "answer_delta":
            draf += ev.get("delta", "")
        elif etype == "answer_reset":
            draf = ""
        elif etype == "answer_checking":
            pass
        elif etype == "answer_final":
            draf = ev.get("answer", draf)

        msgs = base_chat + [_bangun_pesan_jejak(langkah, "pending")]
        if draf:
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
    if res is None:
        err_html = format_pesan_galat("GALAT_RUNTIME", result_box.get("err", "Kesalahan tidak diketahui."))
        yield (
            base_chat + [_bangun_pesan_jejak(langkah, "done", durasi), gr.ChatMessage(role="assistant", content=err_html)],
            format_kartu_sumber([]),
            history_state,
            prior_chunks_state,
            gr.update(interactive=True),
            gr.update(interactive=True),
            gr.update(interactive=False),
        )
        return

    sumber: List[Dict[str, Any]] = []
    for st in res.trace:
        if isinstance(st.observation, dict) and st.observation.get("potongan"):
            for i, p in enumerate(st.observation["potongan"], start=len(sumber) + 1):
                sumber.append({"nomor": i, **p})

    if res.stopped_reason == "DIBATALKAN":
        final_tampil = format_pesan_galat("DIBATALKAN", res.answer)
    else:
        final_tampil = konversi_sitasi(res.answer, sumber)

    new_history = list(history_state or []) + [
        {"role": "user", "content": bersih},
        {"role": "assistant", "content": res.answer},
    ]
    new_prior = [p for p in sumber]
    try:
        runtime.simpan_transkrip(res, sesi_id_state)
    except Exception:
        pass

    yield (
        base_chat + [_bangun_pesan_jejak(langkah, "done", durasi), gr.ChatMessage(role="assistant", content=final_tampil)],
        format_kartu_sumber(sumber),
        new_history,
        new_prior,
        gr.update(interactive=True),
        gr.update(interactive=True),
        gr.update(interactive=False),
    )


def build_blocks(runtime: Any) -> gr.Blocks:
    """Membangun antarmuka Gradio Blocks tanpa langsung meluncurkannya."""
    cancel_event = threading.Event()

    with gr.Blocks(title="Smart Warehouse Agent") as demo:
        history_state = gr.State([])
        prior_chunks_state = gr.State([])
        sesi_id_state = gr.State(str(uuid.uuid4()))

        st_init = runtime.status_ringkas()
        gr.HTML(
            f'<div class="swa-header">'
            f'  <div><h1>Smart Warehouse Agent</h1><p>Kelompok 19 • Asisten Operasional &amp; Kebijakan Gudang</p></div>'
            f'  <div class="swa-badges">'
            f'    <span class="swa-pill">Mode: {st_init["llm"]["mode"]} ({st_init["llm"]["model"]})</span>'
            f'    <span class="swa-pill">{"🟢 Siap" if runtime.siap else "🟡 Memuat…"}</span>'
            f'  </div>'
            f'</div>'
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
                        scale=8,
                    )
                    btn_kirim = gr.Button("Kirim", variant="primary", scale=1)
                    btn_stop = gr.Button("Stop", variant="stop", interactive=False, scale=1)
                with gr.Row():
                    btn_ulangi = gr.Button("Ulangi", size="sm")
                    btn_baru = gr.Button("Percakapan baru", size="sm")
                with gr.Row():
                    for label, q_text in CONTOH_PERTANYAAN:
                        b = gr.Button(label, size="sm")
                        b.click(lambda q=q_text: q, outputs=[msg_box])

            with gr.Column(scale=7):
                with gr.Tabs():
                    with gr.Tab("Sumber Dokumen"):
                        sumber_html = gr.HTML(format_kartu_sumber([]))
                    with gr.Tab("Status Sistem"):
                        status_html = gr.HTML(format_status_sistem(st_init))

        timer = gr.Timer(2.0)
        timer.tick(lambda: format_status_sistem(runtime.status_ringkas()), outputs=[status_html])

        def _submit(msg, ch, hs, pc, sid):
            yield from chat_handler(msg, ch, hs, pc, sid, runtime, cancel_event)

        ev_send = btn_kirim.click(
            _submit,
            inputs=[msg_box, chatbot, history_state, prior_chunks_state, sesi_id_state],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
        )
        ev_enter = msg_box.submit(
            _submit,
            inputs=[msg_box, chatbot, history_state, prior_chunks_state, sesi_id_state],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
        )

        def _stop():
            cancel_event.set()

        btn_stop.click(_stop, cancels=[ev_send, ev_enter])

        def _baru():
            return [], format_kartu_sumber([]), [], [], str(uuid.uuid4())

        btn_baru.click(_baru, outputs=[chatbot, sumber_html, history_state, prior_chunks_state, sesi_id_state])

        def _ulangi(hs, ch, pc, sid):
            last_q = next((m["content"] for m in reversed(hs or []) if m.get("role") == "user"), "")
            if not last_q:
                yield ch, format_kartu_sumber([]), hs, pc, gr.update(interactive=True), gr.update(interactive=True), gr.update(interactive=False)
                return
            yield from chat_handler(last_q, ch[:-2] if len(ch) >= 2 else [], hs[:-2] if len(hs) >= 2 else [], pc, sid, runtime, cancel_event)

        btn_ulangi.click(
            _ulangi,
            inputs=[history_state, chatbot, prior_chunks_state, sesi_id_state],
            outputs=[chatbot, sumber_html, history_state, prior_chunks_state, msg_box, btn_kirim, btn_stop],
        )

    return demo
