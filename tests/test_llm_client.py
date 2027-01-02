"""Pengujian GeminiClient: permintaan disusun SDK asli, hanya lapisan HTTP yang ditiru."""

import json
import re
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


# --- Retry galat jaringan dan klasifikasi galat ---------------------------------------

import socket  # noqa: E402

import pytest  # noqa: E402
from google.genai import errors as genai_errors  # noqa: E402

import llm_client  # noqa: E402
from llm_client import GenerasiDibatalkan, galat_sementara, klasifikasikan_galat  # noqa: E402


class ReadError(Exception):
    """Meniru httpx.ReadError (dikenali dari nama kelasnya)."""


class RemoteProtocolError(Exception):
    pass


def _api(kode: int, status: str = "ERR", pesan: str = "pesan"):
    kelas = genai_errors.ClientError if kode < 500 else genai_errors.ServerError
    return kelas(kode, {"error": {"code": kode, "message": pesan, "status": status}})


def _balasan(teks: str = "ok"):
    return types.GenerateContentResponse(candidates=[types.Candidate(
        content=types.Content(role="model", parts=[types.Part(text=teks)]))])


def _klien_gagal(*urutan):
    """generate_content yang melempar/mengembalikan sesuai urutan; mencatat jeda tidur dan jumlah panggilan."""
    klien = GeminiClient(api_key="kunci-uji")
    klien.jeda, klien.dipanggil = [], 0
    antrean = list(urutan)

    def generate_content(**_kw):
        klien.dipanggil += 1
        langkah = antrean.pop(0)
        if isinstance(langkah, BaseException):
            raise langkah
        return langkah

    klien._client.models.generate_content = generate_content
    klien._tidur = klien.jeda.append
    return klien


@pytest.mark.parametrize("galat,kode", [
    (_api(429, "RESOURCE_EXHAUSTED"), "KUOTA_HABIS"),
    (_api(403, "PERMISSION_DENIED"), "KUNCI_API_TIDAK_VALID"),
    (_api(401, "UNAUTHENTICATED"), "KUNCI_API_TIDAK_VALID"),
    (_api(400, "INVALID_ARGUMENT", "API key not valid. Please pass a valid API key."), "KUNCI_API_TIDAK_VALID"),
    (_api(404, "NOT_FOUND"), "MODEL_TIDAK_TERSEDIA"),
    (_api(503, "UNAVAILABLE"), "LAYANAN_SIBUK"),
    (_api(500, "INTERNAL"), "LAYANAN_SIBUK"),
    (ReadError("An established connection was aborted"), "KONEKSI_BERMASALAH"),
    (RemoteProtocolError("server menutup koneksi"), "KONEKSI_BERMASALAH"),
    (ConnectionResetError(), "KONEKSI_BERMASALAH"),
    (TimeoutError(), "KONEKSI_BERMASALAH"),
    (socket.gaierror(11001, "getaddrinfo failed"), "KONEKSI_BERMASALAH"),
    (_api(400, "INVALID_ARGUMENT", "permintaan salah"), "GALAT_LAIN"),
    (RuntimeError("tidak dikenal"), "GALAT_LAIN"),
])
def test_klasifikasikan_galat(galat, kode):
    assert klasifikasikan_galat(galat) == kode


def test_klasifikasi_menembus_galat_yang_dibungkus():
    try:
        try:
            raise ReadError("putus")
        except ReadError as asli:
            raise RuntimeError("Gagal memanggil model") from asli
    except RuntimeError as dibungkus:
        assert klasifikasikan_galat(dibungkus) == "KONEKSI_BERMASALAH" and galat_sementara(dibungkus)


