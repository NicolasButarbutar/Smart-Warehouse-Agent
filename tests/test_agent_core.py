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

import agent_cli
import agent_core
from llm_client import FakeLLM, LLMResponse, ToolCall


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
    assert dup_obs["ok"] is False
    assert "duplikat" in dup_obs["error"].lower()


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
