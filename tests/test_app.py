"""Pengujian Gradio Blocks dan chat_handler tanpa meluncurkan server."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from ui.app_builder import DemoRuntime, build_blocks, chat_handler


def test_build_blocks_without_launch():
    runtime = DemoRuntime()
    demo = build_blocks(runtime)
    assert demo is not None
    assert demo.title == "Smart Warehouse Agent"


def test_chat_handler_streaming_and_history():
    runtime = DemoRuntime()
    outputs = list(chat_handler("Apa aturan suhu rantai dingin?", [], [], [], "sesi-1", runtime))
    assert len(outputs) >= 2
    last_chat, sumber_html, history, prior_chunks, *_ = outputs[-1]
    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert "SOP-03" in history[1]["content"]
    assert 'id="sumber-1"' in sumber_html
    assert len(prior_chunks) >= 1

    # Giliran kedua membawa history & prior_chunks
    outputs2 = list(chat_handler("Lalu bagaimana?", last_chat, history, prior_chunks, "sesi-1", runtime))
    _, _, history2, _, *_ = outputs2[-1]
    assert len(history2) == 4


def test_chat_handler_empty_input_rejected():
    runtime = DemoRuntime()
    outputs = list(chat_handler("   ", [], [], [], "sesi-1", runtime))
    assert len(outputs) == 1
    assert outputs[0][2] == []


def test_chat_handler_stop_cancels_cleanly():
    runtime = DemoRuntime()
    cancel_ev = threading.Event()
    cancel_ev.set()
    res = runtime.ask("Cek stok", cancel_event=cancel_ev)
    assert res.stopped_reason == "DIBATALKAN"
