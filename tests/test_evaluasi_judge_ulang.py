"""Pengujian mode --nilai-ulang pada scripts/evaluasi_judge.py: agen tidak dimuat, validasi argumen, keluaran tidak
menimpa judge.json, tabel perbandingan juri asli dan juri baru, serta resume. Klien juri tiruan; tidak ada panggilan Gemini."""

from __future__ import annotations

import inspect
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

import pytest
from google.genai import errors as genai_errors

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import evaluasi_judge as ej  # noqa: E402

import llm_client  # noqa: E402

RUBRIK_ASLI = ej.muat_rubrik()
KUNCI_RAHASIA = "NILAI-KUNCI-RAHASIA-987"


def json_skor(skor: Sequence[int]) -> str:
    return json.dumps({d: {"skor": s, "alasan": f"alasan {d}"} for d, s in zip(ej.DIMENSI, skor)})


def rec_sumber(id_: str, skor: Optional[Sequence[int]], status: str = ej.STATUS_DINILAI, kategori: str = "stok") -> Dict[str, Any]:
    giliran = {"pertanyaan": f"Pertanyaan {id_}?", "jawaban": f"Jawaban agen untuk {id_}.", "stopped_reason": "final_answer",
               "alat": ["cek_stok"], "sitasi": [], "potongan": [], "model": "agen-a",
               "jejak": [{"langkah": 1, "alat": "cek_stok", "argumen": {"sku": "SKU-E001"}, "ok": True, "ringkasan": "stok 15"}]}
    metrik = {m: True for m in ej.METRIK}
    metrik["doc_id_sesuai"] = None
    return {"id": id_, "kategori": kategori, "giliran": [giliran], "status": status, "metrik": metrik,
            "penilaian": ({d: {"skor": s, "alasan": f"alasan asli {d}"} for d, s in zip(ej.DIMENSI, skor)} if skor else None),
            "galat_juri": None, **({"token_juri": {"masuk": 10, "keluar": 2, "berpikir": 0}, "percobaan_juri": 1} if skor else {})}


SKOR_ASLI = {"S1": (5, 4, 4, 3), "S2": (3, 3, 5, 2)}
SKOR_BARU = {"S1": (5, 3, 4, 4), "S2": (4, 3, 5, 1)}