@pytest.mark.parametrize("galat,diulang", [
    (ReadError(), True), (RemoteProtocolError(), True), (ConnectionError(), True), (TimeoutError(), True),
    (_api(503, "UNAVAILABLE"), True), (_api(504, "DEADLINE_EXCEEDED"), True),
    (_api(429, "RESOURCE_EXHAUSTED"), False), (_api(401), False), (_api(403), False), (_api(404), False),
    (_api(500), False), (RuntimeError("x"), False),
])
def test_galat_sementara_hanya_jaringan_timeout_dan_503(galat, diulang):
    assert galat_sementara(galat) is diulang


def test_galat_jaringan_diulang_dengan_jeda_2_lalu_5_detik_lalu_berhasil():
    klien = _klien_gagal(ReadError("putus"), RemoteProtocolError("putus"), _balasan("berhasil"))
    assert _panggil(klien).text == "berhasil"
    assert klien.dipanggil == 3 and klien.jeda == [2.0, 5.0]


def test_menyerah_setelah_dua_kali_ulang_dan_melempar_galat_aslinya():
    klien = _klien_gagal(ReadError("a"), ReadError("b"), ReadError("c"), _balasan())
    with pytest.raises(ReadError, match="c"):
        _panggil(klien)
    assert klien.dipanggil == 3 and klien.jeda == [2.0, 5.0]


def test_503_diulang_tetapi_429_tidak_pernah_diulang():
    klien = _klien_gagal(_api(503, "UNAVAILABLE"), _balasan("pulih"))
    assert _panggil(klien).text == "pulih" and klien.jeda == [2.0]

    kuota = _klien_gagal(_api(429, "RESOURCE_EXHAUSTED"), _balasan())
    with pytest.raises(genai_errors.ClientError):
        _panggil(kuota)
    assert kuota.dipanggil == 1 and kuota.jeda == []


@pytest.mark.parametrize("kode", [400, 401, 403, 404, 500])
def test_galat_lain_langsung_dilempar_tanpa_ulang(kode):
    klien = _klien_gagal(_api(kode), _balasan())
    with pytest.raises(genai_errors.APIError):
        _panggil(klien)
    assert klien.dipanggil == 1 and klien.jeda == []


def test_stream_putus_setelah_delta_memanggil_on_reset_sebelum_mengulang():
    klien = GeminiClient(api_key="kunci-uji")
    klien.jeda, urutan = [], []
    klien._tidur = klien.jeda.append
    percobaan = {"n": 0}

    def stream(**_kw):
        percobaan["n"] += 1
        if percobaan["n"] == 1:
            def putus():
                yield _chunk(types.Part(text="Draf "))
                raise ReadError("koneksi putus di tengah stream")
            return putus()
        return iter([_chunk(types.Part(text="Final."))])

    klien._client.models.generate_content_stream = stream
    hasil = klien.generate([], [], "sistem", on_delta=lambda t: urutan.append(("delta", t)),
                           on_reset=lambda: urutan.append(("reset", None)))
    assert urutan == [("delta", "Draf "), ("reset", None), ("delta", "Final.")]
    assert hasil.text == "Final." and klien.jeda == [2.0]


def test_stream_gagal_sebelum_ada_delta_tidak_memanggil_on_reset():
    klien = GeminiClient(api_key="kunci-uji")
    klien.jeda, urutan = [], []
    klien._tidur = klien.jeda.append
    percobaan = {"n": 0}

    def stream(**_kw):
        percobaan["n"] += 1
        if percobaan["n"] == 1:
            raise ConnectionError("gagal tersambung")
        return iter([_chunk(types.Part(text="Halo."))])

    klien._client.models.generate_content_stream = stream
    hasil = klien.generate([], [], "sistem", on_delta=lambda t: urutan.append(t),
                           on_reset=lambda: urutan.append("RESET"))
    assert urutan == ["Halo."] and hasil.text == "Halo."


def test_pembatalan_saat_menunggu_jeda_ulang_melempar_dibatalkan():
    klien = _klien_gagal(ReadError("putus"), _balasan())
    with pytest.raises(GenerasiDibatalkan):
        klien.generate([], [], "sistem", should_stop=lambda: len(klien.jeda) >= 1)
    assert klien.dipanggil == 1


