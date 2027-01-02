"""Pengujian agen ReAct (src/agent_core.py & src/agent_cli.py) tanpa jaringan/Gemini asli."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict

import pytest
from fastmcp import FastMCP

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import agent_cli  # noqa: E402
import agent_core  # noqa: E402
from llm_client import FakeLLM, LLMResponse, ToolCall  # noqa: E402


def _make_test_mcp() -> FastMCP:
    mcp = FastMCP("test-warehouse")

    @mcp.tool()
    def cek_stok(sku: str) -> Dict[str, Any]:
        """Cek stok SKU di gudang."""
        if sku == "INVALID":
            return {
                "ok": False,
                "error": "SKU tidak ditemukan",
                "saran": "Gunakan format SKU-001",
            }
        return {"ok": True, "sku": sku, "stok": 42, "zona": "A1"}

    return mcp


def _fake_rag(kueri: str, kategori: str | None = None, jenis: str | None = None) -> Dict[str, Any]:
    if "samar" in kueri.lower():
        return {
            "kueri": kueri,
            "top_similarity": 0.15,
            "di_bawah_ambang": True,
            "potongan": [],
        }
    return {
        "kueri": kueri,
        "top_similarity": 0.85,
        "di_bawah_ambang": False,
        "potongan": [
            {
                "doc_id": "SOP-03",
                "judul": "SOP Rantai Dingin",
                "bab": "Bab 2",
                "chunk_id": "SOP-03_0",
                "teks": "Suhu ruang pendingin wajib 2-8 derajat Celsius.",
                "similarity": 0.85,
            }
        ],
    }


def test_agent_chooses_rag():
    llm = FakeLLM([
        LLMResponse(
            text="Saya perlu mencari kebijakan suhu di basis pengetahuan.",
            tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu rantai dingin"})],
        ),
        LLMResponse(text="Suhu ruang pendingin wajib 2-8 derajat Celsius [SOP-03, Bab 2]."),
    ])
    res = agent_core.run_agent("Berapa suhu ruang pendingin?", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    assert res.stopped_reason == "final_answer"
    assert res.citations_valid is True
    assert "cari_dokumen" in res.tools_used
    assert "[SOP-03, Bab 2]" in res.answer


def test_agent_chooses_mcp():
    llm = FakeLLM([
        LLMResponse(
            text="Saya akan mengecek stok SKU-001.",
            tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})],
        ),
        LLMResponse(text="Stok SKU-001 saat ini adalah 42 unit di zona A1."),
    ])
    res = agent_core.run_agent("Berapa stok SKU-001?", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    assert res.stopped_reason == "final_answer"
    assert "cek_stok" in res.tools_used
    assert "42" in res.answer


def test_agent_multistep_rag_and_mcp():
    llm = FakeLLM([
        LLMResponse(
            text="Cek SOP suhu dulu.",
            tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu rantai dingin"})],
        ),
        LLMResponse(
            text="Sekarang cek stok SKU-001.",
            tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})],
        ),
        LLMResponse(text="Stok SKU-001 adalah 42 unit [SOP-03, Bab 2]."),
    ])
    res = agent_core.run_agent("Cek stok SKU-001 dan aturan suhunya.", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    assert res.tools_used == ["cari_dokumen", "cek_stok"]
    assert res.citations_valid is True


def test_agent_stops_at_max_steps():
    # Selalu memanggil alat dengan argumen berbeda agar tidak terkena duplikat
    script = [
        LLMResponse(
            text=f"Langkah {i}",
            tool_calls=[ToolCall(name="cek_stok", args={"sku": f"SKU-{i:03d}"})],
        )
        for i in range(1, 5)
    ]
    llm = FakeLLM(script)
    res = agent_core.run_agent("Loop terus", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag, max_steps=3)
    assert res.stopped_reason == "MAX_STEPS"
    assert len(res.trace) == 3


def test_agent_rejects_duplicate_tool_call():
    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(text="Stok SKU-001 adalah 42 unit."),
    ])
    res = agent_core.run_agent("Cek stok", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    dup_obs = res.trace[1].observation
    assert set(dup_obs) == {"ok", "kode", "pesan", "saran"}
    assert dup_obs["ok"] is False and dup_obs["kode"] == "PANGGILAN_DUPLIKAT"


def test_agent_self_corrects_after_ok_false():
    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "INVALID"})]),
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(text="Setelah perbaikan, stok SKU-001 adalah 42 unit."),
    ])
    res = agent_core.run_agent("Cek stok", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    assert res.trace[0].observation["ok"] is False
    assert "saran" in res.trace[0].observation
    assert res.trace[1].observation["ok"] is True
    assert "42" in res.answer


def test_agent_reformulates_when_below_threshold():
    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "istilah samar"})]),
        LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu rantai dingin"})]),
        LLMResponse(text="Suhu ruang pendingin wajib 2-8 derajat Celsius [SOP-03, Bab 2]."),
    ])
    res = agent_core.run_agent("Berapa suhu kulkas?", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    assert res.trace[0].observation["di_bawah_ambang"] is True
    assert res.trace[1].observation["di_bawah_ambang"] is False
    assert res.citations_valid is True


def test_agent_detects_and_fixes_fake_citation():
    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu rantai dingin"})]),
        LLMResponse(text="Suhu wajib 2-8 derajat Celsius [KEB-99, Bab 9]."),
        LLMResponse(text="Suhu wajib 2-8 derajat Celsius [SOP-03, Bab 2]."),
    ])
    res = agent_core.run_agent("Berapa suhu?", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    assert res.citations_valid is True
    assert "[SOP-03, Bab 2]" in res.answer


def test_agent_safe_refusal():
    llm = FakeLLM([
        LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "istilah samar"})]),
        LLMResponse(text=agent_core.REFUSAL_SENTENCE),
    ])
    res = agent_core.run_agent("Apakah ada kebijakan THR?", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    assert res.answer == agent_core.REFUSAL_SENTENCE
    assert res.citations_valid is True


def test_transcript_saved_json_and_md_truncates_long_obs(tmp_path: Path):
    long_text = "A" * 600

    def long_rag(kueri: str, **_kwargs: Any) -> Dict[str, Any]:
        return {
            "kueri": kueri,
            "top_similarity": 0.9,
            "di_bawah_ambang": False,
            "potongan": [
                {
                    "doc_id": "SOP-03",
                    "judul": "SOP Rantai Dingin",
                    "bab": "Bab 2",
                    "chunk_id": "SOP-03_0",
                    "teks": long_text,
                    "similarity": 0.9,
                }
            ],
        }

    llm = FakeLLM([
        LLMResponse(
            text="Cari dokumen.",
            tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu"})],
        ),
        LLMResponse(text="Suhu wajib 2-8 C [SOP-03, Bab 2]."),
    ])
    res = agent_core.run_agent("Berapa suhu?", llm, mcp_target=_make_test_mcp(), rag_fn=long_rag)
    json_path, md_path = agent_cli.save_transcript(res, output_dir=tmp_path, prefix="tes_01")

    assert json_path.exists()
    assert md_path.exists()

    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert long_text in json.dumps(data)

    md_text = md_path.read_text(encoding="utf-8")
    assert "[dipotong," in md_text
    assert "## Pertanyaan" in md_text
    assert "## Ringkasan Alat yang Dipakai" in md_text


# --- Galat internal agen berformat sama dengan MCP ---------------------------

KUNCI_GALAT = {"ok", "kode", "pesan", "saran"}


def _tanya(script, **opsi):
    opsi.setdefault("mcp_target", _make_test_mcp())
    opsi.setdefault("rag_fn", _fake_rag)
    return agent_core.run_agent("tanya", FakeLLM(script), **opsi)


def _panggil_rag(**args):
    return LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args=args)])


@pytest.mark.parametrize("args,kode", [
    ({}, "ARGUMEN_KURANG"),
    ({"kueri": 5}, "TIPE_SALAH"),
    ({"kueri": "suhu", "retriever": "x"}, "ARGUMEN_TIDAK_DIKENAL"),
    ({"kueri": "suhu", "kategori": "Gudang"}, "NILAI_TIDAK_VALID"),
])
def test_argumen_cari_dokumen_divalidasi(args, kode):
    res = _tanya([_panggil_rag(**args), LLMResponse(text=agent_core.REFUSAL_SENTENCE)])
    obs = res.trace[0].observation
    assert set(obs) == KUNCI_GALAT and obs["kode"] == kode


@pytest.mark.parametrize("galat_rag,kode", [
    (RuntimeError("rahasia-internal"), "KESALAHAN_INTERNAL"),
    (agent_core.kb_tool.KBNotReadyError("indeks belum ada"), "BASIS_PENGETAHUAN_BELUM_SIAP"),
])
def test_kegagalan_rag_terstruktur(galat_rag, kode):
    def rag_rusak(**_):
        raise galat_rag

    res = _tanya([_panggil_rag(kueri="suhu"), LLMResponse(text=agent_core.REFUSAL_SENTENCE)],
                 rag_fn=rag_rusak)
    obs = res.trace[0].observation
    assert set(obs) == KUNCI_GALAT and obs["kode"] == kode
    assert "rahasia-internal" not in obs["pesan"]


def test_kegagalan_llm_tetap_menghasilkan_transkrip(tmp_path: Path):
    # Skrip habis pada panggilan kedua, meniru kuota habis di tengah sesi.
    res = _tanya([_panggil_rag(kueri="suhu")])
    assert res.stopped_reason == "GALAT_LLM"
    assert res.trace[-1].observation["kode"] == "GALAT_LLM"
    assert res.trace[0].action == "cari_dokumen"
    json_path, md_path = agent_cli.save_transcript(res, output_dir=tmp_path, prefix="gagal")
    assert json_path.exists() and md_path.exists()


def test_server_alat_gagal_terstruktur(tmp_path: Path):
    res = _tanya([], mcp_target=tmp_path / "tidak_ada.py")
    assert res.stopped_reason == "GALAT_MCP"
    assert set(res.trace[-1].observation) == KUNCI_GALAT


def test_respons_kosong_tidak_dianggap_jawaban():
    res = _tanya([LLMResponse(text=None)])
    assert res.stopped_reason == "RESPONS_KOSONG" and res.answer


def test_thought_model_masuk_transkrip():
    res = _tanya([
        LLMResponse(thought="Perlu data stok.",
                    tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(thought="Data cukup.", text="Stoknya 42 unit."),
    ])
    assert [s.thought for s in res.trace] == ["Perlu data stok.", "Data cukup."]
    assert res.answer == "Stoknya 42 unit."


def test_prompt_memuat_tanggal_acuan():
    assert "2026-10-07" in agent_core.build_system_prompt()


def test_transkrip_default_di_results():
    assert agent_cli.DEFAULT_TRANSCRIPTS_DIR == ROOT / "results" / "transcripts"


# --- Agen terhadap server MCP asli lewat stdio -------------------------------

PANGGILAN_SEMUA_ALAT = [
    ("cari_sku", {"cold": True}),
    ("cek_stok", {"sku": "SKU-M003"}),
    ("daftar_item_rak", {"rak_id": "R15"}),
    ("status_pesanan", {"id_pesanan": "ORD-20261001-001"}),
    ("daftar_pesanan", {"status": "menunggu"}),
    ("hitung_rute", {"start": "DOCK_IN", "goal": "R15"}),
    ("usulkan_rak", {"sku": "SKU-E002"}),
    ("buat_jadwal_shift", {"n_hari": 2}),
    ("periksa_aturan_forklift", {"jadwal": [{"hari": 0, "shift": "M", "staf": ["S07"]}]}),
]


def test_agen_memakai_semua_alat_mcp_lewat_stdio(tmp_path: Path):
    transport = agent_core.PythonStdioTransport(
        agent_core.DEFAULT_MCP_SERVER_PATH, args=["--db", str(tmp_path / "gudang.db")],
        keep_alive=False)
    dideklarasikan: list = []

    def skrip(contents, tools, system_prompt):
        if not dideklarasikan:
            dideklarasikan.extend(d.name for d in tools[0].function_declarations)
            return LLMResponse(tool_calls=[ToolCall(name=n, args=a, id=f"id-{n}")
                                           for n, a in PANGGILAN_SEMUA_ALAT])
        balasan = contents[-1].parts
        assert [p.function_response.id for p in balasan] == [f"id-{n}" for n, _ in PANGGILAN_SEMUA_ALAT]
        return LLMResponse(text="Selesai.")

    res = agent_core.run_agent("uji", FakeLLM(skrip), mcp_target=transport, rag_fn=_fake_rag)

    nama = [n for n, _ in PANGGILAN_SEMUA_ALAT]
    assert set(dideklarasikan) == {"cari_dokumen", *nama} and len(dideklarasikan) == 10
    assert res.stopped_reason == "final_answer" and res.tools_used == nama
    assert [s.observation["ok"] for s in res.trace] == [True] * len(nama)


# --- Batas koreksi diri & penanganan sitasi pasca-perbaikan ------------------

def test_sitasi_palsu_tetap_tidak_valid_diganti_refusal():
    res = _tanya([
        _panggil_rag(kueri="suhu rantai dingin"),
        LLMResponse(text="Suhu wajib 2-8 derajat Celsius [KEB-99, Bab 9]."),
        LLMResponse(text="Suhu tetap 2-8 derajat Celsius [KEB-99, Bab 9]."),
    ])
    assert res.answer == agent_core.REFUSAL_SENTENCE
    assert res.citations_valid is False
    assert res.citation_issues
    penutup = res.trace[-1].observation
    assert penutup["tindakan_sitasi"] == "ganti_refusal"
    assert "[KEB-99, Bab 9]" in penutup["sitasi_tidak_valid"]
    assert penutup["alasan"]


def test_kurang_sitasi_setelah_perbaikan_ditambah_peringatan():
    res = _tanya([
        _panggil_rag(kueri="suhu rantai dingin"),
        LLMResponse(text="Suhu ruang pendingin wajib 2-8 derajat Celsius."),
        LLMResponse(text="Suhu ruang pendingin wajib 2-8 derajat Celsius."),
    ])
    assert res.answer.startswith("Suhu ruang pendingin wajib 2-8 derajat Celsius.")
    assert agent_core.CITATION_WARNING in res.answer
    assert res.citations_valid is False
    penutup = res.trace[-1].observation
    assert penutup["tindakan_sitasi"] == "tambah_peringatan"
    assert penutup["alasan"]


def test_batas_perumusan_ulang_cari_dokumen():
    dipanggil = []

    def rag_hitung(kueri: str, **_kwargs: Any) -> Dict[str, Any]:
        dipanggil.append(kueri)
        return _fake_rag(kueri)

    res = _tanya(
        [
            _panggil_rag(kueri="istilah samar 1"),
            _panggil_rag(kueri="istilah samar 2"),
            _panggil_rag(kueri="istilah samar 3"),
            _panggil_rag(kueri="istilah samar 4"),
            LLMResponse(text=agent_core.REFUSAL_SENTENCE),
        ],
        rag_fn=rag_hitung,
    )
    assert dipanggil == ["istilah samar 1", "istilah samar 2", "istilah samar 3"]
    obs = res.trace[3].observation
    assert set(obs) == KUNCI_GALAT
    assert obs["ok"] is False and obs["kode"] == "BATAS_PERUMUSAN_ULANG"
    assert res.answer == agent_core.REFUSAL_SENTENCE


def test_batas_perumusan_ulang_maks_2x_per_sesi_meski_sempat_berhasil():
    dipanggil = []

    def rag_hitung(kueri: str, **_kwargs: Any) -> Dict[str, Any]:
        dipanggil.append(kueri)
        return _fake_rag(kueri)

    res = _tanya(
        [
            _panggil_rag(kueri="istilah samar 1"),
            _panggil_rag(kueri="suhu rantai dingin"),
            _panggil_rag(kueri="istilah samar 2"),
            _panggil_rag(kueri="istilah samar 3"),
            _panggil_rag(kueri="istilah samar 4"),
            LLMResponse(text=agent_core.REFUSAL_SENTENCE),
        ],
        rag_fn=rag_hitung,
    )
    assert len(dipanggil) == 4
    obs = res.trace[4].observation
    assert obs["ok"] is False and obs["kode"] == "BATAS_PERUMUSAN_ULANG"


def test_batas_coba_ulang_alat_mcp():
    mcp = FastMCP("test-retry")
    terpanggil = []

    @mcp.tool()
    def cek_stok(sku: str) -> Dict[str, Any]:
        terpanggil.append(sku)
        if sku.startswith("INVALID"):
            return {"ok": False, "kode": "FORMAT_SALAH", "pesan": "Salah", "saran": "Pakai SKU-001"}
        return {"ok": True, "sku": sku, "stok": 10}

    res = _tanya(
        [
            LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "INVALID1"})]),
            LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "INVALID2"})]),
            LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
            LLMResponse(text="Maaf, cek stok gagal."),
        ],
        mcp_target=mcp,
    )
    assert terpanggil == ["INVALID1", "INVALID2"]
    obs = res.trace[2].observation
    assert set(obs) == KUNCI_GALAT
    assert obs["ok"] is False and obs["kode"] == "BATAS_COBA_ULANG"


def test_coba_ulang_mcp_berhasil_tetap_izinkan_panggilan_berikutnya():
    res = _tanya([
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "INVALID"})]),
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-002"})]),
        LLMResponse(text="Stok SKU-001 dan SKU-002 masing-masing 42."),
    ])
    assert [s.observation["ok"] for s in res.trace] == [False, True, True]


def test_perbaikan_sitasi_menyodorkan_sitasi_sah_tanpa_placeholder():
    terlihat = []

    def skrip(contents, tools, system_prompt):
        terlihat.append(contents[-1].parts[0].text)
        if len(terlihat) == 1:
            return _panggil_rag(kueri="suhu rantai dingin")
        if len(terlihat) == 2:
            return LLMResponse(text="Suhu wajib 2-8 derajat Celsius [SOP-03, Bab 1].")
        return LLMResponse(text="Suhu wajib 2-8 derajat Celsius [SOP-03, Bab 2].")

    res = _tanya(skrip)
    perintah = terlihat[-1]
    assert "[SOP-03, Bab 2]" in perintah
    assert "[doc_id, bab]" not in perintah
    assert res.citations_valid is True


# --- Galat alat bukan penolakan pengetahuan ---------------------------------

def _panggil_stok(sku: str) -> LLMResponse:
    return LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": sku})])


def _teks_pengguna(contents) -> list:
    return [p.text for c in contents if c.role == "user" for p in c.parts if p.text]


def test_prompt_membedakan_galat_alat_dari_penolakan_pengetahuan():
    prompt = agent_core.build_system_prompt()
    assert "HANYA untuk pertanyaan pengetahuan" in prompt
    assert "JANGAN memakai kalimat penolakan baku hanya karena alat MCP mengembalikan `ok: false`" in prompt
    assert "baca `pesan` dan `saran`" in prompt
    assert "jelaskan kepada pengguna apa yang tidak mungkin" in prompt


def test_refusal_setelah_galat_alat_diminta_revisi_lalu_coba_ulang():
    llm = FakeLLM([
        _panggil_stok("INVALID"),
        LLMResponse(text=agent_core.REFUSAL_SENTENCE),
        _panggil_stok("SKU-001"),
        LLMResponse(text="SKU yang diminta tidak valid; stok SKU-001 adalah 42 unit."),
    ])
    res = agent_core.run_agent("Cek stok", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)

    assert res.stopped_reason == "final_answer"
    assert "42" in res.answer and res.answer != agent_core.REFUSAL_SENTENCE
    pengaman = [s for s in res.trace if isinstance(s.observation, dict)
                and s.observation.get("tindakan_galat_alat") == "minta_revisi"]
    assert len(pengaman) == 1
    assert pengaman[0].observation["alat"] == "cek_stok"
    assert pengaman[0].observation["coba_ulang_tersisa"] is True
    assert [s.observation["ok"] for s in res.trace if s.action] == [False, True]


def test_perintah_revisi_memuat_pesan_saran_dan_larangan_refusal():
    dilihat = []

    def skrip(contents, tools, system_prompt):
        dilihat.append(_teks_pengguna(contents))
        return [_panggil_stok("INVALID"), LLMResponse(text=agent_core.REFUSAL_SENTENCE),
                LLMResponse(text="Gagal karena SKU tidak ditemukan.")][len(dilihat) - 1]

    _tanya(skrip)
    perintah = dilihat[-1][-1]
    assert "cek_stok" in perintah and "Gunakan format SKU-001" in perintah
    assert "BUKAN alasan memakai kalimat penolakan baku" in perintah


def test_pengaman_menghormati_batas_coba_ulang():
    mcp = FastMCP("test-batas")
    terpanggil = []

    @mcp.tool()
    def cek_stok(sku: str) -> Dict[str, Any]:
        terpanggil.append(sku)
        return {"ok": False, "kode": "TIDAK_LAYAK", "pesan": "Tidak ada stok.", "saran": "Coba SKU lain."}

    dilihat = []

    def skrip(contents, tools, system_prompt):
        dilihat.append(_teks_pengguna(contents))
        return [
            _panggil_stok("A"), _panggil_stok("B"),
            LLMResponse(text=agent_core.REFUSAL_SENTENCE),
            _panggil_stok("C"),
            LLMResponse(text="Stok tidak tersedia: Tidak ada stok."),
        ][len(dilihat) - 1]

    res = _tanya(skrip, mcp_target=mcp)
    assert terpanggil == ["A", "B"]  # percobaan ketiga ditolak agen, bukan dijalankan
    obs_batas = [s.observation for s in res.trace if s.action and s.observation.get("kode") == "BATAS_COBA_ULANG"]
    assert len(obs_batas) == 1
    assert "jangan memanggilnya lagi" in dilihat[3][-1]
    pengaman = next(s.observation for s in res.trace
                    if isinstance(s.observation, dict) and "tindakan_galat_alat" in s.observation)
    assert pengaman["coba_ulang_tersisa"] is False
    assert res.answer == "Stok tidak tersedia: Tidak ada stok."


def test_pengaman_hanya_sekali():
    llm = FakeLLM([
        _panggil_stok("INVALID"),
        LLMResponse(text=agent_core.REFUSAL_SENTENCE),
        LLMResponse(text=agent_core.REFUSAL_SENTENCE),
    ])
    res = agent_core.run_agent("Cek stok", llm, mcp_target=_make_test_mcp(), rag_fn=_fake_rag)
    assert res.answer == agent_core.REFUSAL_SENTENCE
    assert sum(1 for s in res.trace if isinstance(s.observation, dict)
               and "tindakan_galat_alat" in s.observation) == 1


def test_penolakan_pengetahuan_tidak_memicu_pengaman():
    # Refusal setelah RAG di bawah ambang, tanpa galat alat MCP: tidak ada revisi.
    res = _tanya([_panggil_rag(kueri="istilah samar"), LLMResponse(text=agent_core.REFUSAL_SENTENCE)])
    assert res.answer == agent_core.REFUSAL_SENTENCE
    assert not any(isinstance(s.observation, dict) and "tindakan_galat_alat" in s.observation
                   for s in res.trace)


def test_refusal_setelah_alat_mcp_sukses_tidak_memicu_pengaman():
    res = _tanya([_panggil_stok("SKU-001"), LLMResponse(text=agent_core.REFUSAL_SENTENCE)])
    assert res.answer == agent_core.REFUSAL_SENTENCE
    assert not any(isinstance(s.observation, dict) and "tindakan_galat_alat" in s.observation
                   for s in res.trace)


# --- Thought eksplisit (ReAct) dan kepatuhan kebijakan -----------------------

def test_prompt_mewajibkan_argumen_alasan_pada_setiap_alat():
    prompt = agent_core.build_system_prompt()
    assert "argumen `alasan` yang WAJIB diisi pada SETIAP panggilan" in prompt
    assert "`cari_dokumen` dan semua alat MCP" in prompt


def test_teks_sebelum_aksi_tercatat_sebagai_thought_tanpa_ringkasan_bawaan():
    res = _tanya([
        LLMResponse(text="Thought: Saya perlu stok terkini, jadi memanggil cek_stok.",
                    tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(text="Stok SKU-001 adalah 42 unit."),
    ])
    langkah = res.trace[0]
    assert langkah.action == "cek_stok"
    # Awalan dibuang agar transkrip tidak berbunyi "Thought: Thought: ...".
    assert langkah.thought == "Saya perlu stok terkini, jadi memanggil cek_stok."
    assert agent_cli.format_transcript_md(res).count("Thought: Saya") == 0
    assert "- **Thought**: Saya perlu stok terkini" in agent_cli.format_transcript_md(res)


def test_thought_bawaan_dan_teks_aksi_digabung():
    res = _tanya([
        LLMResponse(thought="Ringkasan penalaran bawaan.", text="thought: Memanggil cek_stok.",
                    tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(text="Selesai."),
    ])
    assert res.trace[0].thought == "Ringkasan penalaran bawaan.\nMemanggil cek_stok."


def test_satu_thought_untuk_beberapa_aksi_dalam_satu_putaran():
    res = _tanya([
        LLMResponse(text="Thought: Butuh dua stok sekaligus.",
                    tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"}),
                                ToolCall(name="cek_stok", args={"sku": "SKU-002"})]),
        LLMResponse(text="Selesai."),
    ])
    assert [s.thought for s in res.trace] == ["Butuh dua stok sekaligus.", None]


def test_prompt_kepatuhan_wajib_cari_dokumen_dan_sitasi():
    prompt = agent_core.build_system_prompt()
    assert "KEPATUHAN" in prompt and "KEDUANYA" in prompt
    assert "KEB-01" in prompt
    assert "kutip dengan sitasi" in prompt
    assert "Jangan menyimpulkan isi kebijakan hanya dari deskripsi alat" in prompt


def test_prompt_saran_harus_realistis():
    prompt = agent_core.build_system_prompt()
    assert "HARUS realistis dan berdasar data keluaran alat" in prompt
    assert "satu operator forklift tidak mungkin mengisi semua shift" in prompt
    assert "menambah operator forklift berlisensi" in prompt


def test_alur_kepatuhan_kebijakan_memakai_dokumen_dan_alat_dengan_sitasi():
    def rag_keb(kueri: str, **_kw: Any) -> Dict[str, Any]:
        return {
            "kueri": kueri, "top_similarity": 0.8, "di_bawah_ambang": False,
            "potongan": [{"doc_id": "KEB-01", "judul": "Kebijakan Penjadwalan Shift",
                          "bab": "2. Aturan Penugasan, Kuota, dan Operator Forklift",
                          "chunk_id": "KEB-01_1", "teks": "Setiap shift minimal satu operator forklift.",
                          "similarity": 0.8}],
        }

    res = _tanya([
        LLMResponse(text="Thought: Cari kebijakan jadwal dulu.",
                    tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "operator forklift per shift"})]),
        LLMResponse(text="Thought: Periksa datanya dengan alat.",
                    tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(text="Setiap shift wajib punya operator forklift "
                         "[KEB-01, 2. Aturan Penugasan, Kuota, dan Operator Forklift]; "
                         "satu operator tidak cukup, tambahkan operator berlisensi."),
    ], rag_fn=rag_keb)
    assert res.tools_used == ["cari_dokumen", "cek_stok"]
    assert res.citations_valid is True
    assert [s.thought for s in res.trace[:2]] == ["Cari kebijakan jadwal dulu.", "Periksa datanya dengan alat."]


# --- Argumen wajib `alasan` pada setiap alat ---------------------------------

def _deklarasi(mcp=None, rag_fn=_fake_rag):
    """Deklarasi alat yang dikirim agen ke LLM (satu panggilan generate)."""
    ditangkap = []

    def skrip(contents, tools, system_prompt):
        ditangkap.extend(tools[0].function_declarations)
        return LLMResponse(text="Selesai.")

    agent_core.run_agent("tanya", FakeLLM(skrip), mcp_target=mcp or _make_test_mcp(), rag_fn=rag_fn)
    return {d.name: d.parameters_json_schema for d in ditangkap}


def test_alasan_ada_di_skema_cari_dokumen_dan_alat_mcp_sebagai_properti_pertama_dan_wajib():
    skema = _deklarasi()
    assert set(skema) == {"cari_dokumen", "cek_stok"}
    for nama, sk in skema.items():
        assert next(iter(sk["properties"])) == "alasan", nama
        assert sk["properties"]["alasan"]["type"] == "string"
        assert sk["required"][0] == "alasan", nama
    assert "kueri" in skema["cari_dokumen"]["required"] and "sku" in skema["cek_stok"]["required"]


def test_alasan_ada_di_skema_semua_10_alat_server_asli(tmp_path: Path):
    transport = agent_core.PythonStdioTransport(
        agent_core.DEFAULT_MCP_SERVER_PATH, args=["--db", str(tmp_path / "gudang.db")],
        keep_alive=False)
    skema = _deklarasi(mcp=transport)
    assert len(skema) == 10
    for nama, sk in skema.items():
        assert next(iter(sk["properties"])) == "alasan", nama
        assert sk["required"][0] == "alasan", nama


def test_skema_asli_alat_tidak_diubah_in_place():
    mcp = _make_test_mcp()
    _deklarasi(mcp=mcp)
    _deklarasi(mcp=mcp)  # panggilan kedua tidak boleh melihat `alasan` ganda
    assert list(agent_core.CARI_DOKUMEN_DECLARATION.parameters_json_schema["required"]).count("alasan") == 1


def test_alasan_dicatat_sebagai_thought_dan_tidak_diteruskan_ke_alat():
    diterima = []

    def rag_catat(**kw):
        diterima.append(kw)
        return _fake_rag(**kw)

    res = _tanya([
        LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={
            "alasan": "Saya perlu aturan suhu penyimpanan.", "kueri": "suhu rantai dingin"})]),
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={
            "alasan": "Saya perlu stok terkini.", "sku": "SKU-001"})]),
        LLMResponse(text="Suhu 2-8 derajat Celsius [SOP-03, Bab 2]; stok 42."),
    ], rag_fn=rag_catat)

    assert diterima == [{"kueri": "suhu rantai dingin"}]
    assert [s.thought for s in res.trace] == [
        "Saya perlu aturan suhu penyimpanan.", "Saya perlu stok terkini."]
    assert res.trace[0].action_input == {"kueri": "suhu rantai dingin"}
    assert res.trace[1].action_input == {"sku": "SKU-001"}
    # Validasi argumen MCP tidak terpicu: alat berjalan normal.
    assert res.trace[0].observation["di_bawah_ambang"] is False
    assert res.trace[1].observation["ok"] is True and res.trace[1].observation["stok"] == 42


def test_alasan_diteruskan_ke_server_mcp_asli_tanpa_galat(tmp_path: Path):
    transport = agent_core.PythonStdioTransport(
        agent_core.DEFAULT_MCP_SERVER_PATH, args=["--db", str(tmp_path / "gudang.db")],
        keep_alive=False)
    res = _tanya([
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={
            "alasan": "Saya perlu stok SKU-M003.", "sku": "SKU-M003"})]),
        LLMResponse(text="Selesai."),
    ], mcp_target=transport)
    assert res.trace[0].observation["ok"] is True
    assert res.trace[0].thought == "Saya perlu stok SKU-M003."
    assert res.trace[0].action_input == {"sku": "SKU-M003"}


def test_alasan_digabung_dengan_thought_bawaan_dan_teks():
    res = _tanya([
        LLMResponse(thought="Ringkasan bawaan.", text="Thought: Teks sebelum aksi.",
                    tool_calls=[ToolCall(name="cek_stok", args={
                        "alasan": "Alasan lewat argumen.", "sku": "SKU-001"})]),
        LLMResponse(text="Selesai."),
    ])
    assert res.trace[0].thought == "Ringkasan bawaan.\nTeks sebelum aksi.\nAlasan lewat argumen."


def test_alasan_tidak_memengaruhi_deteksi_duplikat():
    res = _tanya([
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"alasan": "Alasan A.", "sku": "SKU-001"})]),
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"alasan": "Alasan B.", "sku": "SKU-001"})]),
        LLMResponse(text="Stok 42."),
    ])
    obs = res.trace[1].observation
    assert obs["ok"] is False and obs["kode"] == "PANGGILAN_DUPLIKAT"
    assert res.trace[1].thought == "Alasan B."  # alasan tetap tercatat meski ditolak


def test_alat_tetap_jalan_bila_alasan_tidak_diisi():
    res = _tanya([
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"sku": "SKU-001"})]),
        LLMResponse(tool_calls=[ToolCall(name="cari_dokumen", args={"kueri": "suhu rantai dingin"})]),
        LLMResponse(text="Stok 42; suhu 2-8 derajat Celsius [SOP-03, Bab 2]."),
    ])
    assert [s.observation.get("ok", True) for s in res.trace] == [True, True]
    assert res.trace[0].observation["stok"] == 42
    assert [s.thought for s in res.trace] == [None, None]
    assert res.stopped_reason == "final_answer"


@pytest.mark.parametrize("nilai", ["", "   ", None, 123, ["x"]])
def test_alasan_kosong_atau_bertipe_salah_tidak_menggagalkan_alat(nilai):
    res = _tanya([
        LLMResponse(tool_calls=[ToolCall(name="cek_stok", args={"alasan": nilai, "sku": "SKU-001"})]),
        LLMResponse(text="Stok 42."),
    ])
    assert res.trace[0].observation["ok"] is True
    assert res.trace[0].thought is None
    assert res.trace[0].action_input == {"sku": "SKU-001"}


def test_alat_yang_punya_argumen_alasan_sendiri_tidak_diubah():
    mcp = FastMCP("test-alasan-sendiri")
    diterima = []

    @mcp.tool()
    def usul(alasan: str) -> Dict[str, Any]:
        """Alat dengan argumen alasan miliknya sendiri."""
        diterima.append(alasan)
        return {"ok": True, "alasan_diterima": alasan}

    skema = _deklarasi(mcp=mcp)["usul"]
    assert skema["required"] == ["alasan"]
    assert "Wajib. Satu kalimat singkat" not in json.dumps(skema)

    res = _tanya([
        LLMResponse(tool_calls=[ToolCall(name="usul", args={"alasan": "Nilai milik alat."})]),
        LLMResponse(text="Selesai."),
    ], mcp_target=mcp)
    assert diterima == ["Nilai milik alat."]
    assert res.trace[0].action_input == {"alasan": "Nilai milik alat."}
    assert res.trace[0].thought is None


def test_prompt_perbaikan_terdekat_dan_larangan_menambah_istilah():
    prompt = agent_core.build_system_prompt()
    assert "perbaikan yang TERDEKAT dengan permintaan pengguna" in prompt
    assert "3 staf per shift tidak layak, coba 2 staf, bukan langsung 1" in prompt
    assert "Jangan menambah istilah, singkatan, atau rincian yang tidak ada di potongan dokumen" in prompt


def test_validate_citations_prior_chunks_tanpa_cari_dokumen_tidak_memicu_peringatan():
    prior = [{"doc_id": "SOP-03", "bab": "2. Suhu", "teks": "Suhu 2-8 C."}]
    ok, issues = agent_core.validate_citations(
        "Stok SKU-M003 saat ini 10 unit.", prior, cek_tanpa_sitasi=False
    )
    assert ok and issues == []

    ok2, issues2 = agent_core.validate_citations(
        "Suhu wajib dijaga.", prior, cek_tanpa_sitasi=True
    )
    assert not ok2 and any("tanpa menyertakan sitasi" in i for i in issues2)
