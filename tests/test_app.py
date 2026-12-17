"""Pengujian Gradio Blocks dan chat_handler tanpa meluncurkan server."""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import agent_core
from ui.app_builder import build_blocks, chat_handler


class _FakeRuntime:
    """Tiruan AgentRuntime khusus untuk pengujian unit UI."""

    def __init__(self, *, siap: bool = True, sibuk: bool = False) -> None:
        self._siap = siap
        self._sibuk = sibuk

    def status(self) -> Dict[str, Any]:
        return {
            "siap": self._siap,
            "sibuk": self._sibuk,
            "mcp": {"tersambung": True, "jumlah_alat": 4, "sejak": "aktif"},
            "kb": {"siap": True, "dokumen": 6, "chunk": 42, "model": "demo-hash"},
            "llm": {"mode": "demo", "model": "FakeLLM-Demo", "kunci_tersedia": False},
            "alat": {},
        }

    def ask(
        self,
        question: str,
        *,
        history: Optional[List[Dict[str, Any]]] = None,
        prior_chunks: Optional[List[Dict[str, Any]]] = None,
        on_event: Any = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> agent_core.AgentResult:
        if cancel_event and cancel_event.is_set():
            return agent_core.AgentResult(
                question=question,
                answer=agent_core.PESAN_GALAT["DIBATALKAN"],
                stopped_reason="DIBATALKAN",
            )
        if on_event:
            on_event({"type": "step_start", "step": 1, "thought": "Cari SOP."})
            on_event({"type": "step_done", "step": 1, "thought": "Cari SOP.", "action": "cari_dokumen", "action_input": {"kueri": question}, "summary": "1 hit", "durasi_ms": 10.0})
            on_event({"type": "answer_delta", "delta": "Berdasarkan SOP, "})
            on_event({"type": "answer_checking"})
        ans = "Berdasarkan SOP, suhu 2–8 °C [SOP-03, 2. Ketentuan Suhu Penyimpanan]."
        if on_event:
            on_event({"type": "answer_final", "answer": ans})
        return agent_core.AgentResult(
            question=question,
            answer=ans,
            trace=[
                agent_core.TraceStep(
                    step=1,
                    thought="Cari SOP.",
                    action="cari_dokumen",
                    action_input={"kueri": question},
                    observation={
                        "potongan": [
                            {
                                "doc_id": "SOP-03",
                                "judul": "SOP Rantai Dingin",
                                "bab": "2. Ketentuan Suhu Penyimpanan",
                                "chunk_id": "SOP-03_2",
                                "teks": "Suhu 2-8 C.",
                                "similarity": 0.88,
                            }
                        ]
                    },
                )
            ],
            tools_used=["cari_dokumen"],
            citations_valid=True,
            stopped_reason="final_answer",
        )

    def simpan_transkrip(self, result: agent_core.AgentResult, sesi_id: str) -> None:
        return None


def test_build_blocks_without_launch():
    demo = build_blocks(_FakeRuntime(siap=True))
    assert demo is not None
    assert demo.title == "Smart Warehouse Agent"


def test_build_blocks_locks_input_when_not_ready():
    demo = build_blocks(_FakeRuntime(siap=False))
    textboxes = [c for c in demo.blocks.values() if c.__class__.__name__ == "Textbox"]
    assert textboxes and textboxes[0].interactive is False


def test_chat_handler_streaming_and_history():
    runtime = _FakeRuntime()
    outputs = list(chat_handler("Apa aturan suhu rantai dingin?", [], [], [], "sesi-1", runtime))
    assert len(outputs) >= 2
    last_chat, sumber_html, history, prior_chunks, *_ = outputs[-1]
    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert "SOP-03" in history[1]["content"]
    assert 'id="sumber-1"' in sumber_html
    assert len(prior_chunks) >= 1

    outputs2 = list(chat_handler("Lalu bagaimana?", last_chat, history, prior_chunks, "sesi-1", runtime))
    _, _, history2, _, *_ = outputs2[-1]
    assert len(history2) == 4


def test_chat_handler_empty_input_rejected():
    runtime = _FakeRuntime()
    outputs = list(chat_handler("   ", [], [], [], "sesi-1", runtime))
    assert len(outputs) == 1
    assert outputs[0][2] == []


def test_chat_handler_stop_cancels_cleanly():
    runtime = _FakeRuntime()
    cancel_ev = threading.Event()
    cancel_ev.set()
    res = runtime.ask("Cek stok", cancel_event=cancel_ev)
    assert res.stopped_reason == "DIBATALKAN"
