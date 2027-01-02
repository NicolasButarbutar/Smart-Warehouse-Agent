"""Mengukur latensi agen dengan Gemini asli: p50 dan p95 per komponen dan end-to-end, token, dan estimasi biaya.

    uv run python scripts/ukur_latensi.py                    # seluruh kueri di data/eval/kueri_latensi.json
    uv run python scripts/ukur_latensi.py --n 5              # lima kueri pertama
    uv run python scripts/ukur_latensi.py --resume           # lanjutkan hasil sebelumnya (mis. setelah kuota habis)
    uv run python scripts/ukur_latensi.py --tarif-masuk 0.30 --tarif-keluar 2.50

Pengukuran memakai AgentRuntime yang sama dengan dashboard (koneksi MCP dan basis pengetahuan dimuat sekali
sebelum kueri pertama), jadi waktu start server dan pemuatan model tidak ikut terhitung. Waktu tiap komponen
dibaca dari log terstruktur (src/observabilitas.py): komponen llm (satu panggilan model), retrieval
(cari_dokumen), mcp (alat gudang), dan end-to-end (satu pertanyaan utuh).

Kuota gratis Gemini sekitar 20 permintaan per hari per model, dan satu kueri memakai 2 sampai 5 permintaan,
jadi seluruh kueri biasanya tidak muat dalam satu hari. Hasil disimpan setelah setiap kueri. Saat kuota habis
(429) atau Ctrl+C, pengujian berhenti dengan rapi dan dapat dilanjutkan dengan --resume.

Keluaran: results/eval/latensi.json dan results/eval/latensi.md.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

DATA_KUERI = ROOT / "data" / "eval" / "kueri_latensi.json"
DIR_KELUARAN = ROOT / "results" / "eval"

# --- Tarif (USD per 1.000.000 token) -------------------------------------------------------------
# Sumber: halaman harga resmi Gemini API, tabel "Standard" tingkat berbayar:
#   https://ai.google.dev/gemini-api/docs/pricing  (dialihkan ke https://aistudio.google.com/docs/pricing)
# Dibaca pada 2026-12-31 (halaman tidak mencantumkan tanggal pembaruan). Harga bisa berubah dan berbeda menurut
# tingkat layanan; PERIKSA ULANG di halaman itu sebelum memakai angka biaya sebagai acuan.
# - "keluar" sudah mencakup token berpikir (label halaman: "Output price (including thinking tokens)").
# - gemini-3.5-flash TIDAK tercantum pada halaman itu saat dibaca, jadi tarifnya dibiarkan kosong (None) untuk
#   diisi sendiri, atau berikan lewat --tarif-masuk dan --tarif-keluar. Tanpa tarif, biaya tidak dihitung.
TANGGAL_TARIF = "2026-12-31"
SUMBER_TARIF = "https://ai.google.dev/gemini-api/docs/pricing (Standard, berbayar)"
TARIF_PER_JUTA_TOKEN: Dict[str, Dict[str, Optional[float]]] = {
    "gemini-3.5-flash-lite": {"masuk": 0.30, "keluar": 2.50},
    "gemini-3.5-flash": {"masuk": None, "keluar": None},
}
STATUS_SELESAI, STATUS_GALAT, STATUS_KUOTA = "selesai", "galat", "kuota_habis"


# --- Perhitungan murni (diuji dengan data tiruan) ---------------------------------------------------

def persentil(nilai: Sequence[float], p: float) -> Optional[float]:
    """Persentil ke-p (0 sampai 100) dengan interpolasi linear antar-peringkat (sama dengan numpy.percentile);
    None bila tidak ada data."""
    if not 0 <= p <= 100:
        raise ValueError("p harus di antara 0 dan 100")
    urut = sorted(float(v) for v in nilai)
    if not urut:
        return None
    posisi = (len(urut) - 1) * p / 100
    bawah = int(posisi)
    atas = min(bawah + 1, len(urut) - 1)
    return urut[bawah] + (urut[atas] - urut[bawah]) * (posisi - bawah)


def ringkas_durasi(nilai: Sequence[float]) -> Dict[str, Any]:
    """Jumlah sampel, rata-rata, p50, p95, dan maksimum (ms); nilai None bila tidak ada sampel."""
    if not nilai:
        return {"n": 0, "rata2": None, "p50": None, "p95": None, "maks": None}
    return {"n": len(nilai), "rata2": sum(nilai) / len(nilai), "p50": persentil(nilai, 50),
            "p95": persentil(nilai, 95), "maks": max(nilai)}


def hitung_biaya(token_masuk: Optional[int], token_keluar: Optional[int], token_berpikir: Optional[int],
                 tarif: Optional[Dict[str, Optional[float]]]) -> Optional[float]:
    """Biaya USD satu kueri: masuk x tarif masuk + (keluar + berpikir) x tarif keluar, per 1.000.000 token.
    None bila tarif tidak lengkap."""
    if not tarif or tarif.get("masuk") is None or tarif.get("keluar") is None:
        return None
    return ((token_masuk or 0) * tarif["masuk"] + ((token_keluar or 0) + (token_berpikir or 0)) * tarif["keluar"]) / 1_000_000


def susun_hasil(kueri: Dict[str, Any], hasil: Any, rekaman: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Satu catatan pengukuran dari AgentResult dan baris log terstruktur giliran itu."""
    akhir = next((r for r in reversed(rekaman) if r.get("komponen") == "giliran"), {})
    kuota = hasil.stopped_reason == "GALAT_LLM" and any(
        isinstance(s.observation, dict) and s.observation.get("kode_detail") == "KUOTA_HABIS" for s in hasil.trace)
    status = STATUS_KUOTA if kuota else (STATUS_SELESAI if hasil.stopped_reason == "final_answer" else STATUS_GALAT)
    return {
        "id": kueri["id"], "kategori": kueri.get("kategori"), "pertanyaan": kueri["pertanyaan"], "status": status,
        "stopped_reason": hasil.stopped_reason, "model": hasil.model,
        "durasi_total_ms": akhir.get("durasi_ms", hasil.durasi_ms), "langkah": akhir.get("langkah"),
        "alat": list(hasil.tools_used), "jawaban_panjang": len(hasil.answer or ""),
        "token_masuk": hasil.token_masuk, "token_keluar": hasil.token_keluar, "token_berpikir": hasil.token_berpikir,
        "komponen": [{"komponen": r["komponen"], "nama": r.get("nama"), "durasi_ms": r.get("durasi_ms"),
                      "status": r.get("status")} for r in rekaman
                     if r.get("komponen") in ("llm", "retrieval", "mcp") and r.get("durasi_ms") is not None],
    }


