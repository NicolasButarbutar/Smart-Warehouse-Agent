"""Pengujian coba ulang pada skrip skenario (tanpa jaringan)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import run_scenarios  # noqa: E402


class _Galat(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(str(code))
        self.code = code


class _LLMGagal:
    def __init__(self, galat: Exception, gagal_sebanyak: int) -> None:
        self.galat, self.sisa, self.panggilan = galat, gagal_sebanyak, 0

    def generate(self, *_args):
        self.panggilan += 1
        if self.sisa:
            self.sisa -= 1
            raise self.galat
        return "ok"


def _klien(llm, jeda):
    return run_scenarios.KlienDenganUlang(llm, jeda_awal=10, tidur=jeda.append)


def test_kuota_dicoba_ulang_dengan_jeda_makin_panjang():
    jeda = []
    assert _klien(_LLMGagal(_Galat(429), 2), jeda).generate([], [], "") == "ok"
    assert jeda == [10, 20]


def test_menyerah_setelah_tiga_kali_coba_ulang():
    llm, jeda = _LLMGagal(_Galat(429), 99), []
    with pytest.raises(_Galat):
        _klien(llm, jeda).generate([], [], "")
    assert llm.panggilan == 4 and jeda == [10, 20, 40]


def test_galat_lain_tidak_dicoba_ulang():
    llm, jeda = _LLMGagal(_Galat(400), 99), []
    with pytest.raises(_Galat):
        _klien(llm, jeda).generate([], [], "")
    assert llm.panggilan == 1 and jeda == []


def test_daftar_skenario_s1_sampai_s7_unik():
    kode = [s.code for s in run_scenarios.SCENARIOS]
    assert kode == [f"S{i}" for i in range(1, 8)]
    assert len({s.slug for s in run_scenarios.SCENARIOS}) == 7


def test_s7_meminta_tiga_staf_per_shift():
    s7 = next(s for s in run_scenarios.SCENARIOS if s.code == "S7")
    assert "3 staf per shift" in s7.question
