"""Stream dengan cadangan tanpa stream: tiruan penuh, tanpa jaringan."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from google.genai import types  # noqa: E402

import llm_client  # noqa: E402
from llm_client import GeminiClient, GenerasiDibatalkan  # noqa: E402


@pytest.fixture(autouse=True)
def _env_bersih(monkeypatch):
    monkeypatch.setattr(llm_client, "load_dotenv", lambda *a, **k: None)
    for nama in ("GEMINI_STREAM", "GEMINI_BATAS_CHUNK_PERTAMA_DETIK", "GEMINI_MODEL"):
        monkeypatch.delenv(nama, raising=False)


def _respons(*bagian):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=list(bagian)))])


def _klien(*, stream, biasa=None, batas=0.3):
    klien = GeminiClient(api_key="kunci-uji")
    klien.batas_chunk_pertama = batas
    klien._tidur = lambda s: None
    klien._tidur_kata = lambda s: None
    klien.panggilan = {"stream": [], "biasa": []}

    def aliran(**kw):
        klien.panggilan["stream"].append(kw)
        return stream()

    def utuh(**kw):
        klien.panggilan["biasa"].append(kw)
        return biasa() if biasa else _respons(types.Part(text="Satu dua tiga."))

    klien._client.models.generate_content_stream = aliran
    klien._client.models.generate_content = utuh
    return klien


def _isi():
    return [types.Content(role="user", parts=[types.Part.from_text(text="halo")])]


@pytest.fixture
def lepas():
    """Membebaskan stream tiruan yang sengaja macet setelah tes selesai."""
    peristiwa = threading.Event()
    yield peristiwa
    peristiwa.set()


def _macet(lepas):
    def stream():
        lepas.wait(10)
        yield _respons(types.Part(text="terlambat"))
    return stream


def test_chunk_pertama_lambat_memakai_cadangan_dan_teks_dialirkan_per_kata(lepas, caplog):
    klien = _klien(stream=_macet(lepas))
    delta = []
    with caplog.at_level("INFO", logger="gudang.llm"):
        hasil = klien.generate(_isi(), [], "sistem", on_delta=delta.append)
    assert delta == ["Satu ", "dua ", "tiga."]
    assert hasil.text == "Satu dua tiga." and hasil.jalur == "cadangan"
    assert klien.jumlah_cadangan == 1
    assert len(klien.panggilan["stream"]) == 1 and len(klien.panggilan["biasa"]) == 1
    kirim_stream, kirim_biasa = klien.panggilan["stream"][0], klien.panggilan["biasa"][0]
    assert kirim_stream["contents"] == kirim_biasa["contents"] and kirim_stream["config"] is kirim_biasa["config"]
    baris = [r.getMessage() for r in caplog.records if r.getMessage().startswith("llm model=")]
    assert "cara=stream" in baris[0] and "hasil=lambat_dialihkan" in baris[0]
    assert "cara=biasa" in baris[1] and "hasil=berhasil" in baris[1]


def test_cadangan_mempertahankan_panggilan_alat_dan_tanda_tangan(lepas):
    panggil = types.Part(function_call=types.FunctionCall(name="cek_stok", args={"sku": "SKU-M003"}),
                         thought_signature=b"ttd")
    klien = _klien(stream=_macet(lepas), biasa=lambda: _respons(panggil))
    delta = []
    hasil = klien.generate(_isi(), [], "sistem", on_delta=delta.append)
    assert [(c.name, c.args) for c in hasil.tool_calls] == [("cek_stok", {"sku": "SKU-M003"})]
    assert hasil.raw_content.parts[0].thought_signature == b"ttd"
    assert delta == [] and hasil.jalur == "cadangan"


def test_stream_cepat_tidak_memakai_cadangan():
    klien = _klien(stream=lambda: iter([_respons(types.Part(text="Halo ")), _respons(types.Part(text="dunia."))]))
    delta = []
    hasil = klien.generate(_isi(), [], "sistem", on_delta=delta.append)
    assert delta == ["Halo ", "dunia."] and hasil.text == "Halo dunia." and hasil.jalur == "stream"
    assert klien.panggilan["biasa"] == [] and klien.jumlah_cadangan == 0


def test_stream_yang_sudah_mengalir_melewati_batas_tidak_dipotong():
    def pelan():
        yield _respons(types.Part(text="a "))
        for teks in ("b ", "c."):
            time.sleep(0.3)  # tiap jeda dan totalnya melebihi batas chunk pertama (0,2 dtk)
            yield _respons(types.Part(text=teks))

    klien = _klien(stream=pelan, batas=0.2)
    delta = []
    hasil = klien.generate(_isi(), [], "sistem", on_delta=delta.append)
    assert delta == ["a ", "b ", "c."] and hasil.jalur == "stream"
    assert klien.panggilan["biasa"] == []


def test_stop_saat_menunggu_chunk_pertama_membatalkan_tanpa_cadangan(lepas):
    klien = _klien(stream=_macet(lepas), batas=5.0)
    stop = threading.Event()
    threading.Timer(0.2, stop.set).start()
    mulai = time.perf_counter()
    with pytest.raises(GenerasiDibatalkan):
        klien.generate(_isi(), [], "sistem", on_delta=lambda t: None, should_stop=stop.is_set)
    assert time.perf_counter() - mulai < 2.0
    assert klien.panggilan["biasa"] == [] and klien.jumlah_cadangan == 0


def test_stop_saat_menunggu_jalur_cadangan_juga_ditanggapi(lepas):
    stop = threading.Event()

    def biasa_macet():
        stop.set()
        lepas.wait(10)
        return _respons(types.Part(text="terlambat"))

    klien = _klien(stream=_macet(lepas), biasa=biasa_macet)
    delta = []
    mulai = time.perf_counter()
    with pytest.raises(GenerasiDibatalkan):
        klien.generate(_isi(), [], "sistem", on_delta=delta.append, should_stop=stop.is_set)
    assert time.perf_counter() - mulai < 3.0 and delta == []


def test_mode_off_tanpa_stream_tetapi_tetap_per_kata(monkeypatch):
    monkeypatch.setenv("GEMINI_STREAM", "off")
    klien = _klien(stream=lambda: pytest.fail("stream tidak boleh dipanggil"))
    delta = []
    hasil = klien.generate(_isi(), [], "sistem", on_delta=delta.append)
    assert delta == ["Satu ", "dua ", "tiga."] and hasil.jalur is None
    assert klien.panggilan["stream"] == [] and klien.jumlah_cadangan == 0


def test_mode_on_menunggu_stream_walau_melewati_batas(monkeypatch):
    monkeypatch.setenv("GEMINI_STREAM", "ON")

    def lambat():
        time.sleep(0.4)
        yield _respons(types.Part(text="Akhirnya."))

    klien = _klien(stream=lambat, batas=0.1)
    delta = []
    hasil = klien.generate(_isi(), [], "sistem", on_delta=delta.append)
    assert delta == ["Akhirnya."] and hasil.jalur == "stream" and klien.panggilan["biasa"] == []


def test_galat_sebelum_chunk_pertama_tetap_diulang_lewat_stream():
    urutan = [ConnectionError("putus"), None]

    def stream():
        galat = urutan.pop(0)
        if galat:
            raise galat
        return iter([_respons(types.Part(text="Pulih."))])

    klien = _klien(stream=stream)
    hasil = klien.generate(_isi(), [], "sistem", on_delta=lambda t: None)
    assert hasil.text == "Pulih." and hasil.jalur == "stream" and len(klien.panggilan["stream"]) == 2


@pytest.mark.parametrize("env,mode,batas", [
    ({}, "auto", 20.0),
    ({"GEMINI_STREAM": "off", "GEMINI_BATAS_CHUNK_PERTAMA_DETIK": "7.5"}, "off", 7.5),
    ({"GEMINI_STREAM": "kadang", "GEMINI_BATAS_CHUNK_PERTAMA_DETIK": "lama"}, "auto", 20.0),
    ({"GEMINI_BATAS_CHUNK_PERTAMA_DETIK": "-1"}, "auto", 20.0),
    ({"GEMINI_BATAS_CHUNK_PERTAMA_DETIK": "0"}, "auto", 20.0),
])
def test_pengaturan_lewat_env(monkeypatch, env, mode, batas):
    for nama, nilai in env.items():
        monkeypatch.setenv(nama, nilai)
    klien = GeminiClient(api_key="kunci-uji")
    assert (klien.mode_stream, klien.batas_chunk_pertama) == (mode, batas)


def test_kasus_terburuk_dengan_cadangan_masih_di_bawah_batas_giliran():
    import agent_runtime

    terburuk = (llm_client.BATAS_CHUNK_PERTAMA_DETIK
                + llm_client.BATAS_WAKTU_PERMINTAAN_DETIK * (1 + llm_client.BATAS_ULANG_TIMEOUT)
                + llm_client.JEDA_ULANG_JARINGAN[0])
    assert terburuk < agent_runtime.BATAS_GILIRAN_DETIK
