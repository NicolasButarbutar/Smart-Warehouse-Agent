"""Runtime agen persisten untuk dashboard.

Koneksi MCP, retriever ChromaDB, dan model embedding dimuat SEKALI saat `start()` pada satu thread
latar dengan event loop sendiri, lalu dipakai ulang oleh setiap `ask()` dari thread mana pun
(mis. handler Gradio). Tidak ada exception yang keluar dari `ask()` maupun `status()`: semua galat
menjadi `AgentResult` atau status yang dapat dibaca.

    runtime = AgentRuntime()
    runtime.start()
    hasil = runtime.ask("Berapa stok SKU-M003?", on_event=print)
    runtime.shutdown()
"""

from __future__ import annotations

import asyncio
import atexit
import concurrent.futures
import copy
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from dotenv import load_dotenv
from fastmcp import Client

import agent_core
import kb_tool
from agent_cli import save_transcript
from agent_core import AgentResult, TraceStep
from kb import config as kb_config
from llm_client import DEFAULT_MODEL, FakeLLM, GeminiClient, LLMResponse, ToolCall
from mcp_server import galat

log = logging.getLogger("gudang.runtime")

ROOT = Path(__file__).resolve().parents[1]
DIR_TRANSKRIP_DASHBOARD = ROOT / "results" / "transcripts" / "dashboard"
BATAS_SAMBUNG_DETIK = 60.0     # menunggu server MCP siap (impor modul + denah)
BATAS_DAFTAR_ALAT_DETIK = 30.0
BATAS_TUTUP_DETIK = 15.0     # penutupan stdio memakan waktu pada mesin lambat (proses anak harus berhenti)
BATAS_GILIRAN_DETIK = 300.0    # satu pertanyaan tidak boleh menahan runtime lebih lama dari ini
MODEL_DEMO = "demo (FakeLLM)"
KATA_PEMANASAN = "pemanasan"

EventCallback = Callable[[Dict[str, Any]], None]


def _sekarang() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ms(sejak: float) -> int:
    return round((time.perf_counter() - sejak) * 1000)


def _ringkas_galat(exc: BaseException) -> str:
    teks = f"{type(exc).__name__}: {exc}".strip().rstrip(":")
    return teks if len(teks) <= 200 else teks[:197] + "..."


# ---------------------------------------------------------------------------
# Mode demo: FakeLLM yang memanggil alat sungguhan
# ---------------------------------------------------------------------------

_POLA_SKU = re.compile(r"SKU-[A-Z]\d{3}", re.IGNORECASE)
_POLA_NODE = re.compile(r"\b(DOCK_IN|DOCK_OUT|STAGING|J[1-8]|R(?:0[1-9]|1[0-6]))\b", re.IGNORECASE)
_KATA_RUTE = re.compile(r"\b(rute|jarak|jalur|tempuh)\b", re.IGNORECASE)
_KATA_JADWAL = re.compile(r"\b(jadwal|shift)\b", re.IGNORECASE)
_KATA_DOKUMEN = re.compile(
    r"aturan|kebijakan|sop\b|prosedur|ketentuan|penyimpanan|suhu|dingin|k3|apd|keselamatan|kebakaran|"
    r"darurat|retur|lembur|cuti|patuh|kepatuhan|forklift|api\b|evakuasi", re.IGNORECASE)
_KATA_UMUM = {  # kata yang terlalu umum untuk menilai kecocokan potongan dengan pertanyaan
    "berapa", "bagaimana", "apakah", "tolong", "jelaskan", "dengan", "untuk", "dalam", "yang", "karyawan",
    "perusahaan", "gudang", "diterima", "harus", "boleh", "adalah", "kapan", "siapa", "saya", "pertama",
    "kali", "dilakukan", "lakukan", "apa", "aturan", "kebijakan",
}


def _giliran_terakhir(contents: Sequence[Any]) -> Tuple[str, List[Tuple[str, Dict[str, Any], Dict[str, Any]]]]:
    """(pertanyaan terakhir, daftar (alat, argumen, respons) yang sudah dijalankan untuk pertanyaan itu)."""
    indeks = None
    for i in range(len(contents) - 1, -1, -1):
        c = contents[i]
        if c.role == "user" and any(p.text for p in c.parts) and not any(p.function_response for p in c.parts):
            indeks = i
            break
    if indeks is None:
        return "", []
    pertanyaan = agent_core.buka_input_pengguna(" ".join(p.text for p in contents[indeks].parts if p.text))
    panggilan = [p.function_call for c in contents[indeks + 1:] if c.role == "model"
                 for p in c.parts if p.function_call]
    respons = [p.function_response for c in contents[indeks + 1:] if c.role == "user"
               for p in c.parts if p.function_response]
    return pertanyaan, [(f.name, dict(f.args or {}), agent_core.buka_hasil_cari_dokumen(dict(r.response or {})))
                        for f, r in zip(panggilan, respons)]