def test_konstanta_retry_sesuai_spesifikasi():
    assert llm_client.BATAS_ULANG_JARINGAN == 2 and llm_client.JEDA_ULANG_JARINGAN == (2.0, 5.0)


# --- Batas waktu per permintaan --------------------------------------------------------------

class ReadTimeout(Exception):
    """Meniru httpx.ReadTimeout (dikenali dari nama kelasnya)."""


class ConnectTimeout(Exception):
    pass


def test_klien_memasang_batas_waktu_120_detik_lewat_httpoptions_resmi():
    klien = GeminiClient(api_key="kunci-uji")
    assert llm_client.BATAS_WAKTU_PERMINTAAN_DETIK == 120.0 and klien.batas_waktu_detik == 120.0
    assert klien._client._api_client._http_options.timeout == 120000  # satuan milidetik
    assert GeminiClient(api_key="kunci-uji", batas_waktu_detik=12.5)._client._api_client._http_options.timeout == 12500


@pytest.mark.parametrize("galat", [ReadTimeout("read"), ConnectTimeout("connect"), TimeoutError()])
def test_timeout_diklasifikasikan_koneksi_bermasalah_dan_dikenali_sebagai_timeout(galat):
    assert klasifikasikan_galat(galat) == "KONEKSI_BERMASALAH"
    assert llm_client.galat_timeout(galat) is True and galat_sementara(galat) is True


@pytest.mark.parametrize("galat", [ReadError("putus"), RemoteProtocolError("x"), _api(503, "UNAVAILABLE"), RuntimeError("x")])
def test_galat_selain_timeout_tidak_dianggap_timeout(galat):
    assert llm_client.galat_timeout(galat) is False


def test_timeout_dibungkus_tetap_dikenali():
    try:
        try:
            raise ReadTimeout("lambat")
        except ReadTimeout as asli:
            raise RuntimeError("gagal") from asli
    except RuntimeError as dibungkus:
        assert llm_client.galat_timeout(dibungkus) is True


def test_timeout_diulang_hanya_sekali_lalu_menyerah():
    klien = _klien_gagal(ReadTimeout("t1"), ReadTimeout("t2"), _balasan("tidak tercapai"))
    with pytest.raises(ReadTimeout, match="t2"):
        _panggil(klien)
    assert klien.dipanggil == 2 and klien.jeda == [2.0]   # satu ulang saja, bukan dua


def test_timeout_sekali_lalu_berhasil():
    klien = _klien_gagal(ReadTimeout("t1"), _balasan("pulih"))
    assert _panggil(klien).text == "pulih" and klien.dipanggil == 2 and klien.jeda == [2.0]


def test_galat_jaringan_lain_tetap_diulang_dua_kali_walau_sudah_ada_timeout():
    klien = _klien_gagal(ReadTimeout("t1"), ReadError("putus"), _balasan("pulih"))
    assert _panggil(klien).text == "pulih" and klien.dipanggil == 3 and klien.jeda == [2.0, 5.0]
    klien2 = _klien_gagal(ReadError("a"), ReadError("b"), ReadError("c"), _balasan())
    with pytest.raises(ReadError, match="c"):
        _panggil(klien2)
    assert klien2.dipanggil == 3  # batas dua kali ulang untuk galat jaringan biasa tidak berubah


def test_timeout_saat_stream_membuang_draf_lalu_mengulang_sekali():
    klien = GeminiClient(api_key="kunci-uji")
    klien.jeda, urutan = [], []
    klien._tidur = klien.jeda.append
    percobaan = {"n": 0}

    def stream(**_kw):
        percobaan["n"] += 1
        if percobaan["n"] == 1:
            def macet():
                yield _chunk(types.Part(text="Draf "))
                raise ReadTimeout("tidak ada data sampai batas waktu")
            return macet()
        return iter([_chunk(types.Part(text="Final."))])

    klien._client.models.generate_content_stream = stream
    hasil = klien.generate([], [], "sistem", on_delta=lambda t: urutan.append(t), on_reset=lambda: urutan.append("RESET"))
    assert urutan == ["Draf ", "RESET", "Final."] and hasil.text == "Final."


