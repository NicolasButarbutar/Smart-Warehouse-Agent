"""Log terstruktur untuk jejak agen: satu baris JSON per kejadian, disimpan harian di results/logs/.

Satu giliran pertanyaan menghasilkan beberapa baris yang berbagi `sesi` dan `giliran`:

- komponen "llm": satu panggilan model (nama = model, token_masuk/keluar/berpikir bila Gemini melaporkannya)
- komponen "retrieval": pencarian dokumen (nama = "cari_dokumen")
- komponen "mcp": satu alat MCP (nama = nama alat)
- komponen "giliran": ringkasan end-to-end satu pertanyaan (nama = "end_to_end")

Kolom umum: ts (ISO, zona Asia/Jakarta), sesi, giliran, langkah, komponen, nama, durasi_ms, status
("ok", "galat", atau "dibatalkan"), dan kode bila galat. Isi pertanyaan dan jawaban TIDAK dicatat (hanya
panjangnya), dan nilai yang menyerupai kunci API disamarkan. Berkas `.env` tidak pernah dibaca modul ini.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Optional
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DIR_LOG_BAWAAN = ROOT / "results" / "logs"
ZONA_LOG = ZoneInfo("Asia/Jakarta")
MAKS_PANJANG_TEKS = 300
DISAMARKAN = "[disamarkan]"

log = logging.getLogger("gudang.jejak")

# Bentuk kunci API Gemini ("AIza...") dan penugasan variabel rahasia ("GEMINI_API_KEY=...").
_POLA_RAHASIA = re.compile(r"AIza[0-9A-Za-z_\-]{20,}|(?i:GEMINI_API_KEY)\s*[=:]\s*\S+")


def bersihkan(nilai: Any) -> Any:
    """Salinan nilai yang aman dicatat: rahasia disamarkan, teks panjang dipotong, tipe asing jadi teks."""
    if isinstance(nilai, bool) or nilai is None or isinstance(nilai, (int, float)):
        return nilai
    if isinstance(nilai, str):
        teks = _POLA_RAHASIA.sub(DISAMARKAN, nilai)
        return teks if len(teks) <= MAKS_PANJANG_TEKS else teks[: MAKS_PANJANG_TEKS - 3] + "..."
    if isinstance(nilai, dict):
        return {str(k): bersihkan(v) for k, v in nilai.items()}
    if isinstance(nilai, (list, tuple, set)):
        return [bersihkan(v) for v in nilai]
    return bersihkan(str(nilai))


class JejakLog:
    """Penulis log JSON-lines yang aman antar-thread. Kegagalan menulis dicatat sekali dan tidak pernah
    melempar exception ke agen.

    direktori: folder berkas harian trace-<tanggal>.jsonl; None berarti tidak menulis berkas.
    pendengar: fungsi yang menerima setiap rekaman (dict), mis. untuk mengumpulkan data pengukuran.
    """

    def __init__(
        self,
        direktori: Optional[Path] = DIR_LOG_BAWAAN,
        *,
        pendengar: Optional[Callable[[Dict[str, Any]], None]] = None,
        sekarang: Callable[[], datetime] = lambda: datetime.now(ZONA_LOG),
    ) -> None:
        self.direktori = Path(direktori) if direktori is not None else None
        self._pendengar = pendengar
        self._sekarang = sekarang
        self._kunci = threading.Lock()
        self._sudah_memperingatkan = False

    def jalur(self, waktu: Optional[datetime] = None) -> Optional[Path]:
        """Berkas log untuk tanggal `waktu` (bawaan: hari ini), atau None bila tidak menulis berkas."""
        if self.direktori is None:
            return None
        return self.direktori / f"trace-{(waktu or self._sekarang()).strftime('%Y-%m-%d')}.jsonl"

    def catat(self, **kolom: Any) -> Dict[str, Any]:
        """Menulis satu baris JSON dan mengembalikan rekamannya; kolom bernilai None dihilangkan."""
        sekarang = self._sekarang()
        rekaman: Dict[str, Any] = {"ts": sekarang.isoformat(timespec="milliseconds")}
        rekaman.update({k: bersihkan(v) for k, v in kolom.items() if v is not None})
        try:
            baris = json.dumps(rekaman, ensure_ascii=False, separators=(",", ":"))
            tujuan = self.jalur(sekarang)
            if tujuan is not None:
                with self._kunci:
                    tujuan.parent.mkdir(parents=True, exist_ok=True)
                    with tujuan.open("a", encoding="utf-8") as berkas:
                        berkas.write(baris + "\n")
        except Exception as exc:  # log tidak boleh menjatuhkan agen
            if not self._sudah_memperingatkan:
                self._sudah_memperingatkan = True
                log.warning("Menulis log jejak gagal (%s: %s); pencatatan berkas dilewati", type(exc).__name__, exc)
        if self._pendengar is not None:
            try:
                self._pendengar(rekaman)
            except Exception:
                log.exception("Pendengar log jejak gagal")
        return rekaman