def agregasi(hasil: Sequence[Dict[str, Any]], tarif: Optional[Dict[str, Optional[float]]] = None) -> Dict[str, Any]:
    """Statistik dari kueri berstatus selesai: durasi per komponen dan end-to-end, token, dan biaya."""
    sah = [h for h in hasil if h.get("status") == STATUS_SELESAI]
    per_komponen: Dict[str, List[float]] = {}
    for h in sah:
        for k in h.get("komponen", []):
            per_komponen.setdefault(k["komponen"], []).append(k["durasi_ms"])
            if k["komponen"] == "mcp" and k.get("nama"):
                per_komponen.setdefault(f"mcp:{k['nama']}", []).append(k["durasi_ms"])
    urutan = ["llm", "retrieval", "mcp"] + sorted(k for k in per_komponen if k.startswith("mcp:"))
    biaya = [hitung_biaya(h.get("token_masuk"), h.get("token_keluar"), h.get("token_berpikir"), tarif) for h in sah]
    biaya_ada = [b for b in biaya if b is not None]

    def rata(kunci: str) -> Optional[float]:
        nilai = [h.get(kunci) or 0 for h in sah]
        return sum(nilai) / len(nilai) if nilai else None

    return {
        "kueri_selesai": len(sah), "kueri_galat": sum(1 for h in hasil if h.get("status") == STATUS_GALAT),
        "kueri_kuota_habis": sum(1 for h in hasil if h.get("status") == STATUS_KUOTA),
        "end_to_end": ringkas_durasi([h["durasi_total_ms"] for h in sah if h.get("durasi_total_ms") is not None]),
        "komponen": {k: ringkas_durasi(per_komponen[k]) for k in urutan if k in per_komponen},
        "token_rata2": {"masuk": rata("token_masuk"), "keluar": rata("token_keluar"), "berpikir": rata("token_berpikir")},
        "biaya_usd": {"per_kueri_rata2": (sum(biaya_ada) / len(biaya_ada)) if biaya_ada else None,
                      "total": sum(biaya_ada) if biaya_ada else None, "dihitung": bool(biaya_ada)},
    }


