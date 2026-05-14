"""
IntelliPortfolio MCP server (hybrid: equities + crypto).

Exposes the analyst toolkit as MCP tools. Tools are asset-class aware: each
reads ``data/{TICKER}/overview.json`` to dispatch to the right backing files
(``fundamentals.json`` for equities, ``profile.json`` for crypto).

Tools:
  - list_available_tickers       which tickers have been ingested
  - get_asset_overview           unified name/class/summary/sector or category
  - get_key_metrics              valuation+perf (equity) OR price/mcap/returns (crypto)
  - get_financial_statements     equity-only; returns "n/a" note for crypto
  - search_filings               semantic RAG over the per-ticker knowledge base
  - get_recent_news              recent headlines (yfinance for both classes)
  - get_macro_context            FRED snapshot for equities (or "disabled" note)
  - get_crypto_market_snapshot   BTC/ETH dominance + total mcap from CoinGecko
  - get_kaiko_reference          canonical asset metadata from Kaiko (crypto)

Run (from repository root):
    python scripts/mcp_server.py http              # http://127.0.0.1:8000/mcp/  (default)
    python scripts/mcp_server.py http 0.0.0.0 8000
    python scripts/mcp_server.py stdio             # for stdio-transport agents
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Optional

import numpy as np
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

from crypto_data_client import CryptoDataClient
from market_data_client import MarketDataClient
from paths import DATA_DIR, REPO_ROOT

try:
    import chroma_kb
except ImportError:
    chroma_kb = None  # type: ignore[misc, assignment]

load_dotenv(REPO_ROOT / ".env")

mcp = FastMCP("intelliportfolio")
equity_client = MarketDataClient()
crypto_client = CryptoDataClient()

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-small-en-v1.5")
_kb_cache: dict[str, dict] = {}
_embed_model = None  # lazily-loaded SentenceTransformer


def _get_embed_model():
    """Lazily load the embedding model (only when search_filings is first hit)."""
    global _embed_model
    if _embed_model is None:
        from sentence_transformers import SentenceTransformer
        print(
            f"[mcp_server] loading embedding model {EMBEDDING_MODEL} ...",
            file=sys.stderr, flush=True,
        )
        _embed_model = SentenceTransformer(EMBEDDING_MODEL)
    return _embed_model


def _load_kb(ticker: str) -> Optional[dict]:
    ticker = ticker.upper()
    if ticker in _kb_cache:
        return _kb_cache[ticker]
    path = DATA_DIR / ticker / "knowledge_base.json"
    if not path.exists():
        return None
    _kb_cache[ticker] = json.loads(path.read_text(encoding="utf-8"))
    return _kb_cache[ticker]


def _read_json(path: Path) -> Optional[dict]:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def _asset_class(ticker: str) -> str:
    ov = _read_json(DATA_DIR / ticker.upper() / "overview.json") or {}
    return ov.get("asset_class", "equity")


# ----------------------------------------------------------------------
# tools
# ----------------------------------------------------------------------
@mcp.tool()
def list_available_tickers() -> list[dict[str, str]]:
    """List all tickers that have been ingested locally, with their asset class.

    Use this first when the user asks about tickers without specifying which
    are available, or to confirm a ticker has data before deeper queries.
    Returned items look like ``{"ticker": "AAPL", "asset_class": "equity"}``.
    """
    if not DATA_DIR.exists():
        return []
    out: list[dict[str, str]] = []
    for d in sorted(DATA_DIR.iterdir(), key=lambda p: p.name):
        if not d.is_dir():
            continue
        ov = _read_json(d / "overview.json") or {}
        out.append({
            "ticker": d.name,
            "asset_class": ov.get("asset_class", "unknown"),
        })
    return out


@mcp.tool()
def get_asset_overview(ticker: str) -> dict[str, Any]:
    """Asset profile (works for equities AND crypto).

    Equity: name, sector, industry, market cap, beta, business summary.
    Crypto: name, categories, blockchain platform, market cap, project summary,
            genesis date, homepage.

    This is the right first call when starting analysis on any ticker - it
    grounds you in what the asset actually is before pulling numbers.
    """
    ticker = ticker.upper()
    ov = _read_json(DATA_DIR / ticker / "overview.json")
    if not ov:
        return {"error": f"No data for {ticker}. Run ingest.py {ticker} first."}
    return ov


@mcp.tool()
def get_key_metrics(ticker: str) -> dict[str, Any]:
    """Quantitative metrics. Shape depends on asset class.

    Equity (asset_class='equity'):
      - valuation: trailing/forward P/E, P/B, market cap
      - profitability: profit margin, operating margin, ROE
      - growth: revenue growth, earnings growth
      - balance_sheet: debt/equity, current ratio
      - performance_1y: total return, ann. vol, max drawdown, beta vs SPY

    Crypto (asset_class='crypto'):
      - price: latest price + 24h/7d/30d/1y % change
      - market_cap: USD market cap + rank
      - supply: circulating / total / max supply
      - performance_1y: total return, ann. vol, max drawdown, beta vs BTC

    Always check asset_class in the response so the brief structures the
    quant section appropriately.
    """
    ticker = ticker.upper()
    cls = _asset_class(ticker)
    metrics = _read_json(DATA_DIR / ticker / "metrics.json") or {}

    if cls == "crypto":
        prof = _read_json(DATA_DIR / ticker / "profile.json") or {}
        snap = prof.get("snapshot") or {}
        out: dict[str, Any] = {"ticker": ticker, "asset_class": "crypto"}
        out["price"] = {
            "price_usd": snap.get("price_usd"),
            "change_24h_pct": snap.get("price_change_pct_24h"),
            "change_7d_pct": snap.get("price_change_pct_7d"),
            "change_30d_pct": snap.get("price_change_pct_30d"),
            "change_1y_pct": snap.get("price_change_pct_1y"),
            "ath_usd": snap.get("ath_usd"),
            "ath_change_pct": snap.get("ath_change_pct"),
            "ath_date": snap.get("ath_date"),
        }
        out["market_cap"] = {
            "market_cap_usd": snap.get("market_cap_usd"),
            "rank": snap.get("market_cap_rank"),
            "volume_24h_usd": snap.get("volume_24h_usd"),
        }
        out["supply"] = {
            "circulating_supply": snap.get("circulating_supply"),
            "total_supply": snap.get("total_supply"),
            "max_supply": snap.get("max_supply"),
        }
        if metrics:
            out["performance_1y"] = {
                "total_return": metrics.get("total_return"),
                "annualized_volatility": metrics.get("annualized_volatility"),
                "max_drawdown": metrics.get("max_drawdown"),
                "beta_vs_btc": metrics.get("beta_vs_btc"),
                "latest_close": metrics.get("latest_close"),
                "latest_date": metrics.get("latest_date"),
            }
        return out

    # equity
    fund = _read_json(DATA_DIR / ticker / "fundamentals.json") or {}
    if not fund and not metrics:
        return {"error": f"No data for {ticker}"}
    info = fund.get("info", {}) if fund else {}
    out = {"ticker": ticker, "asset_class": "equity"}
    if info:
        out["valuation"] = {
            "trailing_pe": info.get("trailingPE"),
            "forward_pe": info.get("forwardPE"),
            "price_to_book": info.get("priceToBook"),
            "market_cap": info.get("marketCap"),
        }
        out["profitability"] = {
            "profit_margin": info.get("profitMargins"),
            "operating_margin": info.get("operatingMargins"),
            "return_on_equity": info.get("returnOnEquity"),
        }
        out["growth"] = {
            "revenue_growth": info.get("revenueGrowth"),
            "earnings_growth": info.get("earningsGrowth"),
        }
        out["balance_sheet"] = {
            "debt_to_equity": info.get("debtToEquity"),
            "current_ratio": info.get("currentRatio"),
        }
    if metrics:
        out["performance_1y"] = {
            "total_return": metrics.get("total_return"),
            "annualized_volatility": metrics.get("annualized_volatility"),
            "max_drawdown": metrics.get("max_drawdown"),
            "beta_vs_spy": metrics.get("beta_vs_spy"),
            "latest_close": metrics.get("latest_close"),
            "latest_date": metrics.get("latest_date"),
        }
    return out


@mcp.tool()
def get_financial_statements(ticker: str, statement: str = "income") -> dict[str, Any]:
    """Raw financial statement line items by reporting period (equities only).

    Args:
        ticker: e.g. 'AAPL'
        statement: one of 'income' | 'balance' | 'cashflow'

    For crypto assets this returns a polite 'not applicable' note. Do NOT call
    this for tickers where get_asset_overview reports asset_class='crypto'.
    """
    ticker = ticker.upper()
    if _asset_class(ticker) == "crypto":
        return {
            "ticker": ticker,
            "note": "Financial statements are not applicable to crypto assets.",
        }
    fund = _read_json(DATA_DIR / ticker / "fundamentals.json")
    if not fund:
        return {"error": f"No data for {ticker}"}
    key_map = {"income": "income_stmt", "balance": "balance_sheet", "cashflow": "cashflow"}
    key = key_map.get(statement.lower())
    if not key:
        return {"error": f"Unknown statement '{statement}'. Use income | balance | cashflow."}
    return {"ticker": ticker, "statement": statement, "data": fund.get(key, {})}


@mcp.tool()
def search_filings(ticker: str, query: str, top_k: int = 5) -> dict[str, Any]:
    """Semantic search (RAG) over a ticker's knowledge base.

    For equities the index covers SEC filings + news + business summary.
    For crypto the index covers project description + news + overview summary.

    Returns the top-k most relevant chunks with citation metadata
    (source_type, source_id, chunk_id, and source-specific fields).
    Cite returned chunks by chunk_id when writing the brief.
    """
    ticker = ticker.upper()
    kb = _load_kb(ticker)
    if not kb:
        return {"error": f"No vector index for {ticker}. Run build_index.py {ticker} first."}

    model = _get_embed_model()
    q_vec = model.encode(
        [query], convert_to_numpy=True, normalize_embeddings=True,
        show_progress_bar=False,
    )[0]

    results: list[dict[str, Any]] = []
    chroma_rows: Optional[list[dict[str, Any]]] = None
    if chroma_kb is not None and chroma_kb.chroma_enabled():
        try:
            chroma_rows = chroma_kb.query_ticker(ticker, q_vec.tolist(), top_k)
        except Exception:
            chroma_rows = None

    if chroma_rows:
        for row in chroma_rows:
            if not (row.get("text") or "").strip():
                continue
            results.append({
                "chunk_id": row["chunk_id"],
                "similarity": float(row.get("similarity", 0.0)),
                "source_type": row.get("source_type", ""),
                "source_id": row.get("source_id", ""),
                "source_meta": row.get("source_meta") or {},
                "text": row["text"],
            })
        return {"ticker": ticker, "query": query, "count": len(results), "results": results}

    sims: list[float] = []
    for c in kb["chunks"]:
        emb = c.get("embedding")
        sims.append(float(np.dot(q_vec, np.array(emb))) if emb else -1.0)
    sims_arr = np.array(sims)
    top_idx = np.argsort(sims_arr)[-top_k:][::-1]

    for i in top_idx:
        if sims_arr[int(i)] < 0:
            continue
        c = kb["chunks"][int(i)]
        results.append({
            "chunk_id": c["id"],
            "similarity": round(float(sims_arr[int(i)]), 4),
            "source_type": c["source_type"],
            "source_id": c["source_id"],
            "source_meta": c["source_meta"],
            "text": c["text"],
        })

    return {"ticker": ticker, "query": query, "count": len(results), "results": results}


@mcp.tool()
def get_recent_news(ticker: str, top_k: int = 10) -> dict[str, Any]:
    """Recent news headlines for a ticker, with publisher and timestamp.

    Works for both equities (Yahoo Finance) and crypto (Yahoo Finance
    ``{SYMBOL}-USD`` feed). Use to surface what's actually happening in the
    last few days/weeks. For deeper context on a story, follow up with
    search_filings to see if the topic is discussed in the knowledge base.
    """
    ticker = ticker.upper()
    news = _read_json(DATA_DIR / ticker / "news.json")
    if news is None:
        return {"error": f"No news for {ticker}"}
    return {"ticker": ticker, "count": len(news[:top_k]), "items": news[:top_k]}


@mcp.tool()
def get_macro_context() -> dict[str, Any]:
    """US macro snapshot: fed funds, 10y treasury, CPI level, unemployment, real GDP.

    Sourced from FRED. Returns a 'disabled' note if FRED_API_KEY is not set.
    Most useful for framing an equity outlook against the rate/inflation/
    growth regime. For crypto, prefer get_crypto_market_snapshot.
    """
    if DATA_DIR.exists():
        for td in DATA_DIR.iterdir():
            macro = _read_json(td / "macro.json")
            if macro:
                return macro
    return equity_client.get_macro_snapshot()


@mcp.tool()
def get_crypto_market_snapshot() -> dict[str, Any]:
    """Aggregate crypto market context: BTC + ETH dominance, total mcap, 24h vol.

    Sourced live from CoinGecko's /global endpoint (no key required). Useful
    for framing an individual crypto's positioning relative to the broader
    digital-asset market.
    """
    return crypto_client.get_global_snapshot()


@mcp.tool()
def get_kaiko_reference(ticker: str) -> dict[str, Any]:
    """Canonical crypto asset metadata from Kaiko (asset class, blockchain, ISIN, FIGI).

    Returns a 'note' when KAIKO_API_KEY is not set or the symbol is not in
    Kaiko's reference data. Read-only metadata - no market data.
    """
    return crypto_client.get_kaiko_reference(ticker)


# ----------------------------------------------------------------------
# entry point
# ----------------------------------------------------------------------
def _parse_args(argv: list[str]) -> tuple[str, Optional[str], Optional[int]]:
    transport = (argv[1] if len(argv) > 1 else "http").lower()
    if transport in ("http", "streamable-http"):
        transport = "streamable-http"
    host = argv[2] if len(argv) > 2 else None
    port = int(argv[3]) if len(argv) > 3 else None
    return transport, host, port


if __name__ == "__main__":
    transport, host, port = _parse_args(sys.argv)
    if host:
        mcp.settings.host = host
    if port:
        mcp.settings.port = port
    if transport == "streamable-http":
        print(
            f"MCP server listening on "
            f"http://{mcp.settings.host}:{mcp.settings.port}"
            f"{mcp.settings.streamable_http_path}",
            file=sys.stderr, flush=True,
        )
    mcp.run(transport=transport)
