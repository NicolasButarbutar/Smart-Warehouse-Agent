"""Pembungkus klien LLM Gemini 3.5 Flash dan FakeLLM berskrip untuk pengujian."""

from __future__ import annotations

import logging
import os
import queue
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol, Sequence, Tuple, Union

from dotenv import load_dotenv
from google import genai
from google.genai import types

log = logging.getLogger("gudang.llm")


def pasang_log_terminal() -> None:
    """Menampilkan baris INFO klien model di terminal dengan awalan "swa:". Aman dipanggil berulang."""
    if any(getattr(h, "_swa", False) for h in log.handlers):
        return
    penangan = logging.StreamHandler()
    penangan._swa = True
    penangan.setFormatter(logging.Formatter("swa: %(message)s"))
    log.addHandler(penangan)
    log.setLevel(logging.INFO)
    log.propagate = False  # hindari baris ganda bila pustaka lain memasang penangan di root

# gemini-2.5-flash dibalas 404 untuk kunci API baru, sehingga dipakai penerusnya.
DEFAULT_MODEL = "gemini-3.5-flash"

# Gemini kadang menulis panggilan alat sebagai teks biasa (mis. "responsive_call:default_api:...")
# alih-alih function_call; respons seperti itu diulang, bukan dianggap jawaban.
BATAS_ULANG_PANGGILAN_BOCOR = 2
SUHU_ULANG = 0.3
# Parameter decoding: temperature tetap 0,0 (jawaban setajam mungkin); top_p membatasi pilihan token ke
# probabilitas kumulatif ini dan dapat diubah lewat GEMINI_TOP_P (0 sampai 1).
TOP_P_BAWAAN = 0.95
POLA_PANGGILAN_BOCOR = re.compile(r"\b(?:responsive_call|default_api)\b")

# Seberapa lama model "berpikir" sebelum menjawab. Bawaan sengaja singkat supaya jawaban cepat datang;
# ringkasan penalaran tetap diminta untuk jejak berpikir. Dapat diubah lewat GEMINI_THINKING_LEVEL atau
# GEMINI_THINKING_BUDGET. Model gemini-2.x tidak mengenal tingkat, sehingga memakai anggaran token.
TINGKAT_BERPIKIR_SAH = ("minimal", "low", "medium", "high")
TINGKAT_BERPIKIR_BAWAAN = "low"
ANGGARAN_BERPIKIR_BAWAAN = 512

# Jalur jawaban. "auto": stream, dan bila chunk pertama tidak datang dalam BATAS_CHUNK_PERTAMA_DETIK,
# permintaan yang sama diulang tanpa stream; "on": stream saja; "off": tanpa stream. Teks dari jalur
# tanpa stream tetap dialirkan per kata. Batas chunk pertama hanya berlaku sebelum stream mulai
# mengalir, jadi sengaja tidak memakai HttpOptions.timeout (yang membatasi seluruh stream).
MODE_STREAM_SAH = ("auto", "on", "off")
BATAS_CHUNK_PERTAMA_DETIK = 20.0
JEDA_KATA_DETIK = 0.015   # jeda antarkata saat teks utuh dialirkan bertahap
SELANG_CEK_DETIK = 0.05   # seberapa sering pembatalan diperiksa saat menunggu server

# Batas waktu per permintaan (HttpOptions.timeout google-genai, satuan milidetik). Nilai ini diteruskan ke
# httpx sebagai batas per-fase (menunggu data berikutnya) DAN dikirim sebagai header X-Server-Timeout yang
# meminta server menghentikan permintaan setelah sebanyak itu; jadi satu permintaan tidak dapat menggantung
# lebih lama dari ini, tetapi juga satu pembangkitan yang sah lebih panjang dari ini akan dipotong server.
BATAS_WAKTU_PERMINTAAN_DETIK = 120.0

