"""Isolasi tes dari pengaturan mesin: berkas .env dan variabel environment tidak boleh memengaruhi hasil.

Tes yang memang menguji pengaturan tertentu mengisinya sendiri lewat monkeypatch.
"""

from __future__ import annotations

import sys
from pathlib import Path

import dotenv
import dotenv.main
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import agent_runtime  # noqa: E402
import llm_client  # noqa: E402

VARIABEL_PENGATURAN = (
    "GEMINI_API_KEY",  # tanpa kunci asli, tes tidak mungkin memanggil Gemini sungguhan
    "GEMINI_MODEL",
    "GEMINI_STREAM",
    "GEMINI_TOP_P",
    "GEMINI_BATAS_CHUNK_PERTAMA_DETIK",
    "GEMINI_THINKING_LEVEL",
    "GEMINI_THINKING_BUDGET",
    "SWA_MODE",
)


def _tanpa_dotenv(*_args, **_kwargs) -> bool:
    return False


@pytest.fixture(autouse=True)
def lingkungan_bersih(monkeypatch):
    for nama in VARIABEL_PENGATURAN:
        monkeypatch.delenv(nama, raising=False)
    # modul yang sudah mengimpor nama load_dotenv harus ditambal di tempatnya masing-masing
    for modul in (dotenv, dotenv.main, llm_client, agent_runtime):
        monkeypatch.setattr(modul, "load_dotenv", _tanpa_dotenv)
