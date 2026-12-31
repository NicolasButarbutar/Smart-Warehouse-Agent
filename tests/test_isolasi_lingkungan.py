"""Memastikan tes tidak terpengaruh .env maupun environment mesin."""

from __future__ import annotations

import os

import agent_runtime
import llm_client
from conftest import VARIABEL_PENGATURAN


def test_variabel_pengaturan_mesin_tidak_terlihat_dan_env_tidak_dibaca():
    assert [n for n in VARIABEL_PENGATURAN if n in os.environ] == []
    for modul in (llm_client, agent_runtime):
        assert modul.load_dotenv() is False
    assert [n for n in VARIABEL_PENGATURAN if n in os.environ] == []


def test_klien_memakai_bawaan_aplikasi_saat_tidak_diatur():
    klien = llm_client.GeminiClient(api_key="kunci-uji")
    assert klien.model == llm_client.DEFAULT_MODEL
    assert klien.mode_stream == "auto" and klien.batas_chunk_pertama == llm_client.BATAS_CHUNK_PERTAMA_DETIK
    assert klien.berpikir.thinking_level.value == llm_client.TINGKAT_BERPIKIR_BAWAAN.upper()
