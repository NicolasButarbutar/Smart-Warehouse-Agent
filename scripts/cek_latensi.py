"""Ukur latensi dasar layanan Gemini, terpisah dari agen (tanpa alat, tanpa prompt sistem).

Menjalankan tepat empat permintaan kecil (tanpa percobaan ulang) dan mencetak waktunya:
  A. generate_content (tanpa stream), gemini-3.5-flash, thinking_level minimal
  B. generate_content_stream, model dan isi yang sama
  C. seperti A, tetapi gemini-3.5-flash-lite
  D. seperti B, tetapi gemini-3.5-flash-lite
Berhenti bila kuota habis (429). Kunci API dibaca dari environment dan tidak pernah dicetak.

Jalankan: uv run python scripts/cek_latensi.py
"""

from __future__ import annotations

import os
import socket
import ssl
import sys
import time
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types

HOST = "generativelanguage.googleapis.com"
ISI = "Jawab satu kata: OK"
BATAS_DETIK = 140.0  # per permintaan; empat permintaan tetap di bawah 10 menit
SKENARIO = (
    ("A", "gemini-3.5-flash", False),
    ("B", "gemini-3.5-flash", True),
    ("C", "gemini-3.5-flash-lite", False),
    ("D", "gemini-3.5-flash-lite", True),
)