# --- Penyimpanan hasil dan pengukuran -----------------------------------------------------------------

def muat_kueri(jalur: Path) -> List[Dict[str, Any]]:
    data = json.loads(Path(jalur).read_text(encoding="utf-8"))
    daftar = data["kueri"] if isinstance(data, dict) else data
    for k in daftar:
        if not k.get("id") or not str(k.get("pertanyaan", "")).strip():
            raise ValueError(f"Kueri tidak lengkap (butuh id dan pertanyaan): {k}")
    if len({k["id"] for k in daftar}) != len(daftar):
        raise ValueError("id kueri harus unik")
    return daftar


def _fmt(nilai: Optional[float], desimal: int = 0) -> str:
    return "-" if nilai is None else f"{nilai:,.{desimal}f}".replace(",", " ")


def tulis_hasil(direktori: Path, meta: Dict[str, Any], hasil: Sequence[Dict[str, Any]],
                tarif: Optional[Dict[str, Optional[float]]]) -> Tuple[Path, Path]:
    """Menulis latensi.json dan latensi.md (dipanggil setelah tiap kueri sebagai titik simpan)."""
    direktori.mkdir(parents=True, exist_ok=True)
    ringkasan = agregasi(hasil, tarif)
    meta = {**meta, "diperbarui": datetime.now(timezone.utc).isoformat(),
            "tarif": {**(tarif or {}), "sumber": SUMBER_TARIF, "tanggal": TANGGAL_TARIF}}
    jalur_json, jalur_md = direktori / "latensi.json", direktori / "latensi.md"
    jalur_json.write_text(json.dumps({"meta": meta, "ringkasan": ringkasan, "hasil": list(hasil)},
                                     ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    baris = [
        "# Hasil Pengukuran Latensi", "",
        f"Model: {meta.get('model') or '-'}. Status: **{meta.get('status')}**. Diperbarui: {meta['diperbarui']}.",
        f"Kueri selesai {ringkasan['kueri_selesai']} dari {meta.get('jumlah_kueri', '-')}; "
        f"galat {ringkasan['kueri_galat']}; terhenti kuota {ringkasan['kueri_kuota_habis']}.", "",
        "Persentil memakai interpolasi linear. Dengan sampel sedikit, p95 mendekati nilai maksimum dan perlu dibaca "
        "dengan hati-hati. Kueri yang tidak selesai tidak ikut dihitung.", "",
        "## Durasi (ms)", "", "| Komponen | n | Rata-rata | p50 | p95 | Maks |", "| --- | --- | --- | --- | --- | --- |",
    ]
    e2e = ringkasan["end_to_end"]
    baris.append(f"| **end-to-end** | {e2e['n']} | {_fmt(e2e['rata2'])} | {_fmt(e2e['p50'])} | {_fmt(e2e['p95'])} | {_fmt(e2e['maks'])} |")
    for nama, s in ringkasan["komponen"].items():
        baris.append(f"| {nama} | {s['n']} | {_fmt(s['rata2'])} | {_fmt(s['p50'])} | {_fmt(s['p95'])} | {_fmt(s['maks'])} |")
    t, b = ringkasan["token_rata2"], ringkasan["biaya_usd"]
    baris += ["", "## Token dan biaya", "",
              f"Rata-rata token per kueri: masuk {_fmt(t['masuk'], 1)}, keluar {_fmt(t['keluar'], 1)}, berpikir {_fmt(t['berpikir'], 1)}."]
    if b["dihitung"]:
        baris.append(f"Estimasi biaya: rata-rata USD {b['per_kueri_rata2']:.6f} per kueri, total USD {b['total']:.6f}. "
                     f"Tarif per 1 juta token: masuk {tarif['masuk']}, keluar (termasuk berpikir) {tarif['keluar']}; "
                     f"sumber {SUMBER_TARIF}, dibaca {TANGGAL_TARIF}. Periksa ulang tarif sebelum dijadikan acuan.")
    else:
        baris.append("Biaya tidak dihitung karena tarif model ini belum diisi (lihat TARIF_PER_JUTA_TOKEN atau opsi "
                     "--tarif-masuk dan --tarif-keluar).")
    baris += ["", "## Per kueri", "", "| ID | Kategori | Status | Total (ms) | Langkah | Alat | Token masuk/keluar/berpikir |",
              "| --- | --- | --- | --- | --- | --- | --- |"]
    for h in hasil:
        baris.append(f"| {h['id']} | {h.get('kategori') or '-'} | {h['status']} | {_fmt(h.get('durasi_total_ms'))} | "
                     f"{h.get('langkah') or '-'} | {', '.join(h.get('alat') or []) or '-'} | "
                     f"{h.get('token_masuk') or 0}/{h.get('token_keluar') or 0}/{h.get('token_berpikir') or 0} |")
    jalur_md.write_text("\n".join(baris) + "\n", encoding="utf-8")
    return jalur_json, jalur_md


def jalankan_pengukuran(
    kueri: Sequence[Dict[str, Any]],
    ask: Callable[..., Any],
    rekaman: List[Dict[str, Any]],
    meta: Dict[str, Any],
    direktori: Path,
    tarif: Optional[Dict[str, Optional[float]]],
    *,
    hasil_awal: Sequence[Dict[str, Any]] = (),
    jeda_detik: float = 0.0,
    tidur: Callable[[float], None] = time.sleep,
    cetak: Callable[[str], None] = print,
) -> Tuple[List[Dict[str, Any]], str]:
    """Menjalankan kueri satu per satu dan menyimpan hasil setelah masing-masing.

    ask(pertanyaan, sesi_id=...) mengembalikan AgentResult dan membuat log terstruktur muncul di `rekaman`
    (daftar yang diisi pendengar JejakLog). Kueri berstatus selesai pada hasil_awal dilewati (resume).
    Mengembalikan (hasil, status) dengan status "selesai", "berhenti_kuota", atau "terhenti" (Ctrl+C).
    """
    hasil = [h for h in hasil_awal]
    selesai = {h["id"] for h in hasil if h.get("status") == STATUS_SELESAI}
    hasil = [h for h in hasil if h["id"] in selesai]      # yang galat atau terhenti kuota diulang
    meta = {**meta, "jumlah_kueri": len(kueri)}
    status = "selesai"
    mulai_baru = True
    for k in kueri:
        if k["id"] in selesai:
            continue
        if not mulai_baru and jeda_detik > 0:
            tidur(jeda_detik)
        mulai_baru = False
        rekaman.clear()
        cetak(f"[{k['id']}] {k.get('kategori', '')}: {k['pertanyaan']}")
        try:
            jawaban = ask(k["pertanyaan"], sesi_id=f"ukur-{k['id']}")
        except KeyboardInterrupt:
            status = "terhenti"
            cetak("Dihentikan (Ctrl+C); hasil sampai kueri ini disimpan. Lanjutkan dengan --resume.")
            break
        catatan = susun_hasil(k, jawaban, list(rekaman))
        if catatan["status"] == STATUS_KUOTA:
            status = "berhenti_kuota"
            cetak(f"[{k['id']}] kuota Gemini habis (429): pengujian berhenti. Lanjutkan nanti dengan --resume.")
            hasil.append(catatan)
            break
        hasil.append(catatan)
        cetak(f"[{k['id']}] {catatan['status']} dalam {catatan['durasi_total_ms']} ms, "
              f"alat: {', '.join(catatan['alat']) or '-'}")
        tulis_hasil(direktori, {**meta, "status": "sebagian"}, hasil, tarif)
    if status == "selesai" and any(k["id"] not in {h["id"] for h in hasil if h["status"] == STATUS_SELESAI} for k in kueri):
        status = "selesai_dengan_galat"
    tulis_hasil(direktori, {**meta, "status": status}, hasil, tarif)
    return hasil, status


def pilih_tarif(model: str, masuk: Optional[float], keluar: Optional[float]) -> Dict[str, Optional[float]]:
    """Tarif dari opsi baris perintah bila diberikan, selain itu dari TARIF_PER_JUTA_TOKEN."""
    dasar = dict(TARIF_PER_JUTA_TOKEN.get(model, {"masuk": None, "keluar": None}))
    if masuk is not None:
        dasar["masuk"] = masuk
    if keluar is not None:
        dasar["keluar"] = keluar
    return dasar


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kueri", type=Path, default=DATA_KUERI, help="berkas kueri (bawaan data/eval/kueri_latensi.json)")
    parser.add_argument("--n", type=int, default=None, help="hanya N kueri pertama")
    parser.add_argument("--model", default=None, help="nama model Gemini (bawaan: GEMINI_MODEL atau bawaan kode)")
    parser.add_argument("--delay", type=float, default=8.0, help="jeda antar-kueri dalam detik (bawaan 8)")
    parser.add_argument("--resume", action="store_true", help="lanjutkan results/eval/latensi.json yang ada")
    parser.add_argument("--timpa", action="store_true", help="timpa hasil lama tanpa --resume")
    parser.add_argument("--tarif-masuk", type=float, default=None, help="USD per 1 juta token masuk")
    parser.add_argument("--tarif-keluar", type=float, default=None, help="USD per 1 juta token keluar (termasuk berpikir)")
    parser.add_argument("--keluaran", type=Path, default=DIR_KELUARAN, help="folder hasil (bawaan results/eval)")
    args = parser.parse_args(argv)

    from agent_runtime import AgentRuntime  # diimpor di sini: tes tidak membutuhkan kunci API dan model
    from llm_client import GeminiClient
    from observabilitas import JejakLog

    try:
        llm = GeminiClient(model=args.model)
    except ValueError as exc:
        print(f"Tidak dapat membuat klien Gemini: {exc}", file=sys.stderr)
        return 2
    daftar = muat_kueri(args.kueri)[: args.n]
    tarif = pilih_tarif(llm.model, args.tarif_masuk, args.tarif_keluar)

    berkas = args.keluaran / "latensi.json"
    hasil_awal: List[Dict[str, Any]] = []
    if berkas.exists():
        lama = json.loads(berkas.read_text(encoding="utf-8"))
        if args.resume:
            if lama.get("meta", {}).get("model") not in (None, llm.model):
                print(f"Hasil lama memakai model {lama['meta']['model']}, bukan {llm.model}; "
                      "pakai model yang sama atau --timpa.", file=sys.stderr)
                return 2
            hasil_awal = lama.get("hasil", [])
        elif lama.get("hasil") and not args.timpa:
            print(f"{berkas} sudah berisi hasil. Pakai --resume untuk melanjutkan atau --timpa untuk memulai ulang.",
                  file=sys.stderr)
            return 2
    elif args.resume:
        print("Tidak ada hasil sebelumnya; pengukuran dimulai dari awal.")

    rekaman: List[Dict[str, Any]] = []
    runtime = AgentRuntime(llm=llm, jejak_log=JejakLog(pendengar=rekaman.append))
    print(f"Memuat runtime (koneksi MCP dan basis pengetahuan) untuk model {llm.model} ...")
    runtime.start(tunggu=True)
    try:
        hasil, status = jalankan_pengukuran(
            daftar, runtime.ask, rekaman, {"model": llm.model, "dibuat": datetime.now(timezone.utc).isoformat()},
            args.keluaran, tarif, hasil_awal=hasil_awal, jeda_detik=args.delay)
    finally:
        runtime.shutdown()
    print(f"Status: {status}. Hasil: {args.keluaran / 'latensi.json'} dan {args.keluaran / 'latensi.md'}")
    return {"selesai": 0, "berhenti_kuota": 2, "terhenti": 130}.get(status, 1)


if __name__ == "__main__":
    raise SystemExit(main())