def test_kasus_terburuk_satu_panggilan_timeout_sekitar_empat_menit_di_bawah_batas_giliran():
    import agent_runtime

    terburuk = llm_client.BATAS_WAKTU_PERMINTAAN_DETIK * (1 + llm_client.BATAS_ULANG_TIMEOUT) + llm_client.JEDA_ULANG_JARINGAN[0]
    assert 240 <= terburuk < 245 and terburuk < agent_runtime.BATAS_GILIRAN_DETIK


# --- tingkat berpikir ------------------------------------------------------


def _bersihkan_env_berpikir(monkeypatch):
    monkeypatch.setattr(llm_client, "load_dotenv", lambda *a, **k: None)
    for nama in ("GEMINI_THINKING_LEVEL", "GEMINI_THINKING_BUDGET", "GEMINI_MODEL"):
        monkeypatch.delenv(nama, raising=False)


def test_bawaan_berpikir_singkat_dan_ringkasan_tetap_diminta(monkeypatch):
    _bersihkan_env_berpikir(monkeypatch)
    klien = GeminiClient(api_key="kunci-uji")
    terkirim = []

    def panggil(**kw):
        terkirim.append(kw["config"].thinking_config)
        return _balasan("ok")

    klien._client.models.generate_content = panggil
    klien.generate([], [], "sistem")
    assert terkirim[0].thinking_level == types.ThinkingLevel.LOW
    assert terkirim[0].thinking_budget is None and terkirim[0].include_thoughts is True


@pytest.mark.parametrize("env,tingkat,anggaran", [
    ({"GEMINI_THINKING_LEVEL": "Medium"}, "MEDIUM", None),
    ({"GEMINI_THINKING_LEVEL": "minimal"}, "MINIMAL", None),
    ({"GEMINI_THINKING_BUDGET": "256"}, None, 256),
    ({"GEMINI_THINKING_BUDGET": "0"}, None, 0),
    ({"GEMINI_THINKING_LEVEL": "high", "GEMINI_THINKING_BUDGET": "256"}, "HIGH", None),
    ({"GEMINI_THINKING_LEVEL": "cepat"}, "LOW", None),
    ({"GEMINI_THINKING_BUDGET": "banyak"}, "LOW", None),
    ({"GEMINI_THINKING_BUDGET": "-5"}, "LOW", None),
])
def test_berpikir_diatur_lewat_env_tanpa_mengirim_keduanya(monkeypatch, env, tingkat, anggaran):
    _bersihkan_env_berpikir(monkeypatch)
    for nama, nilai in env.items():
        monkeypatch.setenv(nama, nilai)
    cfg = llm_client.konfigurasi_berpikir("gemini-3.5-flash")
    assert (cfg.thinking_level.value if cfg.thinking_level else None) == tingkat
    assert cfg.thinking_budget == anggaran and cfg.include_thoughts is True


def test_model_gemini_2_memakai_anggaran_bukan_tingkat(monkeypatch):
    _bersihkan_env_berpikir(monkeypatch)
    cfg = GeminiClient(api_key="kunci-uji", model="gemini-2.5-flash").berpikir
    assert cfg.thinking_budget == 512 and cfg.thinking_level is None


# --- parameter decoding ----------------------------------------------------


def _config_terkirim(klien):
    """Config yang benar-benar diteruskan ke generate_content pada satu panggilan."""
    terkirim = []

    def panggil(**kw):
        terkirim.append(kw["config"])
        return _balasan("ok")

    klien._client.models.generate_content = panggil
    klien.generate([], [], "sistem")
    return terkirim[0]


