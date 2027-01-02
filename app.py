"""Titik masuk utama antarmuka web Smart Warehouse Agent (Gradio)."""

from __future__ import annotations

import argparse
import atexit
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from agent_runtime import AgentRuntime
from llm_client import pasang_log_terminal
from observabilitas import JejakLog
from ui.app_builder import APP_CSS, APP_JS, build_blocks
from ui.tema import buat_tema


def main() -> int:
    parser = argparse.ArgumentParser(description="Smart Warehouse Agent Web UI")
    parser.add_argument("--port", type=int, default=int(os.getenv("SWA_PORT", "7860")))
    parser.add_argument("--demo", action="store_true", help="Paksa mode demo tanpa Gemini")
    parser.add_argument("--share", action="store_true", help="Aktifkan tautan publik Gradio")
    args = parser.parse_args()
    pasang_log_terminal()

    runtime = AgentRuntime(mode="demo" if args.demo else None, jejak_log=JejakLog())
    runtime.start(tunggu=False)
    atexit.register(runtime.shutdown)

    demo = build_blocks(runtime)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Menjalankan Smart Warehouse Agent di {url} (mode={'demo' if args.demo else 'auto'})", flush=True)
    try:
        demo.launch(
            server_name="127.0.0.1",
            server_port=args.port,
            share=bool(args.share),
            theme=buat_tema(),
            css=APP_CSS,
            js=APP_JS,
        )
    except KeyboardInterrupt:
        pass
    finally:
        runtime.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