# Galat jaringan sementara (putus di tengah, gagal tersambung, waktu habis, 503) diulang; kuota (429) TIDAK.
# Waktu habis diulang paling banyak sekali supaya kasus terburuk satu panggilan sekitar dua kali batas waktu.
BATAS_ULANG_JARINGAN = 2
BATAS_ULANG_TIMEOUT = 1
JEDA_ULANG_JARINGAN = (2.0, 5.0)  # detik sebelum percobaan ulang ke-1 dan ke-2
_NAMA_TIMEOUT = {"ReadTimeout", "ConnectTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException"}
_NAMA_GALAT_JARINGAN = {
    "ReadError", "WriteError", "ConnectError", "CloseError", "RemoteProtocolError", "LocalProtocolError",
    "ProtocolError", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout", "TimeoutException",
    "NetworkError", "TransportError",
}


def _galat_jaringan(exc: BaseException) -> bool:
    """True untuk galat transport (putus, gagal tersambung, waktu habis, DNS), termasuk yang dibungkus."""
    terlihat = set()
    saat_ini: Optional[BaseException] = exc
    while saat_ini is not None and id(saat_ini) not in terlihat:
        terlihat.add(id(saat_ini))
        if isinstance(saat_ini, (ConnectionError, TimeoutError, socket.gaierror)):
            return True
        if any(k.__name__ in _NAMA_GALAT_JARINGAN for k in type(saat_ini).__mro__):
            return True
        saat_ini = saat_ini.__cause__ or saat_ini.__context__
    return False


def galat_timeout(exc: BaseException) -> bool:
    """True bila penyebabnya waktu habis (batas waktu permintaan terlampaui), termasuk yang dibungkus."""
    terlihat = set()
    saat_ini: Optional[BaseException] = exc
    while saat_ini is not None and id(saat_ini) not in terlihat:
        terlihat.add(id(saat_ini))
        if isinstance(saat_ini, TimeoutError) or any(k.__name__ in _NAMA_TIMEOUT for k in type(saat_ini).__mro__):
            return True
        saat_ini = saat_ini.__cause__ or saat_ini.__context__
    return False


def klasifikasikan_galat(exc: BaseException) -> str:
    """Kode detail untuk kegagalan panggilan model, dipakai agen untuk pesan awam dan saran:
    KUOTA_HABIS, KUNCI_API_TIDAK_VALID, MODEL_TIDAK_TERSEDIA, LAYANAN_SIBUK, KONEKSI_BERMASALAH, GALAT_LAIN."""
    kode = getattr(exc, "code", None)
    kode = kode if isinstance(kode, int) else None
    teks = str(exc).upper()
    if kode == 429 or "RESOURCE_EXHAUSTED" in teks:
        return "KUOTA_HABIS"
    if kode in (401, 403) or "API_KEY_INVALID" in teks or "API KEY NOT VALID" in teks \
            or "PERMISSION_DENIED" in teks or "UNAUTHENTICATED" in teks:
        return "KUNCI_API_TIDAK_VALID"
    if kode == 404 or "NOT_FOUND" in teks:
        return "MODEL_TIDAK_TERSEDIA"
    if kode in (500, 502, 503, 504) or "UNAVAILABLE" in teks or "DEADLINE_EXCEEDED" in teks:
        return "LAYANAN_SIBUK"
    if _galat_jaringan(exc):
        return "KONEKSI_BERMASALAH"
    return "GALAT_LAIN"


def galat_sementara(exc: BaseException) -> bool:
    """True bila galat layak diulang otomatis: jaringan, waktu habis, atau 503/504. Kuota (429) bukan."""
    kode = getattr(exc, "code", None)
    if isinstance(kode, int):
        return kode in (503, 504)
    kategori = klasifikasikan_galat(exc)
    return kategori == "KONEKSI_BERMASALAH" or "UNAVAILABLE" in str(exc).upper() or "DEADLINE_EXCEEDED" in str(exc).upper()