def test_top_p_bawaan_095_dan_temperature_tetap_nol():
    cfg = _config_terkirim(GeminiClient(api_key="kunci-uji"))
    assert cfg.top_p == 0.95 == llm_client.TOP_P_BAWAAN
    assert cfg.temperature == 0.0


@pytest.mark.parametrize("env,diharapkan", [
    ("0.5", 0.5), (" 1 ", 1.0), ("0", 0.0),
    ("", 0.95), ("tinggi", 0.95), ("1.5", 0.95), ("-0.1", 0.95), ("nan", 0.95),
])
def test_top_p_dari_env_dan_nilai_tidak_sah_kembali_ke_bawaan(monkeypatch, env, diharapkan):
    monkeypatch.setenv("GEMINI_TOP_P", env)
    klien = GeminiClient(api_key="kunci-uji")
    assert klien.top_p == diharapkan
    assert _config_terkirim(klien).top_p == diharapkan


def test_top_p_ikut_terkirim_pada_percobaan_ulang_panggilan_bocor(monkeypatch):
    monkeypatch.setenv("GEMINI_TOP_P", "0.8")
    klien, panggilan = _klien_berurutan(BOCOR, BAIK)
    _panggil(klien)
    konfig = [p["generationConfig"] for p in panggilan]
    assert [k["topP"] for k in konfig] == [0.8, 0.8]
    assert [k["temperature"] for k in konfig] == [0.0, llm_client.SUHU_ULANG]


# --- log durasi permintaan -------------------------------------------------


def test_tiap_permintaan_dicatat_satu_baris_termasuk_percobaan_ulang(caplog):
    klien = _klien_gagal(_api(503, "UNAVAILABLE"), _balasan("pulih"))
    with caplog.at_level("INFO", logger="gudang.llm"):
        klien.generate([], [], "sistem")
    baris = [r.getMessage() for r in caplog.records if r.getMessage().startswith("llm model=")]
    assert len(baris) == 2
    assert "cara=biasa" in baris[0] and "hasil=galat:ServerError:503" in baris[0]
    assert "model=gemini-3.5-flash" in baris[1] and "chunk_pertama=-" in baris[1] and "hasil=berhasil" in baris[1]
    assert "total=" in baris[1] and "kunci-uji" not in " ".join(baris)


def test_log_stream_memuat_waktu_chunk_pertama(caplog):
    klien = _klien_stream([_chunk(types.Part(text="Halo."))])
    with caplog.at_level("INFO", logger="gudang.llm"):
        klien.generate([], [], "sistem", on_delta=lambda t: None)
    baris = [r.getMessage() for r in caplog.records if r.getMessage().startswith("llm model=")]
    assert len(baris) == 1 and "cara=stream" in baris[0] and "hasil=berhasil" in baris[0]
    assert re.search(r"chunk_pertama=\d+ms total=\d+ms", baris[0])


def test_log_terminal_dipasang_sekali_dengan_awalan_swa(capsys):
    lama = (list(llm_client.log.handlers), llm_client.log.level, llm_client.log.propagate)
    try:
        llm_client.log.handlers.clear()
        llm_client.pasang_log_terminal()
        llm_client.pasang_log_terminal()
        assert len(llm_client.log.handlers) == 1
        llm_client.log.info("llm model=uji")
        assert capsys.readouterr().err == "swa: llm model=uji\n"
    finally:
        llm_client.log.handlers[:] = lama[0]
        llm_client.log.setLevel(lama[1])
        llm_client.log.propagate = lama[2]


# --- pemakaian token dari usage_metadata ---------------------------------------------------------

PEMAKAIAN = {"promptTokenCount": 120, "candidatesTokenCount": 30, "thoughtsTokenCount": 45, "totalTokenCount": 195}


