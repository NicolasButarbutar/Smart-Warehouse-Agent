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


# --- Streaming ---------------------------------------------------------------

def _chunk(*bagian, selesai=None):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=list(bagian)) if bagian else None,
        finish_reason=selesai)])


def _klien_stream(*percobaan):
    """Klien yang `generate_content_stream`-nya mengembalikan satu daftar chunk per percobaan."""
    klien = GeminiClient(api_key="kunci-uji")
    antrean = list(percobaan)
    klien.dipanggil = 0

    def stream(**_kw):
        klien.dipanggil += 1
        daftar = antrean.pop(0) if len(antrean) > 1 else antrean[0]
        return iter(daftar)

    klien._client.models.generate_content_stream = stream
    return klien


def test_stream_meneruskan_delta_dan_menggabung_teks_bersebelahan():
    from google.genai.types import FinishReason

    klien = _klien_stream([
        _chunk(types.Part(text="Menimbang ", thought=True)),
        _chunk(types.Part(text="dulu.", thought=True), types.Part(text="Halo ")),
        _chunk(types.Part(text="dunia.")),
        _chunk(selesai=FinishReason.STOP),  # chunk penutup tanpa isi
    ])
    delta = []
    hasil = klien.generate([], [], "sistem", on_delta=delta.append)
    assert delta == ["Halo ", "dunia."]  # ringkasan penalaran tidak masuk ke delta
    assert hasil.text == "Halo dunia." and hasil.thought == "Menimbang dulu."
    assert [(p.text, bool(p.thought)) for p in hasil.raw_content.parts] == [("Menimbang dulu.", True), ("Halo dunia.", False)]


def test_stream_function_call_diurai_dan_teks_pendamping_tetap_dialirkan():
    klien = _klien_stream([
        _chunk(types.Part(text="Saya cari dokumen. ")),
        _chunk(types.Part(function_call=types.FunctionCall(name="cari_dokumen", args={"kueri": "suhu"}))),
    ])
    delta = []
    hasil = klien.generate([], [types.Tool(function_declarations=[agent_core.CARI_DOKUMEN_DECLARATION])],
                           "sistem", on_delta=delta.append)
    assert [(c.name, c.args) for c in hasil.tool_calls] == [("cari_dokumen", {"kueri": "suhu"})]
    assert delta == ["Saya cari dokumen. "] and hasil.text == "Saya cari dokumen."
    assert any(p.function_call for p in hasil.raw_content.parts)


def test_stream_tidak_menggabung_bagian_bertanda_tangan_pemikiran():
    klien = _klien_stream([
        _chunk(types.Part(text="A", thought_signature=b"tanda")),
        _chunk(types.Part(text="B")),
        _chunk(types.Part(text="C")),
    ])
    hasil = klien.generate([], [], "sistem", on_delta=lambda _t: None)
    bagian = hasil.raw_content.parts
    assert [p.text for p in bagian] == ["A", "BC"]
    assert bagian[0].thought_signature == b"tanda" and bagian[1].thought_signature is None


def test_stream_panggilan_bocor_diulang_dan_memanggil_on_reset():
    bocor = [_chunk(types.Part(text="Saya buat jadwal. responsive_call:default_api:buat_jadwal_shift{}"))]
    baik = [_chunk(types.Part(function_call=types.FunctionCall(name="cari_dokumen", args={"kueri": "x"})))]
    klien = _klien_stream(bocor, baik)
    peristiwa = []
    hasil = klien.generate(
        [], [types.Tool(function_declarations=[agent_core.CARI_DOKUMEN_DECLARATION])], "sistem",
        on_delta=lambda t: peristiwa.append(("delta", t)), on_reset=lambda: peristiwa.append(("reset", None)),
    )
    assert klien.dipanggil == 2
    assert [c.name for c in hasil.tool_calls] == ["cari_dokumen"]
    assert [j for j, _ in peristiwa] == ["delta", "reset"]


def test_stream_berhenti_saat_diminta_dan_melempar_dibatalkan():
    import pytest as _pytest
    from llm_client import GenerasiDibatalkan

    ditutup = []

    def aliran():
        try:
            for teks in ("satu ", "dua ", "tiga "):
                yield _chunk(types.Part(text=teks))
        finally:
            ditutup.append(True)

    klien = GeminiClient(api_key="kunci-uji")
    klien._client.models.generate_content_stream = lambda **_kw: aliran()
    diterima = []
    with _pytest.raises(GenerasiDibatalkan):
        klien.generate([], [], "sistem", on_delta=diterima.append,
                       should_stop=lambda: len(diterima) >= 1)
    assert diterima == ["satu "] and ditutup == [True]


def test_stream_tanpa_isi_menghasilkan_respons_kosong_tanpa_galat():
    klien = _klien_stream([_chunk()])
    hasil = klien.generate([], [], "sistem", on_delta=lambda _t: None)
    assert hasil.text is None and hasil.tool_calls == [] and hasil.raw_content is None


def test_tanpa_on_delta_tetap_memakai_generate_content_biasa():
    klien, terkirim = _klien_tiruan([{"text": "ok"}])
    klien._client.models.generate_content_stream = lambda **_kw: (_ for _ in ()).throw(AssertionError("stream"))
    assert _panggil(klien).text == "ok" and "path" in terkirim


def test_fakellm_meniru_streaming_dan_menghormati_pembatalan():
    import pytest as _pytest
    from llm_client import FakeLLM, GenerasiDibatalkan, LLMResponse

    delta = []
    FakeLLM([LLMResponse(text="satu dua tiga")]).generate([], [], "s", on_delta=delta.append)
    assert "".join(delta) == "satu dua tiga" and len(delta) == 3

    diterima = []
    with _pytest.raises(GenerasiDibatalkan):
        FakeLLM([LLMResponse(text="satu dua tiga")]).generate(
            [], [], "s", on_delta=diterima.append, should_stop=lambda: len(diterima) >= 2)
    assert diterima == ["satu ", "dua "]