def ukur_jaringan() -> List[str]:
    """DNS, sambungan TCP per keluarga alamat, dan jabat tangan TLS. Tidak memakai kuota."""
    baris: List[str] = []
    mulai = time.perf_counter()
    try:
        alamat = socket.getaddrinfo(HOST, 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        return [f"DNS gagal: {type(exc).__name__}: {exc}"]
    baris.append(f"DNS: {_ms(mulai)} ms ({len(alamat)} alamat)")
    for keluarga, nama in ((socket.AF_INET, "IPv4"), (socket.AF_INET6, "IPv6")):
        pilihan = next((a for a in alamat if a[0] == keluarga), None)
        if pilihan is None:
            baris.append(f"{nama}: tidak ada alamat")
            continue
        soket = socket.socket(keluarga, socket.SOCK_STREAM)
        soket.settimeout(30)
        try:
            mulai = time.perf_counter()
            soket.connect(pilihan[4])
            tcp = _ms(mulai)
            mulai = time.perf_counter()
            with ssl.create_default_context().wrap_socket(soket, server_hostname=HOST) as aman:
                tls = _ms(mulai)
                penerbit = dict(x[0] for x in aman.getpeercert().get("issuer", ()))
            # penerbit sertifikat bukan Google menandakan lalu lintas HTTPS diperiksa antivirus atau proxy
            baris.append(f"{nama}: TCP {tcp} ms, TLS {tls} ms, penerbit sertifikat: {penerbit.get('organizationName', '?')}")
        except OSError as exc:
            baris.append(f"{nama}: gagal setelah {_ms(mulai)} ms ({type(exc).__name__})")
        finally:
            soket.close()
    proxy = [n for n in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY") if os.environ.get(n) or os.environ.get(n.lower())]
    baris.append(f"Variabel proxy terpasang: {', '.join(proxy) or 'tidak ada'}")
    return baris


def _ms(mulai: float) -> int:
    return round((time.perf_counter() - mulai) * 1000)


def buat_klien(kunci: str, catatan: Dict[str, Any], client_args: Optional[Dict[str, Any]] = None) -> genai.Client:
    """Klien tanpa percobaan ulang, dengan pencatat waktu sampai header balasan diterima."""

    def saat_kirim(_permintaan: Any) -> None:
        catatan["kirim"] = time.perf_counter()

    def saat_header(balasan: Any) -> None:
        catatan["header_ms"] = _ms(catatan["kirim"])
        catatan["status"] = balasan.status_code
        catatan["server_timing"] = balasan.headers.get("server-timing", "-")

    args = dict(client_args or {})
    args["event_hooks"] = {"request": [saat_kirim], "response": [saat_header]}
    return genai.Client(api_key=kunci, http_options=types.HttpOptions(timeout=round(BATAS_DETIK * 1000), client_args=args))


def ukur(klien: genai.Client, model: str, stream: bool, catatan: Dict[str, Any]) -> Dict[str, Any]:
    """Satu permintaan. Galat dicatat (tidak dilempar) agar skenario lain tetap berjalan."""
    config = types.GenerateContentConfig(thinking_config=types.ThinkingConfig(thinking_level="minimal"))
    hasil: Dict[str, Any] = {"model": model, "stream": stream, "chunk_pertama_ms": None, "teks": "", "kode": None}
    mulai = time.perf_counter()
    pemakaian = None
    try:
        if stream:
            for potongan in klien.models.generate_content_stream(model=model, contents=ISI, config=config):
                if hasil["chunk_pertama_ms"] is None:
                    hasil["chunk_pertama_ms"] = _ms(mulai)
                hasil["teks"] += potongan.text or ""
                pemakaian = potongan.usage_metadata or pemakaian
        else:
            balasan = klien.models.generate_content(model=model, contents=ISI, config=config)
            hasil["teks"] = balasan.text or ""
            pemakaian = balasan.usage_metadata
        hasil["keterangan"] = "berhasil"
    except Exception as exc:  # noqa: BLE001 - alat diagnosis: semua galat dilaporkan
        hasil["kode"] = getattr(exc, "code", None)
        hasil["keterangan"] = f"{type(exc).__name__} {hasil['kode'] or ''} {str(exc)[:160]}".strip()
    hasil["total_ms"] = _ms(mulai)
    hasil["header_ms"] = catatan.get("header_ms")
    hasil["server_timing"] = catatan.get("server_timing", "-")
    hasil["token"] = tuple(
        getattr(pemakaian, n, None) for n in ("prompt_token_count", "thoughts_token_count", "candidates_token_count")
    )
    return hasil


def cetak_tabel(semua: List[Dict[str, Any]]) -> None:
    kolom = ("id", "model", "cara", "header(ms)", "chunk-1(ms)", "total(ms)", "token prompt/pikir/jawab", "hasil")
    baris = [
        (
            h["id"], h["model"], "stream" if h["stream"] else "biasa",
            str(h["header_ms"] if h["header_ms"] is not None else "-"),
            str(h["chunk_pertama_ms"] if h["chunk_pertama_ms"] is not None else "-"),
            str(h["total_ms"]),
            "/".join("-" if t is None else str(t) for t in h["token"]),
            "berhasil" if h["keterangan"] == "berhasil" else "GAGAL",
        )
        for h in semua
    ]
    lebar = [max(len(str(r[i])) for r in [kolom, *baris]) for i in range(len(kolom))]
    for r in [kolom, *baris]:
        print("  ".join(str(v).ljust(lebar[i]) for i, v in enumerate(r)))
    for h in semua:
        print(f"{h['id']}: server-timing={h['server_timing']} | teks={h['teks'].strip()[:40]!r}")
        if h["keterangan"] != "berhasil":
            print(f"{h['id']}: galat={h['keterangan']}")


def jalankan(kunci: str, client_args: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    semua: List[Dict[str, Any]] = []
    for nama, model, stream in SKENARIO:
        catatan: Dict[str, Any] = {}
        hasil = ukur(buat_klien(kunci, catatan, client_args), model, stream, catatan)
        hasil["id"] = nama
        hasil["keterangan"] = hasil["keterangan"].replace(kunci, "***")
        semua.append(hasil)
        print(f"[{nama}] selesai dalam {hasil['total_ms']} ms ({hasil['keterangan'][:60]})", flush=True)
        if hasil["kode"] == 429:
            print("Kuota habis (429): pengukuran dihentikan.")
            break
    return semua


def main() -> int:
    kunci = os.environ.get("GEMINI_API_KEY")
    if not kunci:
        print("GEMINI_API_KEY tidak ada di environment.")
        return 1
    print(f"Waktu mulai: {time.strftime('%H:%M:%S')}")
    for baris in ukur_jaringan():
        print("  " + baris)
    semua = jalankan(kunci)
    print()
    cetak_tabel(semua)
    return 0


if __name__ == "__main__":
    sys.exit(main())