def test_token_dibaca_dari_usage_metadata_jalur_biasa():
    klien, _ = _klien_berurutan({"content": {"role": "model", "parts": [{"text": "ok"}]}})
    klien._client._api_client.request = lambda method, path, body, http_options=None: types.HttpResponse(
        headers={}, body=json.dumps({"candidates": [{"content": {"role": "model", "parts": [{"text": "ok"}]}}],
                                     "usageMetadata": PEMAKAIAN}))
    hasil = _panggil(klien)
    assert (hasil.token_masuk, hasil.token_keluar, hasil.token_berpikir) == (120, 30, 45)


def test_token_dijumlahkan_bila_panggilan_bocor_diulang():
    def balasan(isi):
        return {"candidates": [isi], "usageMetadata": PEMAKAIAN}

    klien = GeminiClient(api_key="kunci-uji")
    urutan = iter([balasan(BOCOR), balasan(BAIK)])
    klien._client._api_client.request = lambda method, path, body, http_options=None: types.HttpResponse(
        headers={}, body=json.dumps(next(urutan)))
    hasil = _panggil(klien)
    assert [c.name for c in hasil.tool_calls] == ["cari_dokumen"]
    assert (hasil.token_masuk, hasil.token_keluar, hasil.token_berpikir) == (240, 60, 90)


def test_token_kosong_bila_gemini_tidak_melaporkan_pemakaian():
    klien, _ = _klien_tiruan([{"text": "ok"}])
    hasil = _panggil(klien)
    assert (hasil.token_masuk, hasil.token_keluar, hasil.token_berpikir) == (None, None, None)


def test_token_dibaca_dari_chunk_terakhir_pada_jalur_stream():
    akhir = _chunk(types.Part(text="selesai."))
    akhir.usage_metadata = types.GenerateContentResponseUsageMetadata(
        prompt_token_count=200, candidates_token_count=40, thoughts_token_count=7)
    tengah = _chunk(types.Part(text="Halo "))
    tengah.usage_metadata = types.GenerateContentResponseUsageMetadata(prompt_token_count=200, candidates_token_count=5)
    klien = _klien_stream([tengah, akhir])
    hasil = klien.generate([], [], "sistem", on_delta=lambda _t: None)
    assert (hasil.token_masuk, hasil.token_keluar, hasil.token_berpikir) == (200, 40, 7)
    assert hasil.text == "Halo selesai." and hasil.jalur == "stream"


# --- keluaran JSON bersekema (juri evaluasi) -----------------------------------------------------------------

def test_generate_json_meminta_json_bersekema_tanpa_alat_dan_mengembalikan_teks_serta_token():
    klien = GeminiClient(api_key="kunci-uji")
    terkirim = []

    def request(method, path, body, http_options=None):
        terkirim.append(body)
        return types.HttpResponse(headers={}, body=json.dumps({
            "candidates": [{"content": {"role": "model", "parts": [{"text": "menimbang", "thought": True}, {"text": '{"a": 1}'}]}}],
            "usageMetadata": PEMAKAIAN}))

    klien._client._api_client.request = request
    skema = {"type": "object", "properties": {"a": {"type": "integer"}}, "required": ["a"]}
    teks, token = klien.generate_json("isi pesan", "instruksi juri", skema)
    assert teks == '{"a": 1}' and token == {"masuk": 120, "keluar": 30, "berpikir": 45}
    konfig = terkirim[0]["generationConfig"]
    assert konfig["responseMimeType"] == "application/json" and konfig["responseJsonSchema"] == skema
    assert konfig["temperature"] == 0.0 and konfig["topP"] == klien.top_p
    assert "tools" not in terkirim[0]
    assert konfig.get("thinkingConfig", {}).get("includeThoughts") in (None, False)   # ringkasan penalaran tidak diminta
    assert terkirim[0]["systemInstruction"]["parts"][0]["text"] == "instruksi juri"
    assert terkirim[0]["contents"][0]["parts"][0]["text"] == "isi pesan"