_KATA_RUJUKAN = re.compile(r"\b(itu|tersebut|barang\s+ini)\b", re.IGNORECASE)


def _sku_riwayat(contents: Sequence[Any]) -> Optional[str]:
    """Mencari SKU terakhir dari riwayat percakapan sebelum giliran saat ini."""
    for c in reversed(contents[:-1]):
        for p in getattr(c, "parts", None) or []:
            teks = getattr(p, "text", None) or ""
            m = _POLA_SKU.findall(teks)
            if m:
                return m[-1].upper()
    return None


def _rencana_awal(pertanyaan: str, contents: Sequence[Any] = ()) -> List[ToolCall]:
    panggilan: List[ToolCall] = []
    skus = list(dict.fromkeys(m.upper() for m in _POLA_SKU.findall(pertanyaan)))
    if not skus and _KATA_RUJUKAN.search(pertanyaan):
        sku_lama = _sku_riwayat(contents)
        if sku_lama:
            skus = [sku_lama]
    for sku in skus:
        panggilan.append(ToolCall("cek_stok", {"alasan": f"Saya perlu data stok {sku}.", "sku": sku}))
    node = [n.upper() for n in _POLA_NODE.findall(pertanyaan)]
    if _KATA_RUTE.search(pertanyaan) and node:
        asal, tujuan = (node[0], node[1]) if len(node) > 1 else ("DOCK_IN", node[0])
        panggilan.append(ToolCall("hitung_rute", {
            "alasan": f"Saya perlu menghitung rute terpendek dari {asal} ke {tujuan}.",
            "start": asal, "goal": tujuan}))
    if _KATA_JADWAL.search(pertanyaan):
        m_staf, m_hari = re.search(r"(\d)\s*staf", pertanyaan), re.search(r"(\d)\s*hari", pertanyaan)
        slot = min(max(int(m_staf.group(1)), 1), 3) if m_staf else 2
        hari = min(max(int(m_hari.group(1)), 1), 7) if m_hari else 5
        panggilan.append(ToolCall("buat_jadwal_shift", {
            "alasan": "Saya perlu menyusun jadwal shift sesuai permintaan.", "n_hari": hari, "slot_per_shift": slot}))
    if _KATA_DOKUMEN.search(pertanyaan) or not panggilan:
        kueri = f"{pertanyaan} {skus[0]}".strip() if skus and skus[0] not in pertanyaan.upper() else pertanyaan
        panggilan.append(ToolCall("cari_dokumen", {
            "alasan": "Saya perlu mencari ketentuan tertulis yang relevan.", "kueri": kueri}))
    return panggilan


def _kalimat_awal(teks: str, maks: int = 260) -> str:
    teks = re.sub(r"\s+", " ", teks).strip()
    potongan = re.match(r"(.+?[.!?])(\s|$)", teks)
    kalimat = potongan.group(1) if potongan else teks
    return kalimat if len(kalimat) <= maks else kalimat[: maks - 3].rstrip() + "..."