def tulis_sumber(direktori: Path, *, dengan_galat: bool = False, nama: str = "judge.json", model_juri: str = "juri-asli",
                 rubrik: str = RUBRIK_ASLI) -> Path:
    hasil = [rec_sumber(k, s) for k, s in SKOR_ASLI.items()]
    if dengan_galat:
        hasil.append(rec_sumber("S3", None, status=ej.STATUS_GALAT_AGEN))
    direktori.mkdir(parents=True, exist_ok=True)
    jalur = direktori / nama
    jalur.write_text(json.dumps({"meta": {"model_agen": "agen-a", "model_juri": model_juri, "kunci_env": "GEMINI_API_KEY",
                                          "versi_rubrik": ej.versi_rubrik(rubrik), "status": "selesai"},
                                 "ringkasan": {}, "hasil": hasil}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return jalur


class KlienJuri:
    """Klien juri tiruan: keluaran berurutan (teks JSON atau pengecualian), mencatat semua panggilan."""

    def __init__(self, *keluaran: Any) -> None:
        self.keluaran, self.panggilan = list(keluaran), []

    def generate_json(self, isi: str, system_instruction: str, skema: Dict[str, Any]):
        self.panggilan.append({"isi": isi, "sistem": system_instruction})
        nxt = self.keluaran.pop(0) if len(self.keluaran) > 1 else self.keluaran[0]
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt, {"masuk": 50, "keluar": 10, "berpikir": 0}


def galat_429() -> genai_errors.ClientError:
    return genai_errors.ClientError(429, {"error": {"code": 429, "message": "habis", "status": "RESOURCE_EXHAUSTED"}})


@pytest.fixture
def lingkungan(monkeypatch):
    """Lingkungan CLI tertutup: .env tidak dibaca, agen tidak bisa diimpor, GeminiClient diganti tiruan yang mencatat
    pembuatannya. `klien.keluaran` diisi tiap tes lewat `lingkungan.atur(...)`."""

    class Lingkungan:
        klien = KlienJuri(json_skor((4, 4, 4, 4)))
        dibuat: List[Dict[str, Any]] = []

        def atur(self, *keluaran: Any) -> KlienJuri:
            self.klien = KlienJuri(*keluaran)
            return self.klien

    env = Lingkungan()
    env.dibuat = []

    class GeminiTiruan:
        def __init__(self, api_key: Optional[str] = None, model: Optional[str] = None) -> None:
            env.dibuat.append({"model": model, "ada_kunci": bool(api_key)})
            self.model = model or "bawaan"

        def generate_json(self, isi, system_instruction, skema):
            return env.klien.generate_json(isi, system_instruction, skema)

    import dotenv
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *a, **k: False)
    monkeypatch.setattr(llm_client, "GeminiClient", GeminiTiruan)
    monkeypatch.setitem(sys.modules, "agent_runtime", None)        # impor agent_runtime akan gagal: agen tidak boleh dimuat
    monkeypatch.setenv("GEMINI_API_KEY", KUNCI_RAHASIA)
    return env


def jalankan_cli(sumber: Path, keluaran: Path, *tambahan: str) -> int:
    return ej.main(["--nilai-ulang", str(sumber), "--keluaran", str(keluaran), "--jeda", "0", *tambahan])


def baca(jalur: Path) -> Dict[str, Any]:
    return json.loads(jalur.read_text(encoding="utf-8"))


# --- agen tidak dipanggil -------------------------------------------------------------------------------------------------

def test_agen_tidak_dimuat_dan_tidak_dipanggil_hanya_juri_yang_berjalan(lingkungan, tmp_path: Path, capsys):
    sumber = tulis_sumber(tmp_path / "sumber")
    klien = lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru") == 0     # impor agent_runtime akan ImportError
    assert len(klien.panggilan) == 2 and lingkungan.dibuat == [{"model": "juri-baru", "ada_kunci": True}]
    assert "agen tidak dijalankan" in capsys.readouterr().out


def test_fungsi_nilai_ulang_tidak_menerima_ask_dan_juri_menerima_rubrik_yang_sama(tmp_path: Path):
    assert "ask" not in inspect.signature(ej.jalankan_nilai_ulang).parameters
    klien = KlienJuri(json_skor((4, 4, 4, 4)))
    data = baca(tulis_sumber(tmp_path))
    ej.jalankan_nilai_ulang(data["hasil"], ej.Juri(klien, "RUBRIK-X"), {"model_juri": "j"}, tmp_path / "o", "judge_j", cetak=lambda _s: None)
    assert {p["sistem"] for p in klien.panggilan} == {"RUBRIK-X"}
    pesan = klien.panggilan[0]["isi"]
    assert "Pertanyaan S1?" in pesan and "Jawaban agen untuk S1." in pesan and "cek_stok" in pesan     # giliran dari sumber
    assert "kategori" not in pesan and "S1" not in pesan.replace("Pertanyaan S1?", "").replace("Jawaban agen untuk S1.", "")


# --- keluaran dan meta ------------------------------------------------------------------------------------------------------

def test_keluaran_judge_model_dan_judge_json_sumber_tidak_tertimpa(lingkungan, tmp_path: Path):
    keluaran = tmp_path / "out"
    sumber = tulis_sumber(keluaran)                                       # judge.json sumber justru di folder keluaran
    (keluaran / "judge.md").write_text("LAPORAN ASLI\n", encoding="utf-8")
    sebelum = (sumber.read_bytes(), (keluaran / "judge.md").read_bytes())
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, keluaran, "--model-juri", "gemini-3.5-flash") == 0
    assert (sumber.read_bytes(), (keluaran / "judge.md").read_bytes()) == sebelum
    assert sorted(p.name for p in keluaran.iterdir()) == ["judge.json", "judge.md", "judge_gemini-3.5-flash.json", "judge_gemini-3.5-flash.md"]


