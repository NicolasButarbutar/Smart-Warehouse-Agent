"""Pengujian GeminiClient: permintaan disusun SDK asli, hanya lapisan HTTP yang ditiru."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from google.genai import types  # noqa: E402

import agent_core  # noqa: E402
from llm_client import GeminiClient  # noqa: E402


def _klien_tiruan(parts):
    klien = GeminiClient(api_key="kunci-uji")
    terkirim = {}

    def request(method, path, body, http_options=None):
        terkirim.update(path=path, body=body)
        jawaban = {"candidates": [{"content": {"role": "model", "parts": parts}}]}
        return types.HttpResponse(headers={}, body=json.dumps(jawaban))

    klien._client._api_client.request = request
    return klien, terkirim


def _panggil(klien):
    alat = [types.Tool(function_declarations=[agent_core.CARI_DOKUMEN_DECLARATION])]
    isi = [types.Content(role="user", parts=[types.Part.from_text(text="halo")])]
    return klien.generate(isi, alat, "sistem")


def test_permintaan_mematikan_afc_dan_meminta_thought():
    klien, terkirim = _klien_tiruan([{"text": "ok"}])
    _panggil(klien)
    assert terkirim["path"] == "models/gemini-3.5-flash:generateContent"
    konfig = json.dumps(terkirim["body"])
    assert "includeThoughts" in konfig or "include_thoughts" in konfig
    assert "cari_dokumen" in konfig


def test_thought_dipisahkan_dari_jawaban():
    klien, _ = _klien_tiruan([{"text": "alasan", "thought": True}, {"text": "jawaban"}])
    hasil = _panggil(klien)
    assert (hasil.thought, hasil.text, hasil.tool_calls) == ("alasan", "jawaban", [])


def test_function_call_diurai():
    klien, _ = _klien_tiruan(
        [{"functionCall": {"name": "cari_dokumen", "args": {"kueri": "suhu"}}}])
    hasil = _panggil(klien)
    assert [(c.name, c.args) for c in hasil.tool_calls] == [("cari_dokumen", {"kueri": "suhu"})]
    assert hasil.text is None


# --- Panggilan alat yang bocor sebagai teks ----------------------------------

def _klien_berurutan(*balasan):
    klien = GeminiClient(api_key="kunci-uji")
    panggilan = []

    def request(method, path, body, http_options=None):
        panggilan.append(body)
        isi = balasan[min(len(panggilan), len(balasan)) - 1]
        return types.HttpResponse(headers={}, body=json.dumps({"candidates": [isi]}))

    klien._client._api_client.request = request
    return klien, panggilan


BOCOR = {"content": {"role": "model", "parts": [
    {"text": "Saya akan membuat jadwal. responsive_call:default_api:buat_jadwal_shift{n_hari:5}"}]}}
BAIK = {"content": {"role": "model", "parts": [
    {"functionCall": {"name": "cari_dokumen", "args": {"kueri": "suhu"}}}]}}


def test_panggilan_bocor_diulang_sampai_function_call_muncul():
    klien, panggilan = _klien_berurutan(BOCOR, BAIK)
    hasil = _panggil(klien)
    assert [c.name for c in hasil.tool_calls] == ["cari_dokumen"]
    assert len(panggilan) == 2


def test_panggilan_bocor_menyerah_setelah_batas_ulang():
    klien, panggilan = _klien_berurutan(BOCOR)
    hasil = _panggil(klien)
    assert hasil.tool_calls == [] and len(panggilan) == 3


def test_model_dari_env(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "model-uji")
    assert GeminiClient(api_key="kunci-uji").model == "model-uji"
    assert GeminiClient(api_key="kunci-uji", model="eksplisit").model == "eksplisit"