def _bagian_kosong(bagian: Any) -> bool:
    """Bagian tanpa isi sama sekali (mis. potongan stream penutup) tidak perlu dikirim balik ke model."""
    if bagian.text:
        return False
    return not any(getattr(bagian, f, None) for f in (
        "function_call", "function_response", "thought_signature", "inline_data", "file_data",
        "executable_code", "code_execution_result"))


def _tambah_bagian(daftar: List[Any], bagian: Any) -> None:
    """Menambahkan bagian hasil stream; teks bersebelahan sejenis digabung, bagian bertanda tangan tidak.

    Tanda tangan pemikiran (thought_signature) melekat pada bagian tertentu dan harus dikirim
    balik apa adanya, sehingga bagian itu tidak digabung dengan bagian lain.
    """
    if _bagian_kosong(bagian):
        return
    if daftar:
        akhir = daftar[-1]
        if (
            akhir.text and bagian.text
            and bool(akhir.thought) == bool(bagian.thought)
            and not akhir.thought_signature and not bagian.thought_signature
            and not akhir.function_call and not bagian.function_call
        ):
            daftar[-1] = types.Part(text=akhir.text + bagian.text, thought=akhir.thought)
            return
    daftar.append(bagian)


class GenerasiDibatalkan(Exception):
    """Dilempar klien LLM saat pemanggil meminta berhenti di tengah pembangkitan."""


class StreamLambat(Exception):
    """Chunk pertama stream tidak datang tepat waktu; permintaan dialihkan ke jalur tanpa stream."""


def _label_galat(exc: BaseException) -> str:
    """Label singkat hasil permintaan untuk log (tanpa isi pesan galat)."""
    if isinstance(exc, GenerasiDibatalkan):
        return "dibatalkan"
    kode = getattr(exc, "code", None)
    return f"galat:{type(exc).__name__}" + (f":{kode}" if isinstance(kode, int) else "")


@dataclass
class ToolCall:
    """Representasi seragam panggilan fungsi dari LLM."""

    name: str
    args: Dict[str, Any] = field(default_factory=dict)
    id: Optional[str] = None


@dataclass
class LLMResponse:
    """Respons terstruktur dari satu putaran generasi LLM."""

    text: Optional[str] = None
    tool_calls: List[ToolCall] = field(default_factory=list)
    raw_content: Optional[types.Content] = None
    thought: Optional[str] = None  # ringkasan penalaran model, bukan bagian jawaban
    jalur: Optional[str] = None    # "stream" atau "cadangan"; None bila memang tidak memakai stream
    # Pemakaian token dari usage_metadata Gemini (dijumlahkan bila permintaan diulang); None bila tidak dilaporkan.
    token_masuk: Optional[int] = None
    token_keluar: Optional[int] = None
    token_berpikir: Optional[int] = None


class LLMClient(Protocol):
    """Protokol klien LLM yang dipakai oleh agent_core.

    Parameter keyword opsional (hanya diteruskan agen bila diperlukan):
    - should_stop: callable tanpa argumen; bila True klien melempar GenerasiDibatalkan.
    - on_delta: callable(str); bila diberikan klien membangkitkan secara streaming dan memanggilnya
      untuk setiap potongan teks jawaban (bukan ringkasan penalaran).
    - on_reset: callable tanpa argumen; dipanggil sebelum percobaan ulang yang membuang teks
      yang sudah dialirkan lewat on_delta.
    """

    def generate(
        self,
        contents: List[types.Content],
        tools: List[types.Tool],
        system_instruction: str,
        temperature: float = 0.0,
    ) -> LLMResponse: ...