def test_meta_mencatat_sumber_model_agen_asli_juri_baru_dan_hash_rubrik(lingkungan, tmp_path: Path):
    sumber = tulis_sumber(tmp_path / "sumber")
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru") == 0
    meta = baca(tmp_path / "out" / "judge_juri-baru.json")["meta"]
    assert meta["mode"] == "nilai_ulang" and meta["status"] == "selesai" and meta["jumlah_kasus"] == 2
    assert meta["model_agen"] == "agen-a" and meta["model_juri"] == "juri-baru" and meta["model_juri_sumber"] == "juri-asli"
    assert meta["versi_rubrik"] == ej.versi_rubrik(RUBRIK_ASLI) == meta["versi_rubrik_sumber"] and meta["kunci_env"] == "GEMINI_API_KEY"
    assert meta["berkas_sumber"] == "judge.json" and str(tmp_path) not in json.dumps(meta)        # tanpa jalur absolut mesin ini
    assert KUNCI_RAHASIA not in (tmp_path / "out" / "judge_juri-baru.json").read_text(encoding="utf-8")


def test_giliran_dan_metrik_disalin_dari_sumber_dan_penilaian_asli_disimpan(lingkungan, tmp_path: Path):
    sumber = tulis_sumber(tmp_path / "sumber")
    asal = baca(sumber)["hasil"]
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru") == 0
    baru = baca(tmp_path / "out" / "judge_juri-baru.json")["hasil"]
    assert [h["id"] for h in baru] == ["S1", "S2"]
    for a, b in zip(asal, baru):
        assert b["giliran"] == a["giliran"] and b["metrik"] == a["metrik"] and b["kategori"] == a["kategori"]
        assert b["penilaian_asli"] == a["penilaian"] and b["status"] == ej.STATUS_DINILAI
    assert baru[0]["penilaian"]["relevansi"]["skor"] == 3 and baru[0]["penilaian_asli"]["relevansi"]["skor"] == 4
    assert baru[1]["token_juri"] == {"masuk": 50, "keluar": 10, "berpikir": 0}              # token juri baru, bukan salinan lama


# --- tabel perbandingan -------------------------------------------------------------------------------------------------------

def test_tabel_perbandingan_per_dimensi_selisih_dan_kesepakatan_persis(lingkungan, tmp_path: Path):
    sumber = tulis_sumber(tmp_path / "sumber", dengan_galat=True)
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru") == 1              # S3 galat_agen tidak bisa dinilai
    data = baca(tmp_path / "out" / "judge_juri-baru.json")
    p = data["perbandingan"]
    assert p["kasus_dibandingkan"] == 2
    harapan = {"faithfulness": (4.0, 4.5, 1, 1), "relevansi": (3.5, 3.0, 1, 1), "ketepatan_sitasi": (4.5, 4.5, 0, 2),
               "ketepatan_alat": (2.5, 2.5, 2, 0)}                          # (rata asli, rata baru, beda, sama)
    for d, (asli, baru, beda, sama) in harapan.items():
        assert (p["dimensi"][d]["n"], p["dimensi"][d]["rata_asli"], p["dimensi"][d]["rata_baru"]) == (2, asli, baru)
        assert (p["dimensi"][d]["selisih"], p["dimensi"][d]["beda"], p["dimensi"][d]["sama"]) == (baru - asli, beda, sama)
        assert p["dimensi"][d]["persen_sama"] == 100 * sama / 2
    assert p["semua"]["n"] == 8 and p["semua"]["beda"] == 4 and p["semua"]["sama"] == 4 and p["semua"]["persen_sama"] == 50
    assert p["semua"]["rata_asli"] == pytest.approx(29 / 8) and p["semua"]["rata_baru"] == pytest.approx(29 / 8)
    md = (tmp_path / "out" / "judge_juri-baru.md").read_text(encoding="utf-8")
    assert "# Hasil Penilaian Ulang oleh Juri Pembanding" in md and "## Perbandingan juri asli dan juri baru" in md
    for baris in ("| Faithfulness | 2 | 4.00 | 4.50 | +0.50 | 1 | 1/2 (50%) |",
                  "| Relevansi | 2 | 3.50 | 3.00 | -0.50 | 1 | 1/2 (50%) |",
                  "| Ketepatan Sitasi | 2 | 4.50 | 4.50 | +0.00 | 0 | 2/2 (100%) |",
                  "| Ketepatan Alat | 2 | 2.50 | 2.50 | +0.00 | 2 | 0/2 (0%) |"):
        assert baris in md, baris
    assert "| **Semua dimensi** | 8 |" in md and "| 4 | 4/8 (50%) |" in md
    assert "Juri asli: juri-asli. Juri baru: juri-baru." in md and "Model agen asli: agen-a" in md
    assert "| S1 | stok | dinilai | 5→5 | 4→3 | 4→4 | 3→4 |" in md and "| S3 | stok | galat_agen | -→- |" in md
    assert "Peringatan" not in md                                                         # rubrik sama


