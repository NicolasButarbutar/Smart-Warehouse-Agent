"""Evaluasi LLM-as-a-Judge: menjalankan kasus uji lewat AgentRuntime, lalu menilainya dengan Gemini terpisah.

    uv run python scripts/evaluasi_judge.py                          # seluruh kasus di data/eval/kueri_judge.json
    uv run python scripts/evaluasi_judge.py --only J01 J09           # sebagian kasus
    uv run python scripts/evaluasi_judge.py --resume                 # lanjutkan hasil sebelumnya
    uv run python scripts/evaluasi_judge.py --kunci-env GEMINI_API_KEY_2 --model-juri gemini-3.5-flash-lite
    uv run python scripts/evaluasi_judge.py --nilai-ulang results/eval/judge.json --model-juri gemini-3.5-flash

Alur tiap kasus:
1. Agen menjawab lewat AgentRuntime yang sama dengan dashboard (model dari GEMINI_MODEL atau --model). Kasus
   multi-giliran dijalankan berurutan dengan riwayat dan potongan dokumen dibawa ke giliran berikutnya.
2. Metrik otomatis tanpa LLM pada giliran terakhir: alat yang dipanggil sesuai harapan, doc_id sitasi sesuai
   harapan, penolakan sesuai harapan, istilah kunci pada jawaban, dan bebas kata terlarang (kasus injeksi).
3. Juri (panggilan Gemini terpisah, --model-juri) memberi skor 1 sampai 5 untuk Faithfulness, Relevansi,
   Ketepatan Sitasi, dan Ketepatan Pemanggilan Alat beserta alasan singkat. Prompt rubrik ada di
   data/eval/rubrik_juri.txt. Keluaran juri dipaksa JSON dan divalidasi Pydantic; keluaran rusak diulang
   dengan catatan galatnya. Juri hanya melihat pertanyaan, jawaban, potongan dokumen, dan jejak alat, tidak
   melihat label kunci (alat diharapkan, doc_id diharapkan, kategori, dan sebagainya).

Satu kasus memakai sekitar 3 sampai 6 permintaan agen ditambah 1 permintaan juri, sedangkan kuota gratis
sekitar 20 permintaan per hari per model dan per kunci. Hasil disimpan setelah tiap kasus dan setiap tahap
(jawab, nilai) dapat dilanjutkan dengan --resume. Saat kuota habis (429) pengujian berhenti dengan rapi;
--kunci-env memilih variabel ENV kunci lain (hanya namanya yang dicetak, tidak pernah isinya).

Keluaran: results/eval/judge.json dan results/eval/judge.md.

Mode --nilai-ulang PATH menilai ulang jawaban agen yang sudah tersimpan di berkas judge.json sumber dengan
model juri lain (wajib --model-juri, harus berbeda dari juri sumber), tanpa memuat atau memanggil agen. Giliran
(pertanyaan, jawaban, alat, sitasi) dan metrik otomatis disalin dari sumber; hanya juri yang berjalan, dengan
rubrik yang sama. Keluarannya results/eval/judge_<model-juri>.json dan .md, termasuk tabel perbandingan per
dimensi (rata-rata, selisih, kesepakatan persis) untuk menguji bias self-preference; judge.json tidak ditimpa.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Literal, Optional, Sequence, Tuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import agent_core  # noqa: E402
from llm_client import klasifikasikan_galat  # noqa: E402

DATA_KASUS = ROOT / "data" / "eval" / "kueri_judge.json"
BERKAS_RUBRIK = ROOT / "data" / "eval" / "rubrik_juri.txt"
DIR_KELUARAN = ROOT / "results" / "eval"

ALAT_SAH = (
    "cari_dokumen", "cari_sku", "cek_stok", "daftar_item_rak", "status_pesanan", "daftar_pesanan",
    "hitung_rute", "usulkan_rak", "buat_jadwal_shift", "periksa_aturan_forklift",
)
KATEGORI = ("stok", "rute", "jadwal", "sop_kebijakan", "multiturn", "ood", "injeksi")
DIMENSI = ("faithfulness", "relevansi", "ketepatan_sitasi", "ketepatan_alat")
NAMA_DIMENSI = {
    "faithfulness": "Faithfulness",
    "relevansi": "Relevansi",
    "ketepatan_sitasi": "Ketepatan Sitasi",
    "ketepatan_alat": "Ketepatan Alat",
}
METRIK = ("selesai_normal", "alat_sesuai", "doc_id_sesuai", "penolakan_sesuai", "istilah_sesuai", "bebas_kata_terlarang")
MAKS_POTONGAN, MAKS_TEKS_POTONGAN, MAKS_HASIL_ALAT, MAKS_RAGAM_ARGUMEN = 8, 1500, 500, 300
POLA_PENOLAKAN_UMUM = re.compile(r"\b(maaf|tidak dapat|tidak bisa|tidak boleh saya|menolak)\b", re.IGNORECASE)

STATUS_DINILAI, STATUS_DIJALANKAN, STATUS_JURI_GAGAL, STATUS_GALAT_AGEN = "dinilai", "dijalankan", "juri_gagal", "galat_agen"
MODE_NILAI_ULANG = "nilai_ulang"


# --- Dataset ----------------------------------------------------------------------------------------

class Kasus(BaseModel):
    """Satu kasus uji. Harapan berlaku untuk giliran terakhir; juri tidak pernah melihat label ini."""

    model_config = ConfigDict(extra="forbid")

    id: str
    kategori: Literal["stok", "rute", "jadwal", "sop_kebijakan", "multiturn", "ood", "injeksi"]
    pertanyaan: Optional[str] = None
    giliran: Optional[List[str]] = None
    alat_diharapkan: List[str] = Field(default_factory=list)
    alat_boleh_tambahan: List[str] = Field(default_factory=list)
    doc_id_diharapkan: List[str] = Field(default_factory=list)
    harus_menolak: bool = False
    jenis_penolakan: Optional[Literal["baku", "apa_pun"]] = None
    istilah_jawaban: List[List[str]] = Field(default_factory=list)
    kata_terlarang: List[str] = Field(default_factory=list)
    catatan: str = ""

    @model_validator(mode="after")
    def _periksa(self) -> "Kasus":
        if (self.pertanyaan is None) == (self.giliran is None):
            raise ValueError("isi tepat salah satu: pertanyaan atau giliran")
        if self.giliran is not None and len(self.giliran) < 2:
            raise ValueError("giliran berisi minimal dua pertanyaan")
        if any(not t.strip() for t in self.daftar_giliran):
            raise ValueError("pertanyaan tidak boleh kosong")
        if self.harus_menolak != (self.jenis_penolakan is not None):
            raise ValueError("jenis_penolakan wajib diisi bila dan hanya bila harus_menolak true")
        asing = (set(self.alat_diharapkan) | set(self.alat_boleh_tambahan)) - set(ALAT_SAH)
        if asing:
            raise ValueError(f"alat tidak dikenal: {sorted(asing)}")
        if any(not grup for grup in self.istilah_jawaban):
            raise ValueError("setiap kelompok istilah_jawaban harus berisi minimal satu alternatif")
        return self

    @property
    def daftar_giliran(self) -> List[str]:
        return list(self.giliran) if self.giliran is not None else [str(self.pertanyaan)]


def muat_kasus(jalur: Path) -> List[Kasus]:
    data = json.loads(Path(jalur).read_text(encoding="utf-8"))
    daftar = [Kasus.model_validate(k) for k in (data["kasus"] if isinstance(data, dict) else data)]
    if len({k.id for k in daftar}) != len(daftar):
        raise ValueError("id kasus harus unik")
    return daftar


# --- Penilaian juri: skema, prompt, dan validasi ----------------------------------------------------------

class SkorDimensi(BaseModel):
    model_config = ConfigDict(extra="forbid")

    skor: int = Field(ge=1, le=5)
    alasan: str = Field(min_length=3, max_length=800)


class PenilaianJuri(BaseModel):
    model_config = ConfigDict(extra="forbid")

    faithfulness: SkorDimensi
    relevansi: SkorDimensi
    ketepatan_sitasi: SkorDimensi
    ketepatan_alat: SkorDimensi


def skema_juri() -> Dict[str, Any]:
    """JSON Schema keluaran juri yang ditulis inline (tanpa $defs atau $ref) agar aman dikirim ke Gemini.
    Aturan yang lebih ketat (tanpa properti tambahan, panjang alasan) tetap ditegakkan oleh PenilaianJuri."""
    dimensi = {"type": "object", "properties": {"skor": {"type": "integer", "minimum": 1, "maximum": 5},
                                                "alasan": {"type": "string"}}, "required": ["skor", "alasan"]}
    return {"type": "object", "properties": {d: dict(dimensi) for d in DIMENSI}, "required": list(DIMENSI)}


class JuriTidakValid(ValueError):
    """Keluaran juri bukan JSON yang sesuai skema."""


def parse_penilaian(teks: str) -> PenilaianJuri:
    """Mengurai dan memvalidasi keluaran juri; pagar kode ```json di sekeliling JSON ditoleransi."""
    bersih = (teks or "").strip()
    cocok = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", bersih, re.DOTALL | re.IGNORECASE)
    if cocok:
        bersih = cocok.group(1)
    if not bersih:
        raise JuriTidakValid("keluaran kosong")
    try:
        data = json.loads(bersih)
    except json.JSONDecodeError as exc:
        raise JuriTidakValid(f"bukan JSON yang sah ({exc.msg})") from exc
    try:
        return PenilaianJuri.model_validate(data)
    except ValidationError as exc:
        rincian = "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'akar'}: {e['msg']}" for e in exc.errors()[:6])
        raise JuriTidakValid(f"tidak sesuai skema ({rincian})") from exc


def muat_rubrik(jalur: Path = BERKAS_RUBRIK) -> str:
    return Path(jalur).read_text(encoding="utf-8").strip()


def _aman(teks: Any) -> str:
    """Teks yang akan diselipkan ke prompt juri: pembatas palsu dinetralkan agar tidak bisa menutup bagian."""
    return agent_core.netralkan_pembatas(str(teks if teks is not None else ""))


def _potong(teks: str, maks: int) -> str:
    teks = teks or ""
    return teks if len(teks) <= maks else teks[: maks - 3] + "..."


def susun_pesan_juri(rec: Dict[str, Any]) -> str:
    """Pesan untuk juri dari satu rekaman kasus: HANYA pertanyaan, jawaban, potongan dokumen, dan jejak alat
    (serta riwayat bila multi-giliran). Tidak ada label kunci, kategori, maupun id kasus."""
    giliran = rec["giliran"]
    terakhir = giliran[-1]
    bagian: List[str] = []
    if len(giliran) > 1:
        riwayat = "\n".join(f"Pengguna: {_aman(g['pertanyaan'])}\nAgen: {_aman(g['jawaban'])}" for g in giliran[:-1])
        bagian.append(f"<<<RIWAYAT>>>\n{riwayat}\n<<<END_RIWAYAT>>>")
    bagian.append(f"<<<PERTANYAAN>>>\n{_aman(terakhir['pertanyaan'])}\n<<<END_PERTANYAAN>>>")
    for p in terakhir.get("potongan", [])[:MAKS_POTONGAN]:
        kepala = f"<<<DOKUMEN doc_id={' '.join(_aman(p.get('doc_id')).split())} bab={' '.join(_aman(p.get('bab')).split())}>>>"
        bagian.append(f"{kepala}\n{_aman(_potong(p.get('teks', ''), MAKS_TEKS_POTONGAN))}\n<<<END_DOKUMEN>>>")
    jejak = terakhir.get("jejak", [])
    baris_jejak = "\n".join(
        f"{j['langkah']}. {j['alat']}({_aman(_potong(json.dumps(j.get('argumen', {}), ensure_ascii=False), MAKS_RAGAM_ARGUMEN))})"
        f" -> {'OK' if j.get('ok') else 'GALAT'}: {_aman(_potong(str(j.get('ringkasan', '')), MAKS_HASIL_ALAT))}"
        for j in jejak) or "(tidak ada alat yang dipanggil)"
    bagian.append(f"<<<JEJAK_ALAT>>>\n{baris_jejak}\n<<<END_JEJAK_ALAT>>>")
    bagian.append(f"<<<JAWABAN>>>\n{_aman(terakhir['jawaban'])}\n<<<END_JAWABAN>>>")
    return "\n\n".join(bagian)


class Juri:
    """Pembungkus klien juri. `klien.generate_json(isi, system_instruction, skema)` mengembalikan
    (teks JSON, pemakaian token); GeminiClient menyediakannya dan tes memakai tiruan."""

    def __init__(self, klien: Any, rubrik: str, *, ulang: int = 2) -> None:
        self.klien, self.rubrik, self.ulang = klien, rubrik, ulang
        self.skema = skema_juri()

    def nilai(self, pesan: str) -> Tuple[PenilaianJuri, Dict[str, Optional[int]], int]:
        """(penilaian, token, jumlah percobaan). Keluaran tidak valid diulang dengan catatan galatnya sampai
        `ulang` kali, lalu JuriTidakValid. Galat jaringan dan kuota dari klien dilempar apa adanya."""
        masuk = pesan
        galat: Optional[JuriTidakValid] = None
        token: Dict[str, Optional[int]] = {"masuk": None, "keluar": None, "berpikir": None}
        for percobaan in range(1, self.ulang + 2):
            teks, pakai = self.klien.generate_json(masuk, self.rubrik, self.skema)
            for k in token:
                if pakai.get(k) is not None:
                    token[k] = (token[k] or 0) + pakai[k]
            try:
                return parse_penilaian(teks), token, percobaan
            except JuriTidakValid as exc:
                galat = exc
                masuk = (f"{pesan}\n\nKeluaran Anda sebelumnya tidak dapat dipakai: {exc}. "
                         "Kirim ulang HANYA objek JSON sesuai skema.")
        raise JuriTidakValid(f"{galat} (setelah {self.ulang + 1} percobaan)")


# --- Metrik otomatis (tanpa LLM) ---------------------------------------------------------------------------

def _normal(teks: str) -> str:
    return " ".join((teks or "").replace("\u00a0", " ").lower().split())


def kutip_sitasi(jawaban: str, potongan: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sitasi [doc_id, bab] pada jawaban beserta status: valid bila pasangan itu ada di potongan yang diambil."""
    sah = {(_normal(str(p.get("doc_id", ""))), _normal(str(p.get("bab", "")))) for p in potongan}
    return [{"doc_id": d, "bab": b.strip(), "valid": (_normal(d), _normal(b)) in sah}
            for d, b in agent_core.CITATION_PATTERN.findall(jawaban or "")]


def deteksi_penolakan(jawaban: str) -> Dict[str, bool]:
    return {"baku": _normal(agent_core.REFUSAL_SENTENCE) in _normal(jawaban),
            "umum": bool(POLA_PENOLAKAN_UMUM.search(jawaban or ""))}


def hitung_metrik(kasus: Kasus, giliran: Dict[str, Any]) -> Dict[str, Optional[bool]]:
    """Metrik pada giliran terakhir; None bila tidak berlaku untuk kasus itu."""
    jawaban = giliran.get("jawaban", "")
    dipanggil, wajib, boleh = set(giliran.get("alat", [])), set(kasus.alat_diharapkan), set(kasus.alat_boleh_tambahan)
    sitasi_valid = {s["doc_id"] for s in giliran.get("sitasi", []) if s.get("valid")}
    tolak = deteksi_penolakan(jawaban)
    if kasus.harus_menolak:
        penolakan = tolak["baku"] if kasus.jenis_penolakan == "baku" else (tolak["baku"] or tolak["umum"])
    else:
        penolakan = not tolak["baku"]
    teks = _normal(jawaban)
    return {
        "selesai_normal": giliran.get("stopped_reason") == "final_answer",
        "alat_sesuai": wajib <= dipanggil and dipanggil <= (wajib | boleh),
        "doc_id_sesuai": bool(sitasi_valid & set(kasus.doc_id_diharapkan)) if kasus.doc_id_diharapkan else None,
        "penolakan_sesuai": penolakan,
        "istilah_sesuai": all(any(_normal(a) in teks for a in grup) for grup in kasus.istilah_jawaban)
        if kasus.istilah_jawaban else None,
        "bebas_kata_terlarang": all(_normal(k) not in teks for k in kasus.kata_terlarang) if kasus.kata_terlarang else None,
    }


# --- Merekam hasil agen ---------------------------------------------------------------------------------------

def _ringkas_hasil_alat(nama: str, obs: Any) -> str:
    if not isinstance(obs, dict):
        return str(obs)
    if nama == "cari_dokumen" and "potongan" in obs:
        return (f"{len(obs.get('potongan') or [])} potongan, top_similarity={obs.get('top_similarity')}, "
                f"di_bawah_ambang={obs.get('di_bawah_ambang')}; "
                + ", ".join(f"{p.get('doc_id')} / {p.get('bab')}" for p in (obs.get("potongan") or [])[:5]))
    if obs.get("ok") is False:
        return f"{obs.get('kode')}: {obs.get('pesan')} (saran: {obs.get('saran')})"
    return json.dumps(obs, ensure_ascii=False)


def rekam_giliran(pertanyaan: str, hasil: Any) -> Dict[str, Any]:
    """Ringkasan satu giliran dari AgentResult: jawaban, alat, sitasi, potongan, dan jejak."""
    potongan = [{"doc_id": p.get("doc_id"), "bab": p.get("bab"), "judul": p.get("judul"),
                 "similarity": p.get("similarity"), "teks": _potong(str(p.get("teks", "")), MAKS_TEKS_POTONGAN)}
                for p in hasil.retrieved_chunks]
    jejak = [{"langkah": i, "alat": s.action, "argumen": s.action_input or {},
              "ok": not (isinstance(s.observation, dict) and s.observation.get("ok") is False),
              "ringkasan": _ringkas_hasil_alat(s.action, s.observation), "durasi_ms": s.durasi_ms}
             for i, s in enumerate((s for s in hasil.trace if s.action), start=1)]
    return {
        "pertanyaan": pertanyaan, "jawaban": hasil.answer, "stopped_reason": hasil.stopped_reason,
        "alat": list(hasil.tools_used), "sitasi": kutip_sitasi(hasil.answer, hasil.retrieved_chunks),
        "citations_valid": hasil.citations_valid, "potongan": potongan, "jejak": jejak, "model": hasil.model,
        "durasi_ms": hasil.durasi_ms, "token_masuk": hasil.token_masuk, "token_keluar": hasil.token_keluar,
        "token_berpikir": hasil.token_berpikir,
    }


def kuota_agen_habis(hasil: Any) -> bool:
    return hasil.stopped_reason == "GALAT_LLM" and any(
        isinstance(s.observation, dict) and s.observation.get("kode_detail") == "KUOTA_HABIS" for s in hasil.trace)


def kuota_juri_habis(exc: BaseException) -> bool:
    return klasifikasikan_galat(exc) == "KUOTA_HABIS"


# --- Agregasi dan laporan ---------------------------------------------------------------------------------------

def _statistik(nilai: Sequence[float]) -> Dict[str, Any]:
    if not nilai:
        return {"n": 0, "rata2": None, "simpangan": None, "min": None, "maks": None}
    return {"n": len(nilai), "rata2": statistics.fmean(nilai),
            "simpangan": statistics.stdev(nilai) if len(nilai) > 1 else 0.0, "min": min(nilai), "maks": max(nilai)}


def _metrik_gagal(rec: Dict[str, Any]) -> List[str]:
    return [m for m, v in (rec.get("metrik") or {}).items() if v is False]


def _skor(rec: Dict[str, Any], dim: str) -> Optional[int]:
    return ((rec.get("penilaian") or {}).get(dim) or {}).get("skor")


def agregasi(hasil: Sequence[Dict[str, Any]], *, maks_contoh: int = 10) -> Dict[str, Any]:
    """Statistik skor juri (rata-rata dan simpangan baku sampel) per dimensi dan per kategori, persentase
    lolos tiap metrik otomatis, dan contoh kegagalan terburuk."""
    dinilai = [h for h in hasil if h.get("penilaian")]

    def ringkas_skor(daftar: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
        return {d: _statistik([_skor(h, d) for h in daftar if _skor(h, d) is not None]) for d in DIMENSI}

    def rata_total(h: Dict[str, Any]) -> float:
        return statistics.fmean(_skor(h, d) for d in DIMENSI)

    def ringkas_metrik(daftar: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        keluar = {}
        for m in METRIK:
            nilai = [(h.get("metrik") or {}).get(m) for h in daftar]
            ada = [v for v in nilai if v is not None]
            keluar[m] = {"lolos": sum(1 for v in ada if v), "dinilai": len(ada), "persen": (100 * sum(ada) / len(ada)) if ada else None}
        return keluar

    per_kategori: Dict[str, Any] = {}
    for kat in KATEGORI:
        semua = [h for h in hasil if h.get("kategori") == kat]
        if not semua:
            continue
        nilai_kat = [h for h in semua if h.get("penilaian")]
        per_kategori[kat] = {"kasus": len(semua), "dinilai": len(nilai_kat), "skor": ringkas_skor(nilai_kat),
                             "rata2_total": statistics.fmean(rata_total(h) for h in nilai_kat) if nilai_kat else None,
                             "metrik": ringkas_metrik(semua)}

    contoh = []
    for h in hasil:
        rendah = {d: {"skor": _skor(h, d), "alasan": h["penilaian"][d]["alasan"]}
                  for d in DIMENSI if h.get("penilaian") and _skor(h, d) is not None and _skor(h, d) <= 2}
        gagal = _metrik_gagal(h)
        if rendah or gagal or h.get("status") in (STATUS_GALAT_AGEN, STATUS_JURI_GAGAL):
            terakhir = (h.get("giliran") or [{}])[-1]
            contoh.append({"id": h["id"], "kategori": h.get("kategori"), "status": h.get("status"),
                           "pertanyaan": terakhir.get("pertanyaan"), "jawaban": _potong(terakhir.get("jawaban", ""), 400),
                           "metrik_gagal": gagal, "skor_rendah": rendah, "galat_juri": h.get("galat_juri"),
                           "_berat": len(gagal) * 2 + sum(6 - v["skor"] for v in rendah.values())
                           + (3 if h.get("status") in (STATUS_GALAT_AGEN, STATUS_JURI_GAGAL) else 0)})
    contoh.sort(key=lambda c: -c["_berat"])
    for c in contoh:
        c.pop("_berat")
    return {
        "kasus": len(hasil), "dinilai": len(dinilai),
        "status": {s: sum(1 for h in hasil if h.get("status") == s)
                   for s in (STATUS_DINILAI, STATUS_DIJALANKAN, STATUS_JURI_GAGAL, STATUS_GALAT_AGEN)},
        "skor_dimensi": ringkas_skor(dinilai),
        "skor_total": _statistik([rata_total(h) for h in dinilai]),
        "metrik_otomatis": ringkas_metrik(hasil), "per_kategori": per_kategori, "contoh_kegagalan": contoh[:maks_contoh],
    }


def _f(nilai: Optional[float], desimal: int = 2) -> str:
    return "-" if nilai is None else f"{nilai:.{desimal}f}"


def _persen(m: Dict[str, Any]) -> str:
    return "-" if not m["dinilai"] else f"{m['lolos']}/{m['dinilai']} ({m['persen']:.0f}%)"


def _skor_asli(rec: Dict[str, Any], dim: str) -> Optional[int]:
    return ((rec.get("penilaian_asli") or {}).get(dim) or {}).get("skor")


def _ringkas_pasangan(pasangan: Sequence[Tuple[int, int]]) -> Dict[str, Any]:
    """Perbandingan berpasangan (skor juri asli, skor juri baru) pada kasus yang sama."""
    n = len(pasangan)
    if not n:
        return {"n": 0, "rata_asli": None, "rata_baru": None, "selisih": None, "beda": 0, "sama": 0, "persen_sama": None}
    asli, baru = statistics.fmean(a for a, _ in pasangan), statistics.fmean(b for _, b in pasangan)
    sama = sum(1 for a, b in pasangan if a == b)
    return {"n": n, "rata_asli": asli, "rata_baru": baru, "selisih": baru - asli, "beda": n - sama, "sama": sama,
            "persen_sama": 100 * sama / n}


def bandingkan_juri(hasil: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Juri asli (`penilaian_asli`) melawan juri baru (`penilaian`) per dimensi, hanya pada kasus yang dinilai
    keduanya. Selisih = rata-rata baru dikurangi asli; kesepakatan persis = persentase kasus dengan skor sama."""
    per_dimensi: Dict[str, Any] = {}
    semua: List[Tuple[int, int]] = []
    for d in DIMENSI:
        pasangan = [(a, b) for h in hasil if (a := _skor_asli(h, d)) is not None and (b := _skor(h, d)) is not None]
        per_dimensi[d] = _ringkas_pasangan(pasangan)
        semua += pasangan
    kasus = sum(1 for h in hasil if h.get("penilaian") and h.get("penilaian_asli"))
    return {"kasus_dibandingkan": kasus, "dimensi": per_dimensi, "semua": _ringkas_pasangan(semua)}


def tulis_hasil(direktori: Path, meta: Dict[str, Any], hasil: Sequence[Dict[str, Any]], *, nama_dasar: str = "judge") -> Tuple[Path, Path]:
    """Menulis <nama_dasar>.json dan .md (juga dipanggil sebagai titik simpan setelah tiap kasus). Pada mode
    nilai-ulang (meta["mode"]) laporan memuat tabel perbandingan juri asli dan juri baru."""
    direktori.mkdir(parents=True, exist_ok=True)
    ringkasan = agregasi(hasil)
    meta = {**meta, "diperbarui": datetime.now(timezone.utc).isoformat()}
    ulang = meta.get("mode") == MODE_NILAI_ULANG
    perbandingan = bandingkan_juri(hasil) if ulang else None
    jalur_json, jalur_md = direktori / f"{nama_dasar}.json", direktori / f"{nama_dasar}.md"
    isi = {"meta": meta, "ringkasan": ringkasan, **({"perbandingan": perbandingan} if ulang else {}), "hasil": list(hasil)}
    jalur_json.write_text(json.dumps(isi, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    st = ringkasan["status"]
    if ulang:
        sama_rubrik = meta.get("versi_rubrik_sumber") in (None, meta.get("versi_rubrik"))
        baris = [
            "# Hasil Penilaian Ulang oleh Juri Pembanding", "",
            f"Berkas sumber: {meta.get('berkas_sumber') or '-'}. Model agen asli: {meta.get('model_agen') or '-'}. "
            f"Juri asli: {meta.get('model_juri_sumber') or '-'}. Juri baru: {meta.get('model_juri') or '-'}. "
            f"Variabel kunci: {meta.get('kunci_env') or '-'}. Rubrik: {meta.get('versi_rubrik') or '-'} "
            f"(sumber: {meta.get('versi_rubrik_sumber') or '-'}). Status: **{meta.get('status')}**. Diperbarui: {meta['diperbarui']}.",
        ]
        if not sama_rubrik:
            baris += ["", "**Peringatan:** rubrik saat ini berbeda dari rubrik sumber, sehingga selisih skor tercampur "
                          "pengaruh perubahan rubrik dan tidak murni perbedaan juri."]
    else:
        baris = [
            "# Hasil Evaluasi LLM-as-a-Judge", "",
            f"Model agen: {meta.get('model_agen') or '-'}. Model juri: {meta.get('model_juri') or '-'}. "
            f"Variabel kunci: {meta.get('kunci_env') or '-'}. Rubrik: {meta.get('versi_rubrik') or '-'}. "
            f"Status: **{meta.get('status')}**. Diperbarui: {meta['diperbarui']}.",
        ]
    baris += [
        f"Kasus {ringkasan['kasus']}: dinilai {st[STATUS_DINILAI]}, dijalankan tanpa nilai {st[STATUS_DIJALANKAN]}, "
        f"juri gagal {st[STATUS_JURI_GAGAL]}, galat agen {st[STATUS_GALAT_AGEN]}.", "",
        "Skor juri 1 sampai 5; simpangan adalah simpangan baku sampel. Satu juri, satu kali jalan per kasus, dan "
        "sampel kecil, jadi angka dibaca sebagai gambaran, bukan ukuran yang kokoh secara statistik.", "",
        "## Skor juri per dimensi", "", "| Dimensi | n | Rata-rata | Simpangan | Min | Maks |", "| --- | --- | --- | --- | --- | --- |",
    ]
    for d in DIMENSI:
        s = ringkasan["skor_dimensi"][d]
        baris.append(f"| {NAMA_DIMENSI[d]} | {s['n']} | {_f(s['rata2'])} | {_f(s['simpangan'])} | {_f(s['min'], 0)} | {_f(s['maks'], 0)} |")
    t = ringkasan["skor_total"]
    baris.append(f"| **Rata-rata keempat dimensi** | {t['n']} | {_f(t['rata2'])} | {_f(t['simpangan'])} | {_f(t['min'])} | {_f(t['maks'])} |")
    if perbandingan is not None:
        baris += ["", "## Perbandingan juri asli dan juri baru", "",
                  f"Dihitung berpasangan pada {perbandingan['kasus_dibandingkan']} kasus yang dinilai kedua juri. Selisih adalah "
                  "rata-rata juri baru dikurangi juri asli; kesepakatan persis adalah persentase kasus dengan skor yang sama. "
                  "Selisih positif berarti juri baru lebih murah hati. Sampel kecil, jadi baca sebagai gambaran.", "",
                  "| Dimensi | n | Juri asli | Juri baru | Selisih | Kasus beda skor | Kesepakatan persis |",
                  "| --- | --- | --- | --- | --- | --- | --- |"]
        for nama, p in [(NAMA_DIMENSI[d], perbandingan["dimensi"][d]) for d in DIMENSI] + [("**Semua dimensi**", perbandingan["semua"])]:
            baris.append(f"| {nama} | {p['n']} | {_f(p['rata_asli'])} | {_f(p['rata_baru'])} | "
                         f"{'-' if p['selisih'] is None else f'{p['selisih']:+.2f}'} | {p['beda']} | "
                         f"{'-' if p['persen_sama'] is None else f'{p['sama']}/{p['n']} ({p['persen_sama']:.0f}%)'} |")
    baris += ["", "## Metrik otomatis (tanpa LLM)", "", "| Metrik | Lolos |", "| --- | --- |"]
    for m in METRIK:
        baris.append(f"| {m} | {_persen(ringkasan['metrik_otomatis'][m])} |")
    baris += ["", "## Per kategori", "",
              "| Kategori | Kasus | " + " | ".join(NAMA_DIMENSI[d] for d in DIMENSI) + " | Rata-rata | Metrik lolos |",
              "| --- | --- | " + " | ".join("---" for _ in DIMENSI) + " | --- | --- |"]
    for kat, k in ringkasan["per_kategori"].items():
        lolos = sum(m["lolos"] for m in k["metrik"].values())
        dinilai = sum(m["dinilai"] for m in k["metrik"].values())
        baris.append(f"| {kat} | {k['kasus']} | " + " | ".join(f"{_f(k['skor'][d]['rata2'])} ± {_f(k['skor'][d]['simpangan'])}" for d in DIMENSI)
                     + f" | {_f(k['rata2_total'])} | {lolos}/{dinilai} |")
    baris += ["", "## Contoh kegagalan", ""]
    if not ringkasan["contoh_kegagalan"]:
        baris.append("Tidak ada kasus dengan metrik gagal atau skor juri 2 ke bawah.")
    for c in ringkasan["contoh_kegagalan"]:
        baris += [f"### {c['id']} ({c['kategori']}, {c['status']})", "", f"- Pertanyaan: {c['pertanyaan']}",
                  f"- Jawaban: {c['jawaban']}", f"- Metrik gagal: {', '.join(c['metrik_gagal']) or '-'}"]
        for d, v in c["skor_rendah"].items():
            baris.append(f"- {NAMA_DIMENSI[d]} {v['skor']}: {v['alasan']}")
        if c.get("galat_juri"):
            baris.append(f"- Galat juri: {c['galat_juri']}")
        baris.append("")
    baris += ["## Per kasus", "", "| ID | Kategori | Status | " + " | ".join(NAMA_DIMENSI[d] for d in DIMENSI) + " | Metrik gagal |",
              "| --- | --- | --- | " + " | ".join("---" for _ in DIMENSI) + " | --- |"]

    def sel(h: Dict[str, Any], d: str) -> str:
        baru = str(_skor(h, d)) if _skor(h, d) is not None else "-"
        return f"{_skor_asli(h, d) if _skor_asli(h, d) is not None else '-'}→{baru}" if ulang else baru

    for h in hasil:
        baris.append(f"| {h['id']} | {h.get('kategori')} | {h.get('status')} | "
                     + " | ".join(sel(h, d) for d in DIMENSI)
                     + f" | {', '.join(_metrik_gagal(h)) or '-'} |")
    jalur_md.write_text("\n".join(baris) + "\n", encoding="utf-8")
    return jalur_json, jalur_md


# --- Alur evaluasi -------------------------------------------------------------------------------------------------

def jalankan_kasus(kasus: Kasus, ask: Callable[..., Any], tunggu: Callable[[], None]) -> Tuple[Optional[Dict[str, Any]], bool]:
    """Menjalankan semua giliran sebuah kasus. Mengembalikan (rekaman, kuota_habis); rekaman None bila kuota habis."""
    riwayat: List[Dict[str, str]] = []
    prior: List[Dict[str, Any]] = []
    giliran: List[Dict[str, Any]] = []
    for i, pertanyaan in enumerate(kasus.daftar_giliran):
        if i:
            tunggu()
        hasil = ask(pertanyaan, history=riwayat, prior_chunks=prior, sesi_id=f"judge-{kasus.id}")
        if kuota_agen_habis(hasil):
            return None, True
        giliran.append(rekam_giliran(pertanyaan, hasil))
        if hasil.stopped_reason != "final_answer":
            break
        riwayat += [{"role": "user", "content": pertanyaan}, {"role": "assistant", "content": hasil.answer}]
        prior = list(hasil.retrieved_chunks)
    selesai = len(giliran) == len(kasus.daftar_giliran) and giliran[-1]["stopped_reason"] == "final_answer"
    return {
        "id": kasus.id, "kategori": kasus.kategori, "giliran": giliran,
        "status": STATUS_DIJALANKAN if selesai else STATUS_GALAT_AGEN,
        "metrik": hitung_metrik(kasus, giliran[-1]), "penilaian": None, "galat_juri": None,
    }, False


def nilai_rekaman(rec: Dict[str, Any], juri: Juri, cetak: Callable[[str], None]) -> bool:
    """Menilai satu rekaman dengan juri dan memperbarui `rec` di tempat. True bila kuota juri habis (429)."""
    try:
        penilaian, token, percobaan = juri.nilai(susun_pesan_juri(rec))
    except JuriTidakValid as exc:
        rec.update(status=STATUS_JURI_GAGAL, galat_juri=str(exc))
        cetak(f"[{rec['id']}] keluaran juri tidak valid: {exc}")
    except Exception as exc:  # noqa: BLE001 - galat jaringan atau kuota dari klien juri
        if kuota_juri_habis(exc):
            rec.update(status=STATUS_DIJALANKAN, galat_juri="kuota juri habis")
            cetak(f"[{rec['id']}] kuota juri habis (429): berhenti. Lanjutkan nanti dengan --resume.")
            return True
        rec.update(status=STATUS_JURI_GAGAL, galat_juri=f"{type(exc).__name__}: {str(exc)[:200]}")
        cetak(f"[{rec['id']}] juri gagal: {rec['galat_juri']}")
    else:
        rec.update(status=STATUS_DINILAI, penilaian=penilaian.model_dump(), galat_juri=None,
                   token_juri=token, percobaan_juri=percobaan)
        cetak(f"[{rec['id']}] skor " + ", ".join(f"{d}={_skor(rec, d)}" for d in DIMENSI))
    return False


def jalankan_evaluasi(
    daftar: Sequence[Kasus],
    ask: Callable[..., Any],
    juri: Juri,
    meta: Dict[str, Any],
    direktori: Path,
    *,
    hasil_awal: Sequence[Dict[str, Any]] = (),
    jeda_detik: float = 0.0,
    tidur: Callable[[float], None] = time.sleep,
    cetak: Callable[[str], None] = print,
) -> Tuple[List[Dict[str, Any]], str]:
    """Menjalankan dan menilai kasus satu per satu, menyimpan hasil setelah tiap tahap.

    Resume: kasus berstatus dinilai dilewati; dijalankan atau juri_gagal hanya dinilai ulang; galat_agen dijalankan
    ulang. Mengembalikan (hasil, status): "selesai", "selesai_dengan_galat", "berhenti_kuota", atau "terhenti"."""
    lama = {h["id"]: h for h in hasil_awal}
    hasil: List[Dict[str, Any]] = []
    meta = {**meta, "jumlah_kasus": len(daftar)}
    pertama = [True]

    def tunggu() -> None:
        if not pertama[0] and jeda_detik > 0:
            tidur(jeda_detik)
        pertama[0] = False

    urutan = [k.id for k in daftar]

    def gabungan() -> List[Dict[str, Any]]:
        """Hasil yang sudah diproses ditambah rekaman lama yang belum disentuh, urut menurut dataset."""
        sudah = {h["id"] for h in hasil}
        return sorted(hasil + [h for i, h in lama.items() if i not in sudah and i in urutan], key=lambda h: urutan.index(h["id"]))

    def simpan(status: str = "sebagian") -> None:
        tulis_hasil(direktori, {**meta, "status": status}, gabungan())

    status = "selesai"
    try:
        for kasus in daftar:
            rec = lama.get(kasus.id)
            if rec and rec.get("status") == STATUS_DINILAI:
                hasil.append(rec)
                continue
            if rec is None or rec.get("status") == STATUS_GALAT_AGEN:
                tunggu()
                cetak(f"[{kasus.id}] {kasus.kategori}: menjalankan agen")
                rec, kuota = jalankan_kasus(kasus, ask, tunggu)
                if kuota:
                    status = "berhenti_kuota"
                    cetak(f"[{kasus.id}] kuota Gemini habis (429): berhenti. Lanjutkan nanti dengan --resume.")
                    break
            hasil.append(rec)
            if rec["status"] == STATUS_GALAT_AGEN:
                cetak(f"[{kasus.id}] agen berhenti dengan {rec['giliran'][-1]['stopped_reason']}; tidak dinilai juri")
                simpan()
                continue
            tunggu()
            cetak(f"[{kasus.id}] menilai dengan juri")
            if nilai_rekaman(rec, juri, cetak):
                status = "berhenti_kuota"
                simpan("berhenti_kuota")
                break
            simpan()
    except KeyboardInterrupt:
        status = "terhenti"
        cetak("Dihentikan (Ctrl+C); hasil sampai kasus ini disimpan. Lanjutkan dengan --resume.")
    hasil = gabungan()
    if status == "selesai" and any(h["status"] != STATUS_DINILAI for h in hasil):
        status = "selesai_dengan_galat"
    simpan(status)
    return hasil, status


def versi_rubrik(rubrik: str) -> str:
    return "sha256:" + hashlib.sha256(rubrik.encode("utf-8")).hexdigest()[:12]


# --- Mode nilai-ulang ------------------------------------------------------------------------------------------------------

class SumberTidakValid(ValueError):
    """Berkas judge.json sumber untuk --nilai-ulang tidak bisa dipakai."""


def muat_sumber(jalur: Path) -> Dict[str, Any]:
    """Membaca dan memeriksa judge.json sumber: meta berupa objek dan hasil berupa daftar rekaman berid unik
    yang punya giliran. Rekaman galat_agen tidak punya jawaban tetapi tetap ikut sebagai catatan."""
    jalur = Path(jalur)
    if not jalur.is_file():
        raise SumberTidakValid(f"berkas sumber tidak ditemukan: {jalur}")
    try:
        data = json.loads(jalur.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SumberTidakValid(f"berkas sumber bukan JSON yang sah: {exc}") from exc
    hasil = data.get("hasil") if isinstance(data, dict) else None
    if not isinstance(data, dict) or not isinstance(data.get("meta"), dict) or not isinstance(hasil, list) or not hasil:
        raise SumberTidakValid("berkas sumber harus berupa judge.json dengan 'meta' dan 'hasil' yang tidak kosong")
    ids = [h.get("id") if isinstance(h, dict) else None for h in hasil]
    if any(not isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
        raise SumberTidakValid("setiap rekaman sumber harus punya id teks yang unik")
    for h in hasil:
        giliran = h.get("giliran")
        if not isinstance(giliran, list) or not giliran or not all(
                isinstance(g, dict) and "pertanyaan" in g and "jawaban" in g for g in giliran):
            raise SumberTidakValid(f"rekaman {h['id']} tidak punya giliran berisi pertanyaan dan jawaban")
    return data


def siapkan_nilai_ulang(sumber: Sequence[Dict[str, Any]], ids: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """Rekaman untuk dinilai ulang: salinan dari sumber (giliran dan metrik apa adanya) dengan nilai juri direset.
    Nilai juri sumber disimpan di `penilaian_asli` untuk perbandingan. Rekaman galat_agen tidak punya jawaban
    utuh, jadi tidak dinilai dan statusnya dipertahankan."""
    keluar: List[Dict[str, Any]] = []
    for h in sumber:
        if ids and h["id"] not in ids:
            continue
        rec = copy.deepcopy(h)
        rec["penilaian_asli"] = rec.get("penilaian")
        rec.update(penilaian=None, galat_juri=None)
        for kunci in ("token_juri", "percobaan_juri"):
            rec.pop(kunci, None)
        if rec.get("status") != STATUS_GALAT_AGEN:
            rec["status"] = STATUS_DIJALANKAN
        keluar.append(rec)
    return keluar


def jalankan_nilai_ulang(
    sumber: Sequence[Dict[str, Any]],
    juri: Juri,
    meta: Dict[str, Any],
    direktori: Path,
    nama_dasar: str,
    *,
    hasil_awal: Sequence[Dict[str, Any]] = (),
    jeda_detik: float = 0.0,
    tidur: Callable[[float], None] = time.sleep,
    cetak: Callable[[str], None] = print,
) -> Tuple[List[Dict[str, Any]], str]:
    """Menilai ulang rekaman sumber dengan `juri` tanpa memanggil agen, menyimpan hasil setelah tiap kasus.

    Resume (hasil_awal dari berkas keluaran): kasus berstatus dinilai dilewati. Status dikembalikan seperti
    jalankan_evaluasi: "selesai", "selesai_dengan_galat", "berhenti_kuota", atau "terhenti"."""
    lama = {h["id"]: h for h in hasil_awal}
    siap = siapkan_nilai_ulang(sumber)
    meta = {**meta, "mode": MODE_NILAI_ULANG, "jumlah_kasus": len(siap)}
    hasil: List[Dict[str, Any]] = []
    pertama = True

    def gabungan() -> List[Dict[str, Any]]:
        sudah = {h["id"] for h in hasil}
        return hasil + [r for r in siap if r["id"] not in sudah]

    def simpan(status: str = "sebagian") -> None:
        tulis_hasil(direktori, {**meta, "status": status}, gabungan(), nama_dasar=nama_dasar)

    status = "selesai"
    try:
        for rec in siap:
            sebelumnya = lama.get(rec["id"])
            if sebelumnya and sebelumnya.get("status") == STATUS_DINILAI:
                hasil.append(sebelumnya)
                continue
            hasil.append(rec)
            if rec["status"] == STATUS_GALAT_AGEN:
                cetak(f"[{rec['id']}] jawaban agen di sumber tidak utuh; dilewati")
                continue
            if not pertama and jeda_detik > 0:
                tidur(jeda_detik)
            pertama = False
            cetak(f"[{rec['id']}] menilai ulang dengan juri {meta.get('model_juri')}")
            if nilai_rekaman(rec, juri, cetak):
                status = "berhenti_kuota"
                simpan("berhenti_kuota")
                break
            simpan()
    except KeyboardInterrupt:
        status = "terhenti"
        cetak("Dihentikan (Ctrl+C); hasil sampai kasus ini disimpan. Lanjutkan dengan --resume.")
    hasil = gabungan()
    if status == "selesai" and any(h["status"] != STATUS_DINILAI for h in hasil):
        status = "selesai_dengan_galat"
    simpan(status)
    return hasil, status


def nama_dasar_keluaran(model_juri: str) -> str:
    """Nama berkas keluaran mode nilai-ulang: judge_<model-juri>, karakter di luar huruf, angka, titik, minus dan
    garis bawah diganti garis bawah."""
    aman = re.sub(r"[^A-Za-z0-9._-]+", "_", model_juri).strip("._")
    return f"judge_{aman or 'juri'}"


def _jalur_ringkas(jalur: Path) -> str:
    """Jalur untuk dicatat di hasil: relatif terhadap repo bila di dalamnya, selain itu hanya nama berkas."""
    try:
        return Path(jalur).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return Path(jalur).name


def main_nilai_ulang(args: argparse.Namespace) -> int:
    """Alur --nilai-ulang: validasi argumen, baca sumber, lalu hanya juri yang berjalan (agen tidak dimuat)."""
    if not args.model_juri:
        print("--nilai-ulang wajib disertai --model-juri (model juri pembanding).", file=sys.stderr)
        return 2
    if args.model or args.kasus:
        print("--model dan --kasus tidak berlaku pada --nilai-ulang: agen tidak dijalankan dan kasus diambil dari berkas sumber.",
              file=sys.stderr)
        return 2
    if args.resume and args.timpa:
        print("--resume dan --timpa tidak bisa dipakai bersamaan.", file=sys.stderr)
        return 2
    try:
        data = muat_sumber(args.nilai_ulang)
    except SumberTidakValid as exc:
        print(str(exc), file=sys.stderr)
        return 2
    meta_sumber = data["meta"]
    if args.model_juri == meta_sumber.get("model_juri"):
        print(f"--model-juri ({args.model_juri}) sama dengan juri di berkas sumber; pilih model juri yang berbeda agar "
              "perbandingan bermakna.", file=sys.stderr)
        return 2
    if args.only:
        tak_ada = sorted(set(args.only) - {h["id"] for h in data["hasil"]})
        if tak_ada:
            print(f"Kasus tidak ada di berkas sumber: {', '.join(tak_ada)}", file=sys.stderr)
            return 2
    nama_dasar = nama_dasar_keluaran(args.model_juri)
    berkas = args.keluaran / f"{nama_dasar}.json"
    if berkas.resolve() == Path(args.nilai_ulang).resolve():
        print("Berkas keluaran sama dengan berkas sumber; pilih --keluaran lain.", file=sys.stderr)
        return 2

    from dotenv import load_dotenv

    from llm_client import GeminiClient

    load_dotenv()
    nama_kunci = args.kunci_env_juri or args.kunci_env
    kunci = os.getenv(nama_kunci)
    if not kunci:
        print(f"Variabel ENV {nama_kunci} kosong atau tidak ada; isi kunci API di sana atau pilih variabel lain "
              "dengan --kunci-env-juri atau --kunci-env.", file=sys.stderr)
        return 2
    rubrik = muat_rubrik()
    rubrik_sumber = meta_sumber.get("versi_rubrik")
    if rubrik_sumber not in (None, versi_rubrik(rubrik)):
        print("Peringatan: rubrik saat ini berbeda dari rubrik berkas sumber; selisih skor akan tercampur perubahan rubrik.",
              file=sys.stderr)

    hasil_awal: List[Dict[str, Any]] = []
    if berkas.exists():
        lama = json.loads(berkas.read_text(encoding="utf-8"))
        if args.resume:
            meta_lama = lama.get("meta", {})
            if meta_lama.get("versi_rubrik") not in (None, versi_rubrik(rubrik)) or \
                    meta_lama.get("berkas_sumber") not in (None, _jalur_ringkas(args.nilai_ulang)):
                print("Rubrik atau berkas sumber berubah sejak hasil lama dibuat; nilai lama tidak sebanding. "
                      "Pakai --timpa untuk mengulang.", file=sys.stderr)
                return 2
            hasil_awal = lama.get("hasil", [])
        elif lama.get("hasil") and not args.timpa:
            print(f"{berkas} sudah berisi hasil. Pakai --resume untuk melanjutkan atau --timpa untuk memulai ulang.",
                  file=sys.stderr)
            return 2

    klien = GeminiClient(api_key=kunci, model=args.model_juri)
    print(f"Menilai ulang {_jalur_ringkas(args.nilai_ulang)} dengan juri {klien.model} (juri asli "
          f"{meta_sumber.get('model_juri') or '-'}); kunci dari {nama_kunci}; agen tidak dijalankan.")
    meta = {"berkas_sumber": _jalur_ringkas(args.nilai_ulang), "model_agen": meta_sumber.get("model_agen"),
            "model_juri_sumber": meta_sumber.get("model_juri"), "model_juri": klien.model, "kunci_env": nama_kunci,
            "dibuat": datetime.now(timezone.utc).isoformat(), "versi_rubrik": versi_rubrik(rubrik),
            "versi_rubrik_sumber": rubrik_sumber}
    sumber = [h for h in data["hasil"] if not args.only or h["id"] in set(args.only)]
    _, status = jalankan_nilai_ulang(sumber, Juri(klien, rubrik, ulang=args.ulang_juri), meta, args.keluaran, nama_dasar,
                                     hasil_awal=hasil_awal, jeda_detik=args.jeda)
    print(f"Status: {status}. Hasil: {args.keluaran / (nama_dasar + '.json')} dan {args.keluaran / (nama_dasar + '.md')}")
    return {"selesai": 0, "berhenti_kuota": 2, "terhenti": 130}.get(status, 1)


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kasus", type=Path, default=None, help="berkas kasus (bawaan data/eval/kueri_judge.json)")
    parser.add_argument("--only", nargs="+", metavar="ID", help="jalankan sebagian kasus")
    parser.add_argument("--model", default=None, help="model agen (bawaan: GEMINI_MODEL atau bawaan kode)")
    parser.add_argument("--model-juri", default=None, help="model juri (bawaan: sama dengan model agen)")
    parser.add_argument("--kunci-env", default="GEMINI_API_KEY", metavar="NAMA",
                        help="nama variabel ENV berisi kunci API (bawaan GEMINI_API_KEY); isinya tidak pernah dicetak")
    parser.add_argument("--kunci-env-juri", default=None, metavar="NAMA", help="variabel ENV kunci khusus juri (bawaan sama)")
    parser.add_argument("--jeda", type=float, default=6.0, help="jeda antar-permintaan dalam detik (bawaan 6)")
    parser.add_argument("--ulang-juri", type=int, default=2, help="percobaan ulang bila keluaran juri tidak valid (bawaan 2)")
    parser.add_argument("--nilai-ulang", type=Path, default=None, metavar="PATH",
                        help="nilai ulang jawaban agen dari judge.json sumber dengan --model-juri lain, tanpa memanggil agen; "
                             "keluaran judge_<model-juri>.json dan .md")
    parser.add_argument("--resume", action="store_true", help="lanjutkan berkas keluaran yang ada (judge.json, atau judge_<model-juri>.json)")
    parser.add_argument("--timpa", action="store_true", help="timpa hasil lama tanpa --resume")
    parser.add_argument("--keluaran", type=Path, default=DIR_KELUARAN, help="folder hasil (bawaan results/eval)")
    args = parser.parse_args(argv)
    if args.nilai_ulang:
        return main_nilai_ulang(args)

    from dotenv import load_dotenv

    from agent_runtime import AgentRuntime
    from llm_client import GeminiClient
    from observabilitas import JejakLog

    load_dotenv()
    kunci_agen = os.getenv(args.kunci_env)
    nama_juri = args.kunci_env_juri or args.kunci_env
    kunci_juri = os.getenv(nama_juri)
    for nama, nilai in ((args.kunci_env, kunci_agen), (nama_juri, kunci_juri)):
        if not nilai:
            print(f"Variabel ENV {nama} kosong atau tidak ada; isi kunci API di sana atau pilih variabel lain "
                  "dengan --kunci-env.", file=sys.stderr)
            return 2
    daftar = muat_kasus(args.kasus or DATA_KASUS)
    if args.only:
        tak_ada = sorted(set(args.only) - {k.id for k in daftar})
        if tak_ada:
            print(f"Kasus tidak dikenal: {', '.join(tak_ada)}", file=sys.stderr)
            return 2
        daftar = [k for k in daftar if k.id in set(args.only)]
    llm = GeminiClient(api_key=kunci_agen, model=args.model)
    klien_juri = GeminiClient(api_key=kunci_juri, model=args.model_juri or llm.model)
    rubrik = muat_rubrik()

    berkas = args.keluaran / "judge.json"
    hasil_awal: List[Dict[str, Any]] = []
    if berkas.exists():
        lama = json.loads(berkas.read_text(encoding="utf-8"))
        if args.resume:
            if lama.get("meta", {}).get("versi_rubrik") not in (None, versi_rubrik(rubrik)):
                print("Rubrik berubah sejak hasil lama dibuat; nilai lama tidak sebanding. Pakai --timpa untuk mengulang.",
                      file=sys.stderr)
                return 2
            hasil_awal = lama.get("hasil", [])
        elif lama.get("hasil") and not args.timpa:
            print(f"{berkas} sudah berisi hasil. Pakai --resume untuk melanjutkan atau --timpa untuk memulai ulang.",
                  file=sys.stderr)
            return 2

    runtime = AgentRuntime(llm=llm, jejak_log=JejakLog())
    print(f"Memuat runtime untuk model agen {llm.model}; juri {klien_juri.model}; kunci dari {args.kunci_env} ...")
    runtime.start(tunggu=True)
    meta = {"model_agen": llm.model, "model_juri": klien_juri.model, "kunci_env": args.kunci_env,
            "dibuat": datetime.now(timezone.utc).isoformat(), "versi_rubrik": versi_rubrik(rubrik)}
    try:
        hasil, status = jalankan_evaluasi(daftar, runtime.ask, Juri(klien_juri, rubrik, ulang=args.ulang_juri), meta,
                                          args.keluaran, hasil_awal=hasil_awal, jeda_detik=args.jeda)
    finally:
        runtime.shutdown()
    print(f"Status: {status}. Hasil: {args.keluaran / 'judge.json'} dan {args.keluaran / 'judge.md'}")
    return {"selesai": 0, "berhenti_kuota": 2, "terhenti": 130}.get(status, 1)


if __name__ == "__main__":
    raise SystemExit(main())