def konfigurasi_berpikir(model: str) -> types.ThinkingConfig:
    """ThinkingConfig dari ENV atau bawaan cepat. Hanya satu dari tingkat/anggaran yang dikirim, karena
    API menolak keduanya sekaligus; bila kedua ENV diisi, tingkat yang dipakai."""
    tingkat = (os.getenv("GEMINI_THINKING_LEVEL") or "").strip().lower()
    anggaran = (os.getenv("GEMINI_THINKING_BUDGET") or "").strip()
    if tingkat:
        if tingkat in TINGKAT_BERPIKIR_SAH:
            return types.ThinkingConfig(include_thoughts=True, thinking_level=tingkat)
        log.warning("GEMINI_THINKING_LEVEL=%r tidak dikenal; pilihan: %s", tingkat, ", ".join(TINGKAT_BERPIKIR_SAH))
    if anggaran:
        try:
            jumlah = int(anggaran)
        except ValueError:
            jumlah = None
        if jumlah is not None and jumlah >= -1:  # -1 = dinamis, 0 = tanpa berpikir
            return types.ThinkingConfig(include_thoughts=True, thinking_budget=jumlah)
        log.warning("GEMINI_THINKING_BUDGET=%r bukan bilangan bulat >= -1; diabaikan", anggaran)
    if model.startswith("gemini-2"):
        return types.ThinkingConfig(include_thoughts=True, thinking_budget=ANGGARAN_BERPIKIR_BAWAAN)
    return types.ThinkingConfig(include_thoughts=True, thinking_level=TINGKAT_BERPIKIR_BAWAAN)


def baca_mode_stream() -> str:
    """Nilai GEMINI_STREAM: auto (bawaan), on, atau off."""
    mode = (os.getenv("GEMINI_STREAM") or "").strip().lower()
    if not mode:
        return "auto"
    if mode not in MODE_STREAM_SAH:
        log.warning("GEMINI_STREAM=%r tidak dikenal; pilihan: %s. Memakai auto.", mode, ", ".join(MODE_STREAM_SAH))
        return "auto"
    return mode


def baca_batas_chunk_pertama() -> float:
    """Nilai GEMINI_BATAS_CHUNK_PERTAMA_DETIK (detik, lebih dari nol)."""
    teks = (os.getenv("GEMINI_BATAS_CHUNK_PERTAMA_DETIK") or "").strip()
    if not teks:
        return BATAS_CHUNK_PERTAMA_DETIK
    try:
        nilai = float(teks)
    except ValueError:
        nilai = 0.0
    if not 0 < nilai < float("inf"):
        log.warning("GEMINI_BATAS_CHUNK_PERTAMA_DETIK=%r bukan bilangan positif; memakai %s", teks, BATAS_CHUNK_PERTAMA_DETIK)
        return BATAS_CHUNK_PERTAMA_DETIK
    return nilai


def ringkas_pemakaian(usage: Any) -> Dict[str, Optional[int]]:
    """Token dari usage_metadata Gemini: masuk (prompt), keluar (kandidat), dan berpikir. Kosong bila tidak ada."""
    if usage is None:
        return {}

    def ambil(nama: str) -> Optional[int]:
        nilai = getattr(usage, nama, None)
        return nilai if isinstance(nilai, int) and not isinstance(nilai, bool) else None

    return {"masuk": ambil("prompt_token_count"), "keluar": ambil("candidates_token_count"),
            "berpikir": ambil("thoughts_token_count")}


def _jumlah_token(a: Optional[int], b: Optional[int]) -> Optional[int]:
    return None if a is None and b is None else (a or 0) + (b or 0)


def baca_top_p() -> float:
    """Nilai GEMINI_TOP_P (0 sampai 1); kosong atau tidak sah berarti TOP_P_BAWAAN."""
    teks = (os.getenv("GEMINI_TOP_P") or "").strip()
    if not teks:
        return TOP_P_BAWAAN
    try:
        nilai = float(teks)
    except ValueError:
        nilai = -1.0
    if not 0.0 <= nilai <= 1.0:
        log.warning("GEMINI_TOP_P=%r bukan bilangan 0 sampai 1; memakai %s", teks, TOP_P_BAWAAN)
        return TOP_P_BAWAAN
    return nilai