def test_perbandingan_hanya_berpasangan_dan_kosong_tidak_error():
    def nilai(skor: int) -> Dict[str, Any]:
        return {d: {"skor": skor, "alasan": "x"} for d in ej.DIMENSI}

    hasil = [
        {"id": "A", "penilaian": nilai(5), "penilaian_asli": nilai(3)},
        {"id": "B", "penilaian": nilai(1), "penilaian_asli": None},       # tanpa nilai asli
        {"id": "C", "penilaian": None, "penilaian_asli": nilai(1)},       # belum dinilai ulang
    ]
    p = ej.bandingkan_juri(hasil)
    assert p["kasus_dibandingkan"] == 1 and p["semua"]["n"] == 4
    assert p["dimensi"]["faithfulness"]["rata_asli"] == 3 and p["dimensi"]["faithfulness"]["rata_baru"] == 5
    assert p["dimensi"]["faithfulness"]["selisih"] == 2 and p["dimensi"]["faithfulness"]["persen_sama"] == 0
    kosong = ej.bandingkan_juri([])
    assert kosong["kasus_dibandingkan"] == 0 and kosong["semua"]["n"] == 0 and kosong["semua"]["selisih"] is None
    assert all(v["persen_sama"] is None for v in kosong["dimensi"].values())


def test_peringatan_bila_rubrik_sumber_berbeda(lingkungan, tmp_path: Path, capsys):
    sumber = tulis_sumber(tmp_path / "sumber", rubrik="RUBRIK LAMA")
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru") == 0
    assert "rubrik saat ini berbeda" in capsys.readouterr().err
    md = (tmp_path / "out" / "judge_juri-baru.md").read_text(encoding="utf-8")
    assert "**Peringatan:** rubrik saat ini berbeda" in md


# --- validasi argumen ----------------------------------------------------------------------------------------------------------

def test_tanpa_model_juri_ditolak_dengan_pesan_jelas(lingkungan, tmp_path: Path, capsys):
    sumber = tulis_sumber(tmp_path / "sumber")
    assert jalankan_cli(sumber, tmp_path / "out") == 2
    assert "wajib disertai --model-juri" in capsys.readouterr().err
    assert not (tmp_path / "out").exists() and lingkungan.dibuat == []


def test_model_juri_sama_dengan_juri_sumber_ditolak(lingkungan, tmp_path: Path, capsys):
    sumber = tulis_sumber(tmp_path / "sumber", model_juri="gemini-3.5-flash-lite")
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "gemini-3.5-flash-lite") == 2
    err = capsys.readouterr().err
    assert "sama dengan juri di berkas sumber" in err and "gemini-3.5-flash-lite" in err
    assert not (tmp_path / "out").exists() and lingkungan.dibuat == []


@pytest.mark.parametrize("tambahan,pesan", [
    (["--model", "agen-lain"], "--model dan --kasus tidak berlaku"),
    (["--kasus", "data/eval/kueri_judge.json"], "--model dan --kasus tidak berlaku"),
    (["--only", "ZZ99"], "ZZ99"),
    (["--resume", "--timpa"], "tidak bisa dipakai bersamaan"),
])
def test_argumen_tidak_cocok_ditolak_sebelum_klien_dibuat(lingkungan, tmp_path: Path, capsys, tambahan, pesan):
    sumber = tulis_sumber(tmp_path / "sumber")
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru", *tambahan) == 2
    assert pesan in capsys.readouterr().err
    assert lingkungan.dibuat == [] and not (tmp_path / "out").exists()


@pytest.mark.parametrize("isi,pesan", [
    (None, "tidak ditemukan"),
    ("{bukan json", "bukan JSON yang sah"),
    ("[]", "harus berupa judge.json"),
    ('{"meta": {}, "hasil": []}', "harus berupa judge.json"),
    ('{"meta": {}, "hasil": [{"id": "A"}]}', "tidak punya giliran"),
    ('{"meta": {}, "hasil": [{"id": "A", "giliran": [{"pertanyaan": "q", "jawaban": "j"}]}, {"id": "A", "giliran": []}]}', "id teks yang unik"),
])
def test_berkas_sumber_rusak_ditolak(lingkungan, tmp_path: Path, capsys, isi, pesan):
    sumber = tmp_path / "rusak.json"
    if isi is not None:
        sumber.write_text(isi, encoding="utf-8")
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru") == 2
    assert pesan in capsys.readouterr().err and lingkungan.dibuat == []