def _potongan_relevan(pertanyaan: str, hasil_cari: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Potongan teratas yang berbagi >=2 kata isi dengan pertanyaan; None bila tidak ada dasar."""
    if hasil_cari.get("di_bawah_ambang") or not hasil_cari.get("potongan"):
        return None
    kata = {k for k in re.findall(r"[a-z]{5,}", pertanyaan.lower())} - _KATA_UMUM
    terbaik = None
    for p in hasil_cari["potongan"]:
        irisan = len(kata & set(re.findall(r"[a-z]{5,}", f"{p.get('teks', '')} {p.get('bab', '')}".lower())))
        if irisan >= 2 and (terbaik is None or irisan > terbaik[0]):
            terbaik = (irisan, p)
    return terbaik[1] if terbaik else None


def _susun_jawaban(pertanyaan: str, selesai: List[Tuple[str, Dict[str, Any], Dict[str, Any]]]) -> str:
    baris: List[str] = []
    jadwal_gagal = [(a, r) for n, a, r in selesai if n == "buat_jadwal_shift" and r.get("ok") is False]
    for nama, args, r in selesai:
        if nama == "cek_stok":
            if r.get("ok"):
                catatan = " Stok berada di bawah batas minimum." if r.get("di_bawah_minimum") else ""
                dingin = " Barang ini membutuhkan ruang dingin." if r.get("cold") else ""
                baris.append(f"Stok {r.get('nama', r.get('sku'))} ({r.get('sku')}) saat ini {r.get('stok')} unit "
                             f"di rak {r.get('lokasi_rak', '-')} (batas minimum {r.get('stok_minimum', '-')}).{catatan}{dingin}")
            else:
                baris.append(f"Stok tidak dapat dicek: {r.get('pesan')} {r.get('saran')}")
        elif nama == "hitung_rute":
            if r.get("ok"):
                baris.append(f"Rute terpendek {r.get('start')} ke {r.get('goal')}: {' → '.join(r.get('path', []))}, "
                             f"sejauh {r.get('biaya_meter')} meter ({r.get('algoritma', '-')}).")
            else:
                baris.append(f"Rute tidak dapat dihitung: {r.get('pesan')} {r.get('saran')}")
        elif nama == "buat_jadwal_shift" and r.get("ok"):
            awal = f"Permintaan {jadwal_gagal[0][0].get('slot_per_shift')} staf per shift tidak layak " \
                   f"({jadwal_gagal[0][1].get('pesan')}); " if jadwal_gagal else ""
            baris.append(f"{awal}jadwal {len(r.get('jadwal', []))} shift berhasil disusun dengan "
                         f"{args.get('slot_per_shift')} staf per shift.")
        elif nama == "periksa_aturan_forklift" and r.get("ok"):
            baris.append("Semua shift memiliki operator forklift." if r.get("patuh") else
                         f"Pemeriksaan aturan forklift: {r.get('jumlah_melanggar')} dari {r.get('jumlah_shift_diperiksa')} "
                         "shift belum memiliki operator forklift.")
        elif nama == "cari_dokumen" and r.get("ok") is not False:
            p = _potongan_relevan(pertanyaan, r)
            if p:
                is_cold = any(
                    res.get("cold") for n2, _, res in selesai if n2 == "cek_stok" and res.get("ok")
                )
                kalimat_list = [
                    k.strip() for k in re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", p.get("teks", "")).strip())
                    if k.strip()
                ]
                if is_cold:
                    kalimat_list.sort(
                        key=lambda k: (0 if ("chilled" in k.lower() or "2" in k and "8" in k) else 1)
                    )
                dipilih = kalimat_list[:2] if kalimat_list else [_kalimat_awal(p.get("teks", ""))]
                sitasi = f"[{p.get('doc_id')}, {p.get('bab')}]"
                baris.append(" ".join(f"{k} {sitasi}" for k in dipilih))
    if not baris and any(n == "buat_jadwal_shift" for n, _, _ in selesai) and jadwal_gagal:
        baris.append(f"Jadwal tidak dapat disusun: {jadwal_gagal[-1][1].get('pesan')} {jadwal_gagal[-1][1].get('saran')}")
    return "\n\n".join(baris) if baris else agent_core.REFUSAL_SENTENCE


def skrip_demo(contents: List[Any], tools: List[Any], system_prompt: str) -> LLMResponse:
    """Skrip FakeLLM untuk mode demo: memilih alat dari kata kunci pertanyaan, memanggil alat
    sungguhan, lalu menjawab dari hasil alat dan potongan dokumen yang benar-benar diambil
    (sitasi selalu berasal dari potongan itu). Hanya untuk demo tanpa kuota; bukan pengganti LLM."""
    pertanyaan, selesai = _giliran_terakhir(contents)
    thought = "Mode demo: alat dipilih dari kata kunci pertanyaan, tanpa model bahasa."
    if not selesai:
        return LLMResponse(thought=thought, tool_calls=_rencana_awal(pertanyaan, contents))

    nama = [n for n, _, _ in selesai]
    gagal = [(a, r) for n, a, r in selesai if n == "buat_jadwal_shift" and r.get("ok") is False
             and r.get("kode") == "TIDAK_LAYAK"]
    if gagal and nama.count("buat_jadwal_shift") == 1 and int(gagal[0][0].get("slot_per_shift", 1)) > 1:
        kurang = int(gagal[0][0]["slot_per_shift"]) - 1
        return LLMResponse(thought=thought, tool_calls=[ToolCall("buat_jadwal_shift", {
            "alasan": f"Permintaan tidak layak; saya coba {kurang} staf per shift (perbaikan terdekat).",
            "n_hari": gagal[0][0].get("n_hari", 5), "slot_per_shift": kurang})])
    jadwal_ok = [r for n, _, r in selesai if n == "buat_jadwal_shift" and r.get("ok")]
    if jadwal_ok and "periksa_aturan_forklift" not in nama:
        lanjut = [ToolCall("periksa_aturan_forklift", {
            "alasan": "Saya perlu memeriksa apakah jadwal memenuhi aturan operator forklift.",
            "jadwal": jadwal_ok[-1]["jadwal"]})]
        if "cari_dokumen" not in nama:
            lanjut.append(ToolCall("cari_dokumen", {
                "alasan": "Saya perlu kebijakan penjadwalan yang mengatur operator forklift.",
                "kueri": "kebijakan penjadwalan shift operator forklift KEB-01"}))
        return LLMResponse(thought=thought, tool_calls=lanjut)
    return LLMResponse(text=_susun_jawaban(pertanyaan, selesai))


def buat_llm_demo() -> FakeLLM:
    llm = FakeLLM(skrip_demo)
    llm.model = MODEL_DEMO  # dicatat pada AgentResult.model dan transkrip
    return llm


# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------

class AgentRuntime:
    """Pemilik tunggal koneksi MCP, retriever, dan pemilihan LLM untuk dashboard."""

    def __init__(
        self,
        *,
        mode: Optional[str] = None,
        mcp_target: Any = None,
        rag_fn: Optional[Callable[..., Dict[str, Any]]] = None,
        kb_loader: Optional[Callable[[], Any]] = None,
        llm: Any = None,
        model: Optional[str] = None,
        transcripts_dir: Optional[Path] = None,
        batas_giliran_detik: float = BATAS_GILIRAN_DETIK,
        jejak_log: Any = None,
    ) -> None:
        """
        mode: "demo" memaksa FakeLLM; selain itu Gemini bila GEMINI_API_KEY ada (SWA_MODE=demo juga memaksa demo).
        mcp_target: path server (bawaan src/mcp_server.py), objek FastMCP, transport, atau fungsi pembuat target.
        rag_fn / kb_loader: pencarian dokumen dan pemuat retriever (bawaan kb_tool); diganti pada tes.
        llm: klien LLM bawaan runtime; bila None dipilih otomatis menurut mode.
        """
        load_dotenv()
        self._mcp_target = mcp_target if mcp_target is not None else agent_core.DEFAULT_MCP_SERVER_PATH
        self._rag_fn = rag_fn or kb_tool.cari_dokumen
        self._kb_loader = kb_loader or kb_tool.get_retriever
        self._kb_bawaan = kb_loader is None
        self._dir_transkrip = Path(transcripts_dir) if transcripts_dir else DIR_TRANSKRIP_DASHBOARD
        self._batas_giliran = batas_giliran_detik
        self._jejak_log = jejak_log  # observabilitas.JejakLog; None berarti tidak mencatat log jejak

        kunci = bool(os.getenv("GEMINI_API_KEY"))
        diminta = (mode or os.getenv("SWA_MODE") or "").strip().lower()
        self._llm_default: Any = llm
        if llm is not None:
            self._mode = "demo" if isinstance(llm, FakeLLM) else "gemini"
        else:
            self._mode = "demo" if diminta == "demo" or not kunci else "gemini"
        self._model_diminta = model
        self._kunci_tersedia = kunci

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._klien: Any = None
        self._tools: Optional[List[Any]] = None
        self._keadaan = "belum_mulai"          # belum_mulai | berjalan | berhenti
        self._kunci_siklus = threading.Lock()  # start/shutdown
        self._kunci_ask = threading.Lock()     # satu pertanyaan pada satu waktu
        self._kunci_status = threading.Lock()  # melindungi kamus status
        self._future_aktif: Optional[concurrent.futures.Future] = None
        self._siap = threading.Event()  # True setelah MCP dan basis pengetahuan selesai diinisialisasi
        self._future_mulai: Optional[concurrent.futures.Future] = None
        self._giliran: Dict[str, int] = {}
        self._sejak_runtime: Optional[str] = None
        self._mcp: Dict[str, Any] = {"status": "belum_mulai", "tools": [], "count": 0, "sejak": None,
                                     "galat_terakhir": None}
        self._kb: Dict[str, Any] = {"status": "belum_mulai", "jumlah_dokumen": None, "jumlah_chunk": None,
                                    "model_embedding": None, "galat_terakhir": None}
        self._alat: Dict[str, Dict[str, Any]] = {}
        self._total_ms: Dict[str, int] = {}
        self._startup: Dict[str, int] = {}
        self._mulai_hitung = 0.0
        self._llm_info = self._info_llm()

    # ------------------------------------------------------------------ status

    def _info_llm(self) -> Dict[str, Any]:
        if self._mode == "demo":
            model = getattr(self._llm_default, "model", None) or MODEL_DEMO
        else:
            model = (getattr(self._llm_default, "model", None) or self._model_diminta
                     or os.getenv("GEMINI_MODEL") or DEFAULT_MODEL)
        return {"mode": self._mode, "model": model, "kunci_tersedia": self._kunci_tersedia}

    def _info_llm_terkini(self) -> Dict[str, Any]:
        """Info model ditambah mode stream dan jumlah jalur cadangan bila kliennya mencatatnya."""
        info = dict(self._llm_info)
        cadangan = getattr(self._llm_default, "jumlah_cadangan", None)
        if self._mode == "gemini" and isinstance(cadangan, int):
            info.update(cadangan=cadangan, stream=getattr(self._llm_default, "mode_stream", "auto"))
        return info

    def status(self) -> Dict[str, Any]:
        """Status siap tampil (salinan); tidak pernah melempar exception."""
        try:
            with self._kunci_status:
                return copy.deepcopy({
                    "runtime": {"status": self._keadaan, "sejak": self._sejak_runtime,
                                "siap": self._siap.is_set(), "sedang_menjawab": self._kunci_ask.locked()},
                    "mcp": self._mcp,
                    "kb": self._kb,
                    "llm": self._info_llm_terkini(),
                    "alat": self._alat,
                    "startup_ms": self._startup,
                })
        except Exception as exc:  # pragma: no cover - pengaman terakhir
            log.exception("status() gagal")
            return {"runtime": {"status": "error", "galat_terakhir": _ringkas_galat(exc)},
                    "mcp": {}, "kb": {}, "llm": {}, "alat": {}, "startup_ms": {}}

    def _set(self, bagian: Dict[str, Any], **nilai: Any) -> None:
        with self._kunci_status:
            bagian.update(nilai)

    def _catat_alat(self, nama: str, ok: bool, durasi_ms: Optional[int]) -> None:
        with self._kunci_status:
            s = self._alat.setdefault(nama, {"dipanggil": 0, "gagal": 0, "durasi_terakhir_ms": None, "rata2_ms": None})
            s["dipanggil"] += 1
            s["gagal"] += 0 if ok else 1
            if durasi_ms is not None:
                s["durasi_terakhir_ms"] = durasi_ms
                self._total_ms[nama] = self._total_ms.get(nama, 0) + durasi_ms
                s["rata2_ms"] = round(self._total_ms[nama] / s["dipanggil"], 1)

    # ------------------------------------------------------------ siklus hidup

    def start(self, *, tunggu: bool = True) -> Dict[str, Any]:
        """Memulai runtime (idempoten) dan mengembalikan status. Tidak melempar exception.

        tunggu=True menunggu MCP dan basis pengetahuan selesai dimuat (bisa beberapa menit pada
        pemuatan dingin). tunggu=False langsung kembali: inisialisasi berjalan di latar, status() menampilkan
        kemajuannya, tunggu_siap() menunggu selesai, dan ask() yang datang lebih dulu dijawab dengan
        pesan "masih disiapkan" alih-alih menggantung."""
        try:
            with self._kunci_siklus:
                if self._keadaan != "belum_mulai":
                    return self.status()
                mulai = time.perf_counter()
                self._loop = asyncio.new_event_loop()
                siap = threading.Event()
                self._thread = threading.Thread(target=self._jalankan_loop, args=(siap,), daemon=True,
                                                name="agent-runtime")
                self._thread.start()
                siap.wait(10)
                self._startup["thread_loop_ms"] = _ms(mulai)
                with self._kunci_status:
                    self._keadaan, self._sejak_runtime = "berjalan", _sekarang()
                    self._mcp["status"] = "connecting"
                    self._kb["status"] = "memuat"
                catatan_llm = None
                if self._mode == "gemini" and self._llm_default is None:
                    try:
                        self._llm_default = GeminiClient(model=self._model_diminta)
                    except Exception as exc:
                        log.exception("GeminiClient gagal dibuat; beralih ke mode demo")
                        self._mode, catatan_llm = "demo", _ringkas_galat(exc)
                info_llm = self._info_llm()
                if catatan_llm:
                    info_llm["catatan"] = f"Klien Gemini gagal dibuat, memakai mode demo ({catatan_llm})"
                with self._kunci_status:
                    self._llm_info = info_llm
                atexit.register(self.shutdown)
            self._mulai_hitung = mulai
            masa_depan = asyncio.run_coroutine_threadsafe(self._inisialisasi(), self._loop)
            self._future_mulai = masa_depan
            if tunggu:
                masa_depan.result()
        except Exception as exc:
            log.exception("start() gagal")
            self._set(self._mcp, status="error", galat_terakhir=_ringkas_galat(exc))
            self._siap.set()
        return self.status()

    async def _inisialisasi(self) -> None:
        try:
            await self._mulai_async()
        except Exception as exc:  # pragma: no cover - tiap tahap sudah menangkap galatnya sendiri
            log.exception("Inisialisasi runtime gagal")
            self._set(self._mcp, status="error", galat_terakhir=_ringkas_galat(exc))
        finally:
            self._set(self._startup, total_ms=_ms(self._mulai_hitung))
            self._siap.set()

    def tunggu_siap(self, timeout: Optional[float] = None) -> bool:
        """Menunggu inisialisasi selesai (berhasil atau tidak); True bila selesai sebelum timeout."""
        return self._siap.wait(timeout)

    def _jalankan_loop(self, siap: threading.Event) -> None:
        loop = self._loop
        asyncio.set_event_loop(loop)
        loop.call_soon(siap.set)
        try:
            loop.run_forever()
        finally:
            try:
                loop.run_until_complete(loop.shutdown_asyncgens())
                try:  # Python 3.12+: jangan menunggu panggilan model yang sedang menggantung tanpa batas
                    loop.run_until_complete(loop.shutdown_default_executor(timeout=BATAS_TUTUP_DETIK))
                except TypeError:
                    loop.run_until_complete(loop.shutdown_default_executor())
            except Exception:
                log.exception("Penutupan loop runtime tidak rapi")
            loop.close()

    def _submit(self, coro: Any, timeout: Optional[float]) -> Any:
        loop = self._loop
        if loop is None or not loop.is_running():
            coro.close()
            raise RuntimeError("Event loop runtime tidak berjalan.")
        return asyncio.run_coroutine_threadsafe(coro, loop).result(timeout)

    async def _mulai_async(self) -> None:
        await asyncio.gather(self._tahap_mcp(), self._tahap_kb_async())

    async def _tahap_kb_async(self) -> None:
        """Memuat basis pengetahuan di thread daemon sendiri (bukan executor bawaan), supaya shutdown
        atau Ctrl+C saat pemuatan model yang lama tidak menunggu pemuatan itu selesai."""
        loop = asyncio.get_running_loop()
        selesai = loop.create_future()

        def kerja() -> None:
            try:
                self._tahap_kb()
            finally:
                try:
                    loop.call_soon_threadsafe(lambda: selesai.done() or selesai.set_result(None))
                except RuntimeError:  # loop sudah ditutup (runtime dihentikan sebelum pemuatan selesai)
                    pass

        threading.Thread(target=kerja, daemon=True, name="agent-runtime-kb").start()
        await selesai

    async def _tahap_mcp(self) -> None:
        mulai = time.perf_counter()
        await self._sambung(ulang=False, pancar=lambda _e: None)
        self._set(self._startup, mcp_ms=_ms(mulai))

    def _tahap_kb(self) -> None:
        try:
            mulai = time.perf_counter()
            retriever = self._kb_loader()
            self._set(self._startup, kb_muat_ms=_ms(mulai))
            info = self._info_kb(retriever)
            mulai = time.perf_counter()
            self._rag_fn(KATA_PEMANASAN)  # memanaskan model embedding dan indeks
            self._set(self._startup, kb_pemanasan_ms=_ms(mulai))
            self._set(self._kb, status="siap", galat_terakhir=None, **info)
        except Exception as exc:
            log.exception("Memuat basis pengetahuan gagal")
            self._set(self._kb, status="error", galat_terakhir=_ringkas_galat(exc))

    def _info_kb(self, retriever: Any) -> Dict[str, Any]:
        info: Dict[str, Any] = {"jumlah_dokumen": None, "jumlah_chunk": None, "model_embedding": None}
        try:
            indeks = getattr(retriever, "index", None)
            info["jumlah_chunk"] = indeks.count()
            metadata = indeks.collection.get(include=["metadatas"])["metadatas"]
            info["jumlah_dokumen"] = len({m.get("doc_id") for m in metadata if m})
        except Exception:
            log.warning("Info jumlah dokumen/chunk tidak tersedia", exc_info=True)
        try:
            info["model_embedding"] = (kb_config.KBConfig.load(kb_config.KB_CONFIG_PATH).model_name
                                       if self._kb_bawaan else getattr(retriever, "model_name", None))
        except Exception:
            log.warning("Nama model embedding tidak tersedia", exc_info=True)
        return info

    def shutdown(self) -> None:
        """Menutup koneksi MCP dan loop dengan rapi (idempoten; juga dipanggil lewat atexit)."""
        with self._kunci_siklus:
            if self._keadaan == "belum_mulai":
                self._keadaan = "berhenti"
                return
            if self._keadaan == "berhenti":
                return
            with self._kunci_status:
                self._keadaan = "berhenti"
            self._siap.set()
            try:
                atexit.unregister(self.shutdown)
            except Exception:
                pass
            aktif = self._future_aktif
            if aktif is not None:
                aktif.cancel()  # menghentikan pertanyaan yang sedang berjalan
            mulai_fut = self._future_mulai
            if mulai_fut is not None and not mulai_fut.done():
                mulai_fut.cancel()  # inisialisasi yang masih berjalan dibatalkan dan ditunggu sampai selesai
                batas = time.monotonic() + BATAS_TUTUP_DETIK + 5
                while not mulai_fut.done() and time.monotonic() < batas:
                    time.sleep(0.02)
            try:
                self._submit(self._tutup_klien(), timeout=BATAS_TUTUP_DETIK + 2)
            except Exception:
                log.exception("Menutup klien MCP gagal")
            self._set(self._mcp, status="berhenti", tools=[], count=0)
            loop, thread = self._loop, self._thread
            if loop is not None:
                loop.call_soon_threadsafe(loop.stop)
            if thread is not None:
                thread.join(timeout=BATAS_TUTUP_DETIK + 5)

    def __enter__(self) -> "AgentRuntime":
        self.start()
        return self

    def __exit__(self, *_exc: Any) -> None:
        self.shutdown()

    # --------------------------------------------------------------------- MCP

    def _buat_target(self) -> Any:
        target = self._mcp_target
        if isinstance(target, (str, Path)):
            return agent_core._siapkan_target(target)
        if callable(target) and not hasattr(target, "connect"):  # fungsi pembuat target
            return target()
        return target

    async def _tutup_klien(self) -> None:
        klien, self._klien = self._klien, None
        if klien is not None:
            mulai = time.perf_counter()
            try:
                await asyncio.wait_for(klien.close(), BATAS_TUTUP_DETIK)
                log.info("Klien MCP ditutup (%d ms)", _ms(mulai))
            except Exception as exc:
                log.warning("Klien MCP lama tidak tertutup rapi setelah %d ms: %s", _ms(mulai), _ringkas_galat(exc))

    async def _sambung(self, *, ulang: bool, pancar: EventCallback) -> bool:
        """Membuka koneksi MCP baru dan memuat daftar alat. Mengembalikan True bila berhasil."""
        status = "reconnecting" if ulang else "connecting"
        self._set(self._mcp, status=status)
        pancar({"type": "mcp_status", "status": status})
        await self._tutup_klien()
        klien = None
        mulai = time.perf_counter()
        try:
            klien = Client(self._buat_target())
            await asyncio.wait_for(klien.__aenter__(), BATAS_SAMBUNG_DETIK)
            tools = list(await asyncio.wait_for(klien.list_tools(), BATAS_DAFTAR_ALAT_DETIK))
            log.info("Koneksi MCP %s tersambung (%d ms)", status, _ms(mulai))
        except asyncio.CancelledError:
            if klien is not None:  # dibatalkan saat membuka koneksi (mis. shutdown): jangan tinggalkan setengah terbuka
                try:
                    await asyncio.wait_for(asyncio.shield(klien.close()), BATAS_TUTUP_DETIK)
                except BaseException:
                    pass
            raise
        except Exception as exc:
            if klien is not None:
                try:
                    await asyncio.wait_for(klien.close(), BATAS_TUTUP_DETIK)
                except Exception:
                    pass
            log.warning("Koneksi MCP gagal: %s", _ringkas_galat(exc))
            self._set(self._mcp, status="error", tools=[], count=0, galat_terakhir=_ringkas_galat(exc))
            pancar({"type": "mcp_status", "status": "error", "detail": type(exc).__name__})
            return False
        self._klien, self._tools = klien, tools
        nama = [t.name for t in tools]
        with self._kunci_status:
            self._mcp.update(status="connected", tools=nama, count=len(nama), sejak=_sekarang(),
                             galat_terakhir=None)
            for n in ["cari_dokumen", *nama]:
                self._alat.setdefault(n, {"dipanggil": 0, "gagal": 0, "durasi_terakhir_ms": None, "rata2_ms": None})
        pancar({"type": "mcp_status", "status": "connected", "count": len(nama), "tools": nama})
        return True

    async def _pastikan_mcp(self, pancar: EventCallback) -> bool:
        if self._mcp["status"] == "connected" and self._klien is not None:
            mulai = time.perf_counter()
            hidup = await agent_core._koneksi_hidup(self._klien)
            log.info("Pemeriksaan koneksi MCP: hidup=%s (%d ms)", hidup, _ms(mulai))
            if hidup:
                return True
        return await self._sambung(ulang=True, pancar=pancar)  # satu kali percobaan sambung ulang

    def putuskan_koneksi(self) -> None:
        """Memutus koneksi MCP tanpa mengubah status (untuk uji pemulihan): `ask` berikutnya
        mendeteksi koneksi mati dan menyambung ulang otomatis."""
        async def putus() -> None:
            if self._klien is not None:
                await self._klien.close()

        try:
            self._submit(putus(), timeout=BATAS_TUTUP_DETIK + 2)
        except Exception:
            log.exception("putuskan_koneksi gagal")

    # --------------------------------------------------------------------- tanya

    def _pembungkus_event(self, on_event: Optional[EventCallback]) -> EventCallback:
        def pancar(event: Dict[str, Any]) -> None:
            try:
                if event.get("type") == "tool_end":
                    self._catat_alat(str(event.get("action")), bool(event.get("ok")), event.get("duration_ms"))
            except Exception:
                log.exception("Memperbarui statistik alat gagal")
            if on_event is not None:
                try:
                    on_event(event)
                except Exception:
                    log.exception("on_event gagal untuk peristiwa %s", event.get("type"))

        return pancar

    def _hasil_galat(self, question: str, alasan_berhenti: str, pesan: str, saran: str,
                     pancar: EventCallback, mulai: float, llm: Any = None) -> AgentResult:
        hasil = AgentResult(
            question=question, answer=pesan, stopped_reason=alasan_berhenti, citations_valid=True,
            trace=[TraceStep(step=1, thought=None, observation=galat(alasan_berhenti, pesan, saran))],
            model=getattr(llm, "model", None) or self._llm_info.get("model"), durasi_ms=_ms(mulai))
        pancar({"type": "run_start", "question": question, "model": hasil.model})
        pancar({"type": "answer_final", "text": pesan, "citations_valid": True, "citation_issues": [],
                "stopped_reason": alasan_berhenti})
        pancar({"type": "run_end", "stopped_reason": alasan_berhenti})
        return hasil

    def ask(
        self,
        question: str,
        *,
        history: Optional[Sequence[Dict[str, Any]]] = None,
        prior_chunks: Optional[List[Dict[str, Any]]] = None,
        on_event: Optional[EventCallback] = None,
        cancel_event: Optional[threading.Event] = None,
        llm: Any = None,
        sesi_id: Optional[str] = None,
    ) -> AgentResult:
        """Menjalankan satu pertanyaan; boleh dipanggil dari thread mana pun, satu per satu
        (pemanggil lain menunggu). Selalu mengembalikan AgentResult, tidak pernah melempar exception."""
        mulai = time.perf_counter()
        pancar = self._pembungkus_event(on_event)
        try:
            return self._ask(question, history, prior_chunks, pancar, cancel_event, llm, mulai, sesi_id)
        except Exception as exc:
            log.exception("ask() gagal tak terduga")
            return self._hasil_galat(
                question, "GALAT_RUNTIME", "Maaf, terjadi gangguan pada layanan agen. Silakan coba lagi.",
                f"Detail teknis: {_ringkas_galat(exc)}", pancar, mulai)

    def _ask(self, question: str, history: Any, prior_chunks: Any, pancar: EventCallback,
             cancel_event: Optional[threading.Event], llm: Any, mulai: float,
             sesi_id: Optional[str] = None) -> AgentResult:
        tidak_aktif = ("GALAT_RUNTIME", "Layanan agen belum berjalan atau sudah dihentikan.",
                       "Jalankan ulang aplikasi lalu coba lagi.")
        if self._keadaan != "berjalan":
            return self._hasil_galat(question, *tidak_aktif, pancar, mulai)
        if not self._siap.is_set():
            return self._hasil_galat(
                question, "GALAT_RUNTIME",
                "Sistem masih disiapkan (menyambungkan alat dan memuat basis pengetahuan). Coba lagi sebentar lagi.",
                "Lihat status alat di dashboard; pertanyaan dapat diajukan setelah semuanya siap.", pancar, mulai)
        with self._kunci_ask:
            if self._keadaan != "berjalan":
                return self._hasil_galat(question, *tidak_aktif, pancar, mulai)
            if not self._submit(self._pastikan_mcp(pancar), timeout=BATAS_SAMBUNG_DETIK + BATAS_DAFTAR_ALAT_DETIK + 15):
                return self._hasil_galat(
                    question, "GALAT_MCP", agent_core.PESAN_GALAT["GALAT_MCP"],
                    "Periksa bahwa server alat dapat dijalankan, lalu ajukan pertanyaan lagi.", pancar, mulai)

            llm_pakai = llm or (buat_llm_demo() if self._mode == "demo" else self._llm_default)
            coro = agent_core.run_agent_async(
                question, llm_pakai, mcp_client=self._klien, mcp_tools=self._tools, rag_fn=self._rag_fn,
                history=history, prior_chunks=prior_chunks, on_event=pancar, cancel_event=cancel_event,
                jejak_log=self._jejak_log, sesi_id=sesi_id)
            future = asyncio.run_coroutine_threadsafe(coro, self._loop)
            self._future_aktif = future
            try:
                hasil = future.result(self._batas_giliran)
            except concurrent.futures.TimeoutError:
                future.cancel()
                return self._hasil_galat(
                    question, "GALAT_RUNTIME",
                    f"Maaf, pertanyaan melewati batas waktu {round(self._batas_giliran)} detik dan dihentikan.",
                    "Coba pertanyaan yang lebih singkat.", pancar, mulai, llm_pakai)
            except concurrent.futures.CancelledError:
                return self._hasil_galat(question, *tidak_aktif, pancar, mulai, llm_pakai)
            finally:
                self._future_aktif = None
            if hasil.stopped_reason == "GALAT_MCP":
                # Koneksi mati di tengah pertanyaan: tandai agar pertanyaan berikutnya menyambung ulang.
                self._set(self._mcp, status="error", galat_terakhir="Koneksi ke server alat terputus saat pertanyaan berjalan.")
            return hasil

    # ---------------------------------------------------------------- transkrip

    def simpan_transkrip(self, result: AgentResult, sesi_id: str) -> Optional[Tuple[Path, Path]]:
        """Menyimpan transkrip .json dan .md ke results/transcripts/dashboard/ dengan nama unik
        `<sesi>_g<nomor giliran>`. Mengembalikan (json, md), atau None bila gagal."""
        aman = re.sub(r"[^A-Za-z0-9_-]", "_", str(sesi_id))[:60] or "sesi"
        with self._kunci_status:
            self._giliran[aman] = nomor = self._giliran.get(aman, 0) + 1
        try:
            return save_transcript(result, output_dir=self._dir_transkrip, prefix=f"{aman}_g{nomor:03d}")
        except Exception:
            log.exception("Menyimpan transkrip gagal")
            return None