class GeminiClient:
    """Klien Gemini dengan automatic function calling dimatikan."""

    def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None, *,
                 batas_waktu_detik: float = BATAS_WAKTU_PERMINTAAN_DETIK) -> None:
        load_dotenv()
        key = api_key or os.getenv("GEMINI_API_KEY")
        if not key:
            raise ValueError(
                "GEMINI_API_KEY tidak ditemukan di environment atau berkas .env."
            )
        self.model = model or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL
        self.batas_waktu_detik = batas_waktu_detik
        self.berpikir = konfigurasi_berpikir(self.model)
        self.top_p = baca_top_p()
        self.mode_stream = baca_mode_stream()
        self.batas_chunk_pertama = baca_batas_chunk_pertama()
        self.jumlah_cadangan = 0  # berapa kali stream lambat dialihkan ke jalur tanpa stream
        self._lokal = threading.local()  # pemakaian token stream terakhir milik thread pemanggil
        self._tidur_kata: Callable[[float], None] = time.sleep  # diganti pada pengujian
        self._client = genai.Client(
            api_key=key, http_options=types.HttpOptions(timeout=round(batas_waktu_detik * 1000)))
        self._tidur: Callable[[float], None] = time.sleep  # diganti pada pengujian

    def generate(
        self,
        contents: List[types.Content],
        tools: List[types.Tool],
        system_instruction: str,
        temperature: float = 0.0,
        *,
        should_stop: Optional[Callable[[], bool]] = None,
        on_delta: Optional[Callable[[str], None]] = None,
        on_reset: Optional[Callable[[], None]] = None,
    ) -> LLMResponse:
        total_token: Dict[str, Optional[int]] = {}
        for percobaan in range(BATAS_ULANG_PANGGILAN_BOCOR + 1):
            if should_stop is not None and should_stop():
                raise GenerasiDibatalkan()
            if percobaan > 0 and on_reset is not None:
                on_reset()  # teks percobaan sebelumnya dibuang
            config = types.GenerateContentConfig(
                system_instruction=system_instruction,
                tools=tools or None,
                temperature=temperature if percobaan == 0 else max(temperature, SUHU_ULANG),
                top_p=self.top_p,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                # include_thoughts: tanpa ini Gemini tidak mengirim ringkasan penalaran untuk transkrip.
                thinking_config=self.berpikir,
            )
            jejak = {"delta": 0}  # banyaknya delta yang sudah dialirkan pada panggilan ini
            jalur = None
            pemakaian: Dict[str, Optional[int]] = {}
            if on_delta is not None and self.mode_stream != "off":
                def hitung_delta(teks: str) -> None:
                    jejak["delta"] += 1
                    on_delta(teks)

                batas = self.batas_chunk_pertama if self.mode_stream == "auto" else None
                try:
                    parts, alasan_selesai = self._dengan_ulang(
                        lambda: self._baca_stream(contents, config, hitung_delta, should_stop, batas),
                        should_stop, on_reset, jejak)
                    jalur = "stream"
                    pemakaian = ringkas_pemakaian(getattr(self._lokal, "pemakaian", None))
                    raw_content = types.Content(role="model", parts=parts) if parts else None
                    calls = [
                        ToolCall(
                            name=p.function_call.name,
                            args=dict(p.function_call.args) if p.function_call.args else {},
                            id=getattr(p.function_call, "id", None),
                        )
                        for p in parts if p.function_call
                    ]
                except StreamLambat:
                    jalur = "cadangan"
                    self.jumlah_cadangan += 1
            if jalur != "stream":
                response = self._dengan_ulang(
                    lambda: self._panggil_biasa(contents, config, should_stop), should_stop, on_reset, jejak)
                pemakaian = ringkas_pemakaian(getattr(response, "usage_metadata", None))
                raw_content = response.candidates[0].content if response.candidates else None
                calls = [
                    ToolCall(
                        name=fc.name,
                        args=dict(fc.args) if fc.args else {},
                        id=getattr(fc, "id", None),
                    )
                    for fc in (response.function_calls or [])
                ]
                parts = raw_content.parts if raw_content and raw_content.parts else []
                alasan_selesai = response.candidates[0].finish_reason if response.candidates else None
            text = "".join(p.text for p in parts if p.text and not p.thought).strip()
            total_token = {k: _jumlah_token(total_token.get(k), pemakaian.get(k)) for k in ("masuk", "keluar", "berpikir")}
            if not (tools and not calls and self._panggilan_bocor(alasan_selesai, text)):
                break
        if on_delta is not None and jalur != "stream":
            self._alirkan_per_kata(text, on_delta, should_stop)
        thought = "\n".join(p.text.strip() for p in parts if p.text and p.thought)
        return LLMResponse(text=text or None, tool_calls=calls, raw_content=raw_content,
                           thought=thought or None, jalur=jalur, token_masuk=total_token.get("masuk"),
                           token_keluar=total_token.get("keluar"), token_berpikir=total_token.get("berpikir"))

    def generate_json(
        self, isi: str, system_instruction: str, skema: Dict[str, Any], *, temperature: float = 0.0,
    ) -> Tuple[str, Dict[str, Optional[int]]]:
        """Satu permintaan tanpa alat yang keluarannya dipaksa JSON sesuai `skema` (JSON Schema), dipakai juri
        evaluasi. Mengembalikan (teks JSON, pemakaian token). Pengulangan galat jaringan dan klasifikasi galat
        sama dengan generate; keluaran tetap perlu divalidasi pemanggil."""
        berpikir = types.ThinkingConfig(include_thoughts=False, thinking_level=self.berpikir.thinking_level,
                                        thinking_budget=self.berpikir.thinking_budget)
        config = types.GenerateContentConfig(
            system_instruction=system_instruction, temperature=temperature, top_p=self.top_p,
            response_mime_type="application/json", response_json_schema=skema, thinking_config=berpikir)
        contents = [types.Content(role="user", parts=[types.Part.from_text(text=isi)])]
        response = self._dengan_ulang(lambda: self._panggil_biasa(contents, config, None), None, None, {"delta": 0})
        kandidat = response.candidates[0] if response.candidates else None
        bagian = kandidat.content.parts if kandidat and kandidat.content and kandidat.content.parts else []
        teks = "".join(p.text for p in bagian if p.text and not p.thought).strip()
        return teks, ringkas_pemakaian(getattr(response, "usage_metadata", None))

    def _alirkan_per_kata(
        self, teks: str, on_delta: Callable[[str], None], should_stop: Optional[Callable[[], bool]]
    ) -> None:
        """Mengalirkan teks yang sudah utuh kata demi kata supaya tampilan tetap bertahap."""
        for potongan in re.findall(r"\s*\S+\s*", teks):
            if should_stop is not None and should_stop():
                raise GenerasiDibatalkan()
            on_delta(potongan)
            self._tidur_kata(JEDA_KATA_DETIK)

    def _dengan_ulang(
        self,
        panggil: Callable[[], Any],
        should_stop: Optional[Callable[[], bool]],
        on_reset: Optional[Callable[[], None]],
        jejak: Dict[str, int],
    ) -> Any:
        """Menjalankan panggilan API; galat jaringan sementara diulang maksimal BATAS_ULANG_JARINGAN kali
        dengan jeda JEDA_ULANG_JARINGAN. Kuota (429), kunci tidak valid, dan galat lain langsung dilempar.
        Bila delta sudah sempat dialirkan, on_reset dipanggil sebelum mengulang."""
        timeout_terulang = 0
        for ke in range(BATAS_ULANG_JARINGAN + 1):
            try:
                return panggil()
            except GenerasiDibatalkan:
                raise
            except Exception as exc:
                if ke >= BATAS_ULANG_JARINGAN or not galat_sementara(exc):
                    raise
                if galat_timeout(exc):
                    if timeout_terulang >= BATAS_ULANG_TIMEOUT:
                        raise
                    timeout_terulang += 1
                jeda = JEDA_ULANG_JARINGAN[min(ke, len(JEDA_ULANG_JARINGAN) - 1)]
                log.warning("Panggilan model gagal sementara (%s: %s); ulang %d/%d setelah %.0f detik",
                            type(exc).__name__, exc, ke + 1, BATAS_ULANG_JARINGAN, jeda)
                if jejak["delta"] and on_reset is not None:
                    on_reset()  # teks yang sudah tampil dibuang sebelum mengulang
                jejak["delta"] = 0
                self._tidur(jeda)
                if should_stop is not None and should_stop():
                    raise GenerasiDibatalkan()

    def _catat_permintaan(self, cara: str, mulai: float, chunk_pertama_ms: Optional[int], hasil: str) -> None:
        """Satu baris log untuk setiap permintaan ke API, termasuk percobaan ulang."""
        log.info("llm model=%s cara=%s chunk_pertama=%s total=%dms hasil=%s", self.model, cara,
                 "-" if chunk_pertama_ms is None else f"{chunk_pertama_ms}ms",
                 round((time.perf_counter() - mulai) * 1000), hasil)

    def _panggil_biasa(
        self,
        contents: List[types.Content],
        config: types.GenerateContentConfig,
        should_stop: Optional[Callable[[], bool]] = None,
    ) -> Any:
        """generate_content (tanpa stream) dengan pencatatan durasi. Bila should_stop diberikan,
        permintaan dijalankan di thread pekerja agar Stop tetap ditanggapi selama menunggu."""
        mulai = time.perf_counter()
        hasil = "berhasil"
        isi = list(contents)

        def panggil() -> Any:
            return self._client.models.generate_content(model=self.model, contents=isi, config=config)

        try:
            if should_stop is None:
                return panggil()
            kotak: Dict[str, Any] = {}
            selesai = threading.Event()

            def pekerja() -> None:
                try:
                    kotak["balasan"] = panggil()
                except BaseException as exc:  # noqa: BLE001 - diteruskan ke thread pemanggil
                    kotak["galat"] = exc
                finally:
                    selesai.set()

            threading.Thread(target=pekerja, daemon=True, name="llm-biasa").start()
            while not selesai.wait(SELANG_CEK_DETIK):
                if should_stop():
                    raise GenerasiDibatalkan()
            if "galat" in kotak:
                raise kotak["galat"]
            return kotak["balasan"]
        except Exception as exc:
            hasil = _label_galat(exc)
            raise
        finally:
            self._catat_permintaan("biasa", mulai, None, hasil)

    def _baca_stream(
        self,
        contents: List[types.Content],
        config: types.GenerateContentConfig,
        on_delta: Callable[[str], None],
        should_stop: Optional[Callable[[], bool]],
        batas_chunk_pertama: Optional[float] = None,
    ) -> Tuple[List[Any], Any]:
        """Membaca generate_content_stream; teks jawaban diteruskan ke on_delta saat tiba.

        Stream dibaca di thread pekerja supaya penantian chunk pertama bisa diakhiri (StreamLambat
        atau Stop). Sesudah chunk pertama tiba tidak ada batas tambahan. Stream yang ditinggalkan
        ditutup oleh pekerjanya sendiri begitu server mengirim sesuatu atau batas permintaan habis.
        """
        antrean: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self._lokal.pemakaian = None
        buang = threading.Event()
        isi = list(contents)

        def pekerja() -> None:
            aliran = None
            try:
                aliran = self._client.models.generate_content_stream(model=self.model, contents=isi, config=config)
                for potongan in aliran:
                    if buang.is_set():
                        break
                    antrean.put(("potongan", potongan))
                antrean.put(("selesai", None))
            except BaseException as exc:  # noqa: BLE001 - diteruskan ke thread pemanggil
                antrean.put(("galat", exc))
            finally:
                getattr(aliran, "close", lambda: None)()

        parts: List[Any] = []
        alasan_selesai = None
        mulai, chunk_pertama_ms, hasil = time.perf_counter(), None, "berhasil"
        utas = threading.Thread(target=pekerja, daemon=True, name="llm-stream")
        utas.start()
        try:
            while True:
                if should_stop is not None and should_stop():
                    raise GenerasiDibatalkan()
                if (chunk_pertama_ms is None and batas_chunk_pertama is not None
                        and time.perf_counter() - mulai >= batas_chunk_pertama):
                    raise StreamLambat()
                try:
                    jenis, potongan = antrean.get(timeout=SELANG_CEK_DETIK)
                except queue.Empty:
                    continue
                if jenis == "selesai":
                    return parts, alasan_selesai
                if jenis == "galat":
                    raise potongan
                if chunk_pertama_ms is None:
                    chunk_pertama_ms = round((time.perf_counter() - mulai) * 1000)
                if getattr(potongan, "usage_metadata", None) is not None:
                    self._lokal.pemakaian = potongan.usage_metadata  # kumulatif; yang terakhir dipakai
                kandidat = potongan.candidates[0] if potongan.candidates else None
                if kandidat is None:
                    continue
                if kandidat.finish_reason:
                    alasan_selesai = kandidat.finish_reason
                for bagian in (kandidat.content.parts if kandidat.content and kandidat.content.parts else []):
                    if bagian.text and not bagian.thought:
                        on_delta(bagian.text)
                    _tambah_bagian(parts, bagian)
        except StreamLambat:
            hasil = "lambat_dialihkan"
            raise
        except Exception as exc:
            hasil = _label_galat(exc)
            raise
        finally:
            buang.set()
            utas.join(timeout=0.2)  # memberi kesempatan menutup stream; pekerja yang masih menunggu ditinggalkan
            self._catat_permintaan("stream", mulai, chunk_pertama_ms, hasil)

    @staticmethod
    def _panggilan_bocor(alasan_selesai: Any, text: str) -> bool:
        """True bila model gagal menyusun function_call dan menuliskannya sebagai teks."""
        return "MALFORMED_FUNCTION_CALL" in str(alasan_selesai) or bool(POLA_PANGGILAN_BOCOR.search(text))


