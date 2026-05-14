"""
Chroma vector store for filing/news chunks (per-ticker filter).

Use either embedded persistence (default) or a standalone Chroma server:

  # Embedded (no separate process)
  # optional: CHROMA_PATH=./chroma_db

  # Server mode (e.g. docker compose chroma on 8002)
  CHROMA_HOST=127.0.0.1
  CHROMA_PORT=8002
"""

from __future__ import annotations

import json
import os
from typing import Any, Optional

from dotenv import load_dotenv

from paths import REPO_ROOT

load_dotenv(REPO_ROOT / ".env")

CHROMA_PATH = os.getenv("CHROMA_PATH", str(REPO_ROOT / "chroma_db"))
CHROMA_HOST = os.getenv("CHROMA_HOST", "").strip()
CHROMA_PORT = int(os.getenv("CHROMA_PORT", "8002"))
COLLECTION_NAME = os.getenv("CHROMA_COLLECTION", "intelliportfolio_kb")

_client: Any = None
_collection: Any = None


def chroma_enabled() -> bool:
    return os.getenv("CHROMA_DISABLED", "").strip().lower() not in (
        "1", "true", "yes", "on",
    )


def get_collection():
    """Lazy Chroma collection (PersistentClient or HttpClient)."""
    global _client, _collection
    if _collection is not None:
        return _collection
    import chromadb

    if CHROMA_HOST:
        _client = chromadb.HttpClient(host=CHROMA_HOST, port=CHROMA_PORT)
    else:
        _client = chromadb.PersistentClient(path=CHROMA_PATH)
    _collection = _client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
    )
    return _collection


def reset_client_cache() -> None:
    """Test / reload support."""
    global _client, _collection
    _client = None
    _collection = None


def upsert_ticker_vectors(
    ticker: str,
    chunks: list[dict],
    embeddings: list[list[float]],
    embedding_model: str,
) -> None:
    """Upsert all chunks for a ticker (ids are stable across rebuilds)."""
    if not chroma_enabled():
        return
    col = get_collection()
    ticker_u = ticker.upper()
    ids = [f"{ticker_u}_{int(c['id'])}" for c in chunks]
    documents = [c["text"] for c in chunks]
    metadatas: list[dict[str, Any]] = []
    for c in chunks:
        sm = c.get("source_meta") or {}
        metadatas.append(
            {
                "ticker": ticker_u,
                "chunk_id": int(c["id"]),
                "source_type": str(c.get("source_type", "")),
                "source_id": str(c.get("source_id", ""))[:500],
                "embedding_model": embedding_model[:200],
                "source_meta_json": json.dumps(sm, default=str)[:8000],
            }
        )
    col.upsert(
        ids=ids,
        embeddings=embeddings,
        documents=documents,
        metadatas=metadatas,
    )


def query_ticker(
    ticker: str,
    query_embedding: list[float],
    top_k: int,
) -> Optional[list[dict[str, Any]]]:
    """Return ranked chunks or None if Chroma is disabled / empty / error."""
    if not chroma_enabled():
        return None
    try:
        col = get_collection()
    except Exception:
        return None
    ticker_u = ticker.upper()
    try:
        res = col.query(
            query_embeddings=[query_embedding],
            n_results=max(1, top_k),
            where={"ticker": ticker_u},
            include=["metadatas", "documents", "distances"],
        )
    except Exception:
        return None
    ids_out = (res.get("ids") or [[]])[0]
    if not ids_out:
        return []
    docs = (res.get("documents") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]
    out: list[dict[str, Any]] = []
    for i, _id in enumerate(ids_out):
        meta = metas[i] if i < len(metas) else {}
        try:
            sm = json.loads((meta or {}).get("source_meta_json") or "{}")
        except Exception:
            sm = {}
        chunk_id = int((meta or {}).get("chunk_id", -1))
        out.append(
            {
                "chunk_id": chunk_id,
                "similarity": round(1.0 - float(dists[i]), 4) if i < len(dists) else 0.0,
                "source_type": (meta or {}).get("source_type", ""),
                "source_id": (meta or {}).get("source_id", ""),
                "source_meta": sm,
                "text": docs[i] if i < len(docs) else "",
            }
        )
    return out
