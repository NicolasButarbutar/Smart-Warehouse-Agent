"""Adaptor RAG basis pengetahuan untuk agen ReAct."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Optional

os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")

from kb import config as cfg
from kb.lexical import BM25Index
from kb.retriever import Retriever
from kb.vector_store import ChromaKnowledgeBase

_CACHED_RETRIEVER: Optional[Retriever] = None


class KBNotReadyError(FileNotFoundError):
    """Dilempar saat konfigurasi atau vectorstore basis pengetahuan belum tersedia."""


def reset_cache() -> None:
    """Mengosongkan cache retriever (berguna untuk pengujian)."""
    global _CACHED_RETRIEVER
    _CACHED_RETRIEVER = None


def build_retriever(
    config_path: Optional[Path] = None,
    vectorstore_dir: Optional[Path] = None,
    collection_name: Optional[str] = None,
    embedder: Any = None,
) -> Retriever:
    """Merakit Retriever dari kb_config.json dan ChromaDB."""
    conf_path = config_path or cfg.KB_CONFIG_PATH
    vs_dir = vectorstore_dir or cfg.VECTORSTORE_DIR
    coll_name = collection_name or cfg.COLLECTION_NAME

    if not conf_path.exists():
        raise KBNotReadyError(
            f"Konfigurasi basis pengetahuan tidak ditemukan: {conf_path}. "
            "Jalankan `uv run python src/kb_pipeline.py ingest` terlebih dahulu."
        )
    if not vs_dir.exists() or not any(vs_dir.iterdir()):
        raise KBNotReadyError(
            f"Direktori vectorstore tidak ditemukan atau kosong: {vs_dir}. "
            "Jalankan `uv run python src/kb_pipeline.py ingest` terlebih dahulu."
        )

    conf = cfg.KBConfig.load(conf_path)
    if embedder is None:
        from kb.embeddings import SentenceTransformerEmbedder

        embedder = SentenceTransformerEmbedder(conf.model_name)

    store = ChromaKnowledgeBase(vs_dir, coll_name)
    data = store.collection.get(include=["documents", "metadatas"])
    bm25 = BM25Index(data["ids"], data["documents"], data["metadatas"])
    return Retriever(store, embedder, bm25, conf.threshold)


def get_retriever() -> Retriever:
    """Mengembalikan Retriever yang di-cache (lazy-loaded)."""
    global _CACHED_RETRIEVER
    if _CACHED_RETRIEVER is None:
        _CACHED_RETRIEVER = build_retriever()
    return _CACHED_RETRIEVER


def cari_dokumen(
    kueri: str,
    kategori: Optional[str] = None,
    jenis: Optional[str] = None,
    *,
    retriever: Optional[Retriever] = None,
) -> Dict[str, Any]:
    """Mencari potongan dokumen kebijakan/SOP gudang secara hybrid (vektor + BM25).

    Ambang batas (tau) hanya dipakai sebagai sinyal `di_bawah_ambang`;
    potongan hasil tetap dikembalikan agar agen dapat menilai keterjawaban.
    """
    ret = retriever or get_retriever()
    where: Dict[str, Any] = {k: v for k, v in (("kategori", kategori), ("jenis", jenis)) if v}
    if len(where) > 1:
        where = {"$and": [{k: v} for k, v in where.items()]}

    response = ret.search(kueri, k=5, mode="hybrid", where=where or None)
    potongan = [
        {
            "doc_id": hit.metadata.get("doc_id", ""),
            "judul": hit.metadata.get("judul", ""),
            "bab": hit.metadata.get("bab", ""),
            "chunk_id": hit.id,
            "teks": hit.text,
            "similarity": hit.similarity,
        }
        for hit in response.hits
    ]
    return {
        "kueri": kueri,
        "top_similarity": response.top_similarity,
        "di_bawah_ambang": response.rejected,
        "potongan": potongan,
    }
