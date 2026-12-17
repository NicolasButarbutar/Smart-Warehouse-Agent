"""Titik masuk utama antarmuka web Smart Warehouse Agent (Gradio)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from ui.app_builder import APP_CSS, APP_JS, DemoRuntime, build_blocks


def main() -> int:
    parser = argparse.ArgumentParser(description="Smart Warehouse Agent Web UI")
    parser.add_argument("--port", type=int, default=int(os.getenv("SWA_PORT", "7860")))
    parser.add_argument("--demo", action="store_true", help="Paksa mode demo tanpa Gemini")
    parser.add_argument("--share", action="store_true", help="Aktifkan tautan publik Gradio")
    args = parser.parse_args()

    runtime = DemoRuntime()
    demo = build_blocks(runtime)
    url = f"http://127.0.0.1:{args.port}"
    print(f"Menjalankan Smart Warehouse Agent di {url} (mode={runtime.mode})")
    demo.launch(
        server_name="127.0.0.1",
        server_port=args.port,
        share=bool(args.share),
        css=APP_CSS,
        js=APP_JS,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
