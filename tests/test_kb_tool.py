"""Pengujian adaptor RAG src/kb_tool.py tanpa model eksternal."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import kb_tool
from kb import config as cfg
from kb_helpers import HashingEmbedder
from kb.lexical import BM25Index
from kb.retriever import Retriever
from kb.vector_store import ChromaKnowledgeBase


@pytest.fixture()
def temp_kb(tmp_path: Path):
    kb_tool.reset_cache()
    conf_path = tmp_path / "kb_config.json"
    vs_dir = tmp_path / "vectorstore"
    conf = cfg.KBConfig(model_name="hash", chunk_words=70, overlap_words=14, threshold=0.25)
    conf.save(conf_path)

    embedder = HashingEmbedder()
    store = ChromaKnowledgeBase(vs_dir, "test_kb")
    docs = [
        "Suhu ruang pendingin rantai dingin harus dijaga antara 2 sampai 8 derajat Celsius.",
        "Jadwal shift malam dimulai pukul 22:00 hingga 06:00 dengan istirahat 1 jam.",
        "Prosedur karantina barang rusak dilakukan di zona B3 sebelum pemusnahan.",
    ]
    metas = [
        {"doc_id": "SOP-03", "judul": "SOP Rantai Dingin", "bab": "Bab 2", "kategori": "Rantai Dingin", "jenis": "SOP"},
        {"doc_id": "KEB-01", "judul": "Kebijakan Shift", "bab": "Bab 1", "kategori": "SDM", "jenis": "Kebijakan"},
        {"doc_id": "SOP-05", "judul": "SOP Karantina", "bab": "Bab 3", "kategori": "Kualitas", "jenis": "SOP"},
    ]
    ids = ["SOP-03_0", "KEB-01_0", "SOP-05_0"]
    embs = embedder.encode(docs)
    store.client.get_or_create_collection("test_kb").upsert(
        ids=ids, documents=docs, metadatas=metas, embeddings=embs.tolist()
    )

    ret = kb_tool.build_retriever(
        config_path=conf_path,
        vectorstore_dir=vs_dir,
        collection_name="test_kb",
        embedder=embedder,
    )
    return ret, conf_path, vs_dir


def test_build_retriever_missing_config(tmp_path: Path):
    with pytest.raises(kb_tool.KBNotReadyError, match="Konfigurasi basis pengetahuan"):
        kb_tool.build_retriever(
            config_path=tmp_path / "missing.json",
            vectorstore_dir=tmp_path / "vs",
            embedder=HashingEmbedder(),
        )


def test_build_retriever_missing_vectorstore(tmp_path: Path):
    conf_path = tmp_path / "kb_config.json"
    cfg.KBConfig(model_name="hash", chunk_words=70, overlap_words=14, threshold=0.25).save(conf_path)
    with pytest.raises(kb_tool.KBNotReadyError, match="vectorstore"):
        kb_tool.build_retriever(
            config_path=conf_path,
            vectorstore_dir=tmp_path / "empty_vs",
            embedder=HashingEmbedder(),
        )


def test_cari_dokumen_returns_expected_fields(temp_kb):
    ret, _, _ = temp_kb
    res = kb_tool.cari_dokumen("suhu ruang pendingin rantai dingin", retriever=ret)
    assert res["kueri"] == "suhu ruang pendingin rantai dingin"
    assert "top_similarity" in res
    assert "di_bawah_ambang" in res
    assert len(res["potongan"]) >= 1
    first = res["potongan"][0]
    assert set(first.keys()) == {"doc_id", "judul", "bab", "chunk_id", "teks", "similarity"}
    assert first["doc_id"] == "SOP-03"


def test_cari_dokumen_with_metadata_filter(temp_kb):
    ret, _, _ = temp_kb
    res = kb_tool.cari_dokumen("jadwal", kategori="SDM", jenis="Kebijakan", retriever=ret)
    assert len(res["potongan"]) == 1
    assert res["potongan"][0]["doc_id"] == "KEB-01"


def test_cari_dokumen_still_returns_hits_below_threshold(temp_kb):
    ret, _, _ = temp_kb
    ret.threshold = 0.99  # paksa di bawah ambang
    res = kb_tool.cari_dokumen("prosedur karantina barang", retriever=ret)
    assert res["di_bawah_ambang"] is True
    assert len(res["potongan"]) >= 1


def test_build_retriever_memakai_path_bawaan(temp_kb, monkeypatch):
    _, conf_path, vs_dir = temp_kb
    monkeypatch.setattr(cfg, "KB_CONFIG_PATH", conf_path)
    monkeypatch.setattr(cfg, "VECTORSTORE_DIR", vs_dir)
    monkeypatch.setattr(cfg, "COLLECTION_NAME", "test_kb")
    ret = kb_tool.build_retriever(embedder=HashingEmbedder())
    assert ret.threshold == 0.25
    assert kb_tool.cari_dokumen("rantai dingin", retriever=ret)["potongan"]