def test_kunci_hilang_menyebut_nama_variabel_tetapi_tidak_nilainya(lingkungan, tmp_path: Path, capsys, monkeypatch):
    sumber = tulis_sumber(tmp_path / "sumber")
    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setenv("KUNCI_PEMBANDING", KUNCI_RAHASIA)
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru", "--kunci-env-juri", "KUNCI_HILANG") == 2
    err = capsys.readouterr().err
    assert "KUNCI_HILANG" in err and KUNCI_RAHASIA not in err and lingkungan.dibuat == []
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru", "--kunci-env-juri", "KUNCI_PEMBANDING") == 0
    keluar = capsys.readouterr()
    assert KUNCI_RAHASIA not in keluar.out + keluar.err and baca(tmp_path / "out" / "judge_juri-baru.json")["meta"]["kunci_env"] == "KUNCI_PEMBANDING"


def test_keluaran_yang_sudah_ada_butuh_resume_atau_timpa_dan_tidak_boleh_sama_dengan_sumber(lingkungan, tmp_path: Path, capsys):
    sumber = tulis_sumber(tmp_path / "sumber")
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru") == 0
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru") == 2
    assert "sudah berisi hasil" in capsys.readouterr().err
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru", "--timpa") == 0
    salinan = tulis_sumber(tmp_path / "out", nama="judge_juri-baru.json")                       # sumber = jalur keluaran
    assert jalankan_cli(salinan, tmp_path / "out", "--model-juri", "juri-baru") == 2
    assert "sama dengan berkas sumber" in capsys.readouterr().err


def test_nama_berkas_keluaran_aman_untuk_nama_model_aneh():
    assert ej.nama_dasar_keluaran("gemini-3.5-flash") == "judge_gemini-3.5-flash"
    assert ej.nama_dasar_keluaran("models/gemini 3:flash") == "judge_models_gemini_3_flash"
    assert ej.nama_dasar_keluaran("../../x") == "judge_x"
    assert ej.nama_dasar_keluaran("///") == "judge_juri"


# --- resume, kuota, jeda, dan keluaran juri rusak ------------------------------------------------------------------------------

def test_kuota_habis_berhenti_rapi_dan_resume_hanya_menilai_sisa(lingkungan, tmp_path: Path, capsys):
    sumber = tulis_sumber(tmp_path / "sumber")
    keluaran = tmp_path / "out"
    berkas = keluaran / "judge_juri-baru.json"
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), galat_429())
    assert jalankan_cli(sumber, keluaran, "--model-juri", "juri-baru") == 2
    assert "kuota juri habis" in capsys.readouterr().out
    sebagian = baca(berkas)
    assert sebagian["meta"]["status"] == "berhenti_kuota"
    assert [h["status"] for h in sebagian["hasil"]] == [ej.STATUS_DINILAI, ej.STATUS_DIJALANKAN]
    assert sebagian["hasil"][1]["penilaian_asli"] and sebagian["hasil"][1]["penilaian"] is None
    assert sebagian["perbandingan"]["kasus_dibandingkan"] == 1                               # laporan sebagian tetap terbentuk
    klien = lingkungan.atur(json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, keluaran, "--model-juri", "juri-baru", "--resume") == 0
    assert len(klien.panggilan) == 1 and "Jawaban agen untuk S2." in klien.panggilan[0]["isi"]    # S1 tidak dinilai ulang
    akhir = baca(berkas)
    assert [h["status"] for h in akhir["hasil"]] == [ej.STATUS_DINILAI] * 2 and akhir["meta"]["status"] == "selesai"
    assert akhir["hasil"][0]["penilaian"]["relevansi"]["skor"] == 3 and akhir["hasil"][1]["penilaian"]["faithfulness"]["skor"] == 4
    assert akhir["perbandingan"]["kasus_dibandingkan"] == 2 and akhir["perbandingan"]["semua"]["n"] == 8


