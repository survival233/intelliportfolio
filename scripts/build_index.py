"""
Build per-ticker vector index (hybrid: equity filings + crypto profiles + news).

Chunks all available text for a ticker with tiktoken (o200k_base, 500/100),
embeds with a local Hugging Face SentenceTransformer (default
``BAAI/bge-small-en-v1.5``, 384-dim), and writes
``data/{TICKER}/knowledge_base.json`` and upserts the same vectors into **Chroma**
(embedded DB under ``chroma_db/`` or ``CHROMA_HOST`` server).

Sources indexed depend on asset class:
  - equity   -> SEC filings, news.txt, fundamentals.info.longBusinessSummary
  - crypto   -> profile.json description, news.txt, overview.summary

The embedding model name is persisted into the knowledge base so the MCP
server can load the same model at query time.

Usage (from repository root):
    python scripts/build_index.py AAPL
    python scripts/build_index.py AAPL BTC MSFT ETH
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone

import tiktoken
from dotenv import load_dotenv
from sentence_transformers import SentenceTransformer

from paths import DATA_DIR, REPO_ROOT

load_dotenv(REPO_ROOT / ".env")

try:
    from chroma_kb import upsert_ticker_vectors
except ImportError:
    upsert_ticker_vectors = None  # type: ignore[misc, assignment]

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
CHUNK_SIZE = 500       # tokens
OVERLAP = 100
MIN_CHUNK_CHARS = 50   # skip near-empty fragments

_model: SentenceTransformer | None = None


def get_model() -> SentenceTransformer:
    """Lazily load the embedding model (first call downloads to HF cache)."""
    global _model
    if _model is None:
        print(f"  loading embedding model {EMBEDDING_MODEL} ...")
        _model = SentenceTransformer(EMBEDDING_MODEL)
    return _model


def chunk_text(
    text: str,
    source_id: str,
    source_type: str,
    source_meta: dict,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = OVERLAP,
) -> list[dict]:
    enc = tiktoken.get_encoding("o200k_base")
    tokens = enc.encode(text)
    step = chunk_size - overlap

    out: list[dict] = []
    for i in range(0, len(tokens), step):
        slice_ = tokens[i : i + chunk_size]
        body = enc.decode(slice_).strip()
        if len(body) < MIN_CHUNK_CHARS:
            continue
        out.append({
            "text": body,
            "source_id": source_id,
            "source_type": source_type,
            "source_meta": source_meta,
            "start_token": i,
            "end_token": min(i + chunk_size, len(tokens)),
        })
    return out


def embed_batch(texts: list[str]) -> list[list[float]]:
    model = get_model()
    embeddings: list[list[float]] = []
    batch_size = 32
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        # normalize_embeddings=True so cosine sim = dot product.
        vecs = model.encode(
            batch,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        embeddings.extend(v.tolist() for v in vecs)
        print(f"  embedded {min(i + batch_size, len(texts))}/{len(texts)}")
    return embeddings


def _read_text(path) -> str:
    """Read a text file as UTF-8, replacing un-decodable bytes (handles legacy
    files written before we standardized encodings)."""
    return path.read_text(encoding="utf-8", errors="replace")


def _load_json(path) -> dict | list | None:
    if not path.exists():
        return None
    try:
        return json.loads(_read_text(path))
    except Exception:
        return None


def build_for_ticker(ticker: str) -> None:
    ticker = ticker.upper()
    tdir = DATA_DIR / ticker
    if not tdir.exists():
        print(f"[{ticker}] no data directory; run ingest.py first.")
        return

    overview = _load_json(tdir / "overview.json") or {}
    asset_class = overview.get("asset_class", "equity")
    print(f"[{ticker}] asset_class={asset_class}")

    all_chunks: list[dict] = []

    # ----- equity: SEC filings -----
    if asset_class == "equity":
        idx = _load_json(tdir / "filings_index.json") or []
        idx_by_path = {f["local_path"]: f for f in idx}
        filings_dir = tdir / "filings"
        if filings_dir.exists():
            for fpath in sorted(filings_dir.glob("*.txt")):
                rel = f"filings/{fpath.name}"
                meta = idx_by_path.get(rel, {"local_path": rel})
                text = _read_text(fpath)
                chunks = chunk_text(
                    text,
                    source_id=fpath.name,
                    source_type="filing",
                    source_meta={
                        "form": meta.get("form"),
                        "filed": meta.get("filed"),
                        "report_date": meta.get("report_date"),
                        "url": meta.get("url"),
                    },
                )
                all_chunks.extend(chunks)
                print(f"  filing {fpath.name}: {len(chunks)} chunks")

    # ----- crypto: project profile description -----
    if asset_class == "crypto":
        prof = _load_json(tdir / "profile.json") or {}
        desc = ((prof.get("profile") or {}).get("description_en") or "").strip()
        if desc:
            chunks = chunk_text(
                desc, source_id="coin_profile", source_type="coin_profile",
                source_meta={"ticker": ticker, "source": "coingecko"},
            )
            all_chunks.extend(chunks)
            print(f"  coin profile: {len(chunks)} chunks")

    # ----- shared: news -----
    news_path = tdir / "news.txt"
    if news_path.exists() and news_path.stat().st_size > 0:
        text = _read_text(news_path)
        chunks = chunk_text(
            text, source_id="news", source_type="news",
            source_meta={"file": "news.txt"},
        )
        all_chunks.extend(chunks)
        print(f"  news: {len(chunks)} chunks")

    # ----- shared: overview summary (longBusinessSummary or coin description) -----
    summary = overview.get("summary") or ""
    if summary:
        chunks = chunk_text(
            summary, source_id="overview_summary",
            source_type=("company_description" if asset_class == "equity" else "asset_description"),
            source_meta={"ticker": ticker},
        )
        all_chunks.extend(chunks)
        print(f"  overview summary: {len(chunks)} chunks")

    if not all_chunks:
        print(f"[{ticker}] no content to index.")
        return

    print(f"\n[{ticker}] embedding {len(all_chunks)} chunks...")
    texts = [c["text"] for c in all_chunks]
    embeddings = embed_batch(texts)

    store = {
        "metadata": {
            "ticker": ticker,
            "asset_class": asset_class,
            "built_at": datetime.now(timezone.utc).isoformat(),
            "chunk_size": CHUNK_SIZE,
            "overlap": OVERLAP,
            "embedding_model": EMBEDDING_MODEL,
            "embedding_dim": len(embeddings[0]) if embeddings else 0,
            "normalized": True,
            "total_chunks": len(all_chunks),
        },
        "chunks": [
            {**all_chunks[i], "id": i, "embedding": embeddings[i]}
            for i in range(len(all_chunks))
        ],
    }

    out_path = tdir / "knowledge_base.json"
    out_path.write_text(json.dumps(store))
    print(f"[{ticker}] saved {out_path} ({len(all_chunks)} chunks)")

    if upsert_ticker_vectors is not None:
        try:
            upsert_ticker_vectors(ticker, store["chunks"], embeddings, EMBEDDING_MODEL)
            print(f"[{ticker}] Chroma upsert OK ({len(all_chunks)} vectors)")
        except Exception as e:
            print(f"[{ticker}] Chroma upsert skipped: {e}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="+")
    args = ap.parse_args()
    for t in args.tickers:
        build_for_ticker(t)


if __name__ == "__main__":
    main()