class FakeLLM:
    """Klien LLM berskrip untuk pengujian unit tanpa jaringan."""

    def __init__(
        self,
        script: Union[
            Sequence[LLMResponse],
            Callable[[List[types.Content], List[types.Tool], str], LLMResponse],
        ],
    ) -> None:
        self._script = script
        self._index = 0
        self.calls: List[Dict[str, Any]] = []

    def generate(
        self,
        contents: List[types.Content],
        tools: List[types.Tool],
        system_instruction: str,
        temperature: float = 0.0,
        *,
        should_stop: Optional[Callable[[], bool]] = None,
        on_delta: Optional[Callable[[str], None]] = None,
        on_reset: Optional[Callable[[], None]] = None,
    ) -> LLMResponse:
        if should_stop is not None and should_stop():
            raise GenerasiDibatalkan()
        self.calls.append(
            {
                "contents_len": len(contents),
                "tools_count": len(tools),
                "system_instruction": system_instruction,
                "temperature": temperature,
            }
        )
        if callable(self._script):
            resp = self._script(contents, tools, system_instruction)
        else:
            if self._index >= len(self._script):
                raise RuntimeError(
                    f"FakeLLM kehabisan skrip pada panggilan ke-{self._index + 1}."
                )
            resp = self._script[self._index]
            self._index += 1

        if resp.raw_content is None:
            parts: List[types.Part] = []
            if resp.text:
                parts.append(types.Part.from_text(text=resp.text))
            for tc in resp.tool_calls:
                parts.append(types.Part.from_function_call(name=tc.name, args=tc.args))
            resp.raw_content = types.Content(role="model", parts=parts)
        if on_delta is not None and resp.text:
            # Meniru streaming: teks dialirkan kata demi kata, dan pembatalan dicek di antaranya.
            for potongan in re.findall(r"\S+\s*", resp.text):
                if should_stop is not None and should_stop():
                    raise GenerasiDibatalkan()
                on_delta(potongan)
        return resp