def test_resume_ditolak_bila_rubrik_atau_sumber_berubah(lingkungan, tmp_path: Path, capsys):
    sumber = tulis_sumber(tmp_path / "sumber")
    keluaran = tmp_path / "out"
    lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, keluaran, "--model-juri", "juri-baru") == 0
    berkas = keluaran / "judge_juri-baru.json"
    data = baca(berkas)
    data["meta"]["versi_rubrik"] = "sha256:000000000000"
    berkas.write_text(json.dumps(data), encoding="utf-8")
    assert jalankan_cli(sumber, keluaran, "--model-juri", "juri-baru", "--resume") == 2
    assert "nilai lama tidak sebanding" in capsys.readouterr().err
    data["meta"]["versi_rubrik"], data["meta"]["berkas_sumber"] = ej.versi_rubrik(RUBRIK_ASLI), "tempat/lain.json"
    berkas.write_text(json.dumps(data), encoding="utf-8")
    assert jalankan_cli(sumber, keluaran, "--model-juri", "juri-baru", "--resume") == 2


def test_resume_tanpa_berkas_keluaran_menilai_semua(lingkungan, tmp_path: Path):
    sumber = tulis_sumber(tmp_path / "sumber")
    klien = lingkungan.atur(json_skor(SKOR_BARU["S1"]), json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru", "--resume") == 0
    assert len(klien.panggilan) == 2


def test_jeda_antar_penilaian_bukan_sebelum_yang_pertama_dan_tidak_untuk_yang_dilewati(tmp_path: Path):
    data = baca(tulis_sumber(tmp_path, dengan_galat=True))
    data["hasil"].insert(0, data["hasil"].pop())                                              # S3 (galat_agen) di urutan pertama
    jeda: List[float] = []
    klien = KlienJuri(json_skor((4, 4, 4, 4)))
    ej.jalankan_nilai_ulang(data["hasil"], ej.Juri(klien, "R"), {"model_juri": "j"}, tmp_path / "o", "judge_j",
                            jeda_detik=7.0, tidur=jeda.append, cetak=lambda _s: None)
    assert len(klien.panggilan) == 2 and jeda == [7.0]


def test_keluaran_juri_rusak_dicatat_dan_ulang_juri_dihormati(lingkungan, tmp_path: Path):
    sumber = tulis_sumber(tmp_path / "sumber")
    klien = lingkungan.atur("bukan json", json_skor(SKOR_BARU["S1"]), "bukan json", json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru", "--ulang-juri", "1") == 0      # tiap kasus: gagal lalu berhasil
    assert len(klien.panggilan) == 4 and "tidak dapat dipakai" in klien.panggilan[1]["isi"]
    data = baca(tmp_path / "out" / "judge_juri-baru.json")
    assert [h["percobaan_juri"] for h in data["hasil"]] == [2, 2]
    lingkungan.atur("bukan json")
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru", "--ulang-juri", "0", "--timpa") == 1
    data = baca(tmp_path / "out" / "judge_juri-baru.json")
    assert [h["status"] for h in data["hasil"]] == [ej.STATUS_JURI_GAGAL] * 2 and data["meta"]["status"] == "selesai_dengan_galat"
    assert data["perbandingan"]["kasus_dibandingkan"] == 0


def test_only_membatasi_kasus_yang_dinilai_ulang(lingkungan, tmp_path: Path):
    sumber = tulis_sumber(tmp_path / "sumber")
    klien = lingkungan.atur(json_skor(SKOR_BARU["S2"]))
    assert jalankan_cli(sumber, tmp_path / "out", "--model-juri", "juri-baru", "--only", "S2") == 0
    data = baca(tmp_path / "out" / "judge_juri-baru.json")
    assert [h["id"] for h in data["hasil"]] == ["S2"] and len(klien.panggilan) == 1 and data["meta"]["jumlah_kasus"] == 1


def test_mode_biasa_tetap_menulis_judge_json_tanpa_bagian_perbandingan(tmp_path: Path):
    hasil = [rec_sumber("S1", SKOR_ASLI["S1"])]
    jalur_json, jalur_md = ej.tulis_hasil(tmp_path, {"model_agen": "a", "model_juri": "j", "status": "selesai"}, hasil)
    assert (jalur_json.name, jalur_md.name) == ("judge.json", "judge.md")
    assert "perbandingan" not in baca(jalur_json) and "Perbandingan juri" not in jalur_md.read_text(encoding="utf-8")
