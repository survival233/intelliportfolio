"""
HTTP API in front of the analyst agent (powers the dashboard chat).

A free-form user message ("tell me about Apple stocks") is mapped to a single
ticker via OpenAI (or a fast bare-symbol path), the ticker is auto-ingested and
indexed if missing, then a structured brief is produced. The HTTP layer reuses
``briefs/{TICKER}_{UTC_DATE}.json`` when present (same calendar day) and uses
fewer MCP tool rounds than the CLI agent so dashboard responses return faster.

Run (from repository root, after starting the MCP server in another terminal):
    python scripts/api_server.py
    # → http://127.0.0.1:8001/api/chat

Default port 8001. CORS is open for http://localhost:5173 (the Vite dev
server). The MCP server URL is read from MCP_URL (default localhost:8000).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import traceback
from datetime import datetime, timezone
from typing import Any, Optional

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from openai import OpenAI
from pydantic import BaseModel, Field

# Same module imports the CLI scripts already use; running from repo root is
# expected so ``paths.py`` resolves DATA_DIR/BRIEFS_DIR to the repo root.
from analyst_agent import MCPClient, generate_brief
from build_index import build_for_ticker
from crypto_data_client import CryptoDataClient
from ingest import ingest_crypto, ingest_equity
from market_data_client import MarketDataClient
from paths import BRIEFS_DIR, DATA_DIR, REPO_ROOT

load_dotenv(REPO_ROOT / ".env")

API_PORT = int(os.getenv("API_PORT", "8001"))
API_HOST = os.getenv("API_HOST", "127.0.0.1")
MCP_URL = os.getenv("MCP_URL", "http://127.0.0.1:8000/mcp/")
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
# Dashboard chat: fewer MCP rounds than CLI (default 12 in analyst_agent).
CHAT_MAX_TURNS = max(2, min(int(os.getenv("CHAT_MAX_TURNS", "3")), 12))
# Smaller tool payloads = less context for the model on each step (faster).
CHAT_MAX_TOOL_RESULT_CHARS = max(
    2000,
    min(int(os.getenv("CHAT_MAX_TOOL_RESULT_CHARS", "4000")), 8000),
)
# Reuse briefs/{TICKER}_{UTC_DATE}.json from earlier runs today (skips agent).
CHAT_REUSE_BRIEF = os.getenv("CHAT_REUSE_BRIEF", "1").strip().lower() not in (
    "0", "false", "no", "off",
)
# Skip the second LLM call; answer is stitched from the structured brief (faster).
# Default on for dashboard responsiveness; set CHAT_SKIP_COMPOSE=0 for richer prose.
CHAT_SKIP_COMPOSE = os.getenv("CHAT_SKIP_COMPOSE", "1").strip().lower() not in (
    "0", "false", "no", "off",
)
ALLOWED_ORIGINS = [
    o.strip() for o in os.getenv(
        "API_ALLOWED_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",") if o.strip()
]

oai = OpenAI()
equity_client = MarketDataClient()
crypto_client = CryptoDataClient()

# One in-process lock per ticker so concurrent requests for the same symbol
# don't race on writes inside data/{TICKER}/.
_ingest_locks: dict[str, threading.Lock] = {}
_ingest_locks_guard = threading.Lock()


def _ticker_lock(ticker: str) -> threading.Lock:
    with _ingest_locks_guard:
        lk = _ingest_locks.get(ticker)
        if lk is None:
            lk = threading.Lock()
            _ingest_locks[ticker] = lk
        return lk


# ---------------------------------------------------------------------------
# Ticker extraction (OpenAI structured output)
# ---------------------------------------------------------------------------
_TICKER_EXTRACTION_SYSTEM = """You map a user message to a single tradable
ticker symbol the analyst pipeline can research. Output JSON only.

Rules:
- If the user names a US-listed company, output its NYSE/Nasdaq ticker
  (Apple -> AAPL, Microsoft -> MSFT, Nvidia -> NVDA, Tesla -> TSLA, etc.).
- If the user names a major cryptocurrency, output the short ticker
  (Bitcoin -> BTC, Ethereum -> ETH, Solana -> SOL, etc.).
- If the user types a bare symbol (AAPL, BTC), echo it uppercased.
- If the message references multiple assets, pick the FIRST primary subject.
- If you cannot identify any single asset confidently, set ticker to null
  and explain in `reason`.

Set asset_class to 'equity', 'crypto', or 'unknown'."""

_TICKER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "ticker": {"type": ["string", "null"]},
        "asset_class": {"type": "string", "enum": ["equity", "crypto", "unknown"]},
        "reason": {"type": "string"},
    },
    "required": ["ticker", "asset_class", "reason"],
    "additionalProperties": False,
}


def try_extract_ticker_fast(message: str) -> Optional[dict[str, Any]]:
    """Skip an LLM round for obvious bare symbols (e.g. ``AAPL``, ``NVDA``)."""
    s = message.strip()
    if re.fullmatch(r"[A-Za-z]{1,5}", s):
        return {"ticker": s.upper(), "asset_class": "unknown", "reason": "bare symbol"}
    return None


def extract_ticker(message: str) -> dict[str, Any]:
    resp = oai.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": _TICKER_EXTRACTION_SYSTEM},
            {"role": "user", "content": message},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "ticker_extraction",
                "strict": True,
                "schema": _TICKER_SCHEMA,
            },
        },
    )
    return json.loads(resp.choices[0].message.content)


# ---------------------------------------------------------------------------
# Pipeline orchestration: ingest (if needed) -> build_index -> agent
# ---------------------------------------------------------------------------
def _has_knowledge_base(ticker: str) -> bool:
    return (DATA_DIR / ticker / "knowledge_base.json").exists()


def _ensure_data(ticker: str, asset_class_hint: Optional[str]) -> str:
    """Ingest + index ``ticker`` if its knowledge base is missing. Returns the
    asset class that was actually used."""
    ticker = ticker.upper()
    if _has_knowledge_base(ticker):
        ov_path = DATA_DIR / ticker / "overview.json"
        if ov_path.exists():
            try:
                return json.loads(ov_path.read_text(encoding="utf-8")).get(
                    "asset_class", "equity"
                )
            except Exception:
                pass
        return asset_class_hint or "equity"

    if asset_class_hint == "crypto":
        is_crypto = True
    elif asset_class_hint == "equity":
        is_crypto = False
    else:
        is_crypto = crypto_client.is_crypto_symbol(ticker)

    if is_crypto:
        ingest_crypto(crypto_client, ticker)
    else:
        ingest_equity(equity_client, ticker)

    build_for_ticker(ticker)
    return "crypto" if is_crypto else "equity"


# ---------------------------------------------------------------------------
# Natural-language answer over the structured brief
# ---------------------------------------------------------------------------
_ANSWER_SYSTEM = """You are an analyst replying to a portfolio manager's question
about a single asset. You receive the user's original question and a structured
research brief that has already been produced from primary sources.

Write a focused 4-8 sentence reply in plain language. Always:
  - Lead with the asset name and ticker.
  - Cover the one or two most material drivers from the brief.
  - Surface one explicit risk or uncertainty.
  - Mention 1-2 specific figures from quantitative_summary or performance.
  - Close with the brief's qualitative_outlook stance (balanced; no price target).

Do NOT invent facts. If the brief flags 'insufficient data', say so plainly.
Do NOT include disclaimers, markdown headers, or bullet lists. Plain prose only."""


def compose_answer(message: str, brief: dict[str, Any]) -> str:
    # Trimmed context + output cap keeps this call fast vs dumping the full brief.
    slim = {
        "ticker": brief.get("ticker"),
        "company_profile": brief.get("company_profile"),
        "quantitative_summary": brief.get("quantitative_summary"),
        "bull_case": (brief.get("bull_case") or [])[:3],
        "bear_case": (brief.get("bear_case") or [])[:3],
        "key_uncertainties": (brief.get("key_uncertainties") or [])[:5],
        "macro_context_note": brief.get("macro_context_note"),
        "qualitative_outlook": brief.get("qualitative_outlook"),
        "recent_developments": (brief.get("recent_developments") or [])[:4],
    }
    resp = oai.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": _ANSWER_SYSTEM},
            {
                "role": "user",
                "content": (
                    f"User question: {message}\n\n"
                    f"Structured brief (trimmed):\n{json.dumps(slim, indent=2)}"
                ),
            },
        ],
        max_tokens=280,
        temperature=0.35,
    )
    return (resp.choices[0].message.content or "").strip()


def answer_from_brief_fallback(_message: str, brief: dict[str, Any]) -> str:
    """No extra LLM call — used when ``CHAT_SKIP_COMPOSE`` is on (default for chat)."""
    name = (brief.get("company_profile") or {}).get("name") or brief.get("ticker", "")
    tk = brief.get("ticker", "")
    outlook = (brief.get("qualitative_outlook") or "").strip()
    qs = brief.get("quantitative_summary") or {}
    perf = (qs.get("performance_1y") or "").strip() if isinstance(qs, dict) else ""
    val = (qs.get("valuation") or "").strip() if isinstance(qs, dict) else ""
    macro = (brief.get("macro_context_note") or "").strip()
    hook = perf[:400] if perf else (val[:400] if val else "")
    parts = [f"{name} ({tk})."]
    if hook:
        parts.append(hook)
    if outlook:
        parts.append(outlook)
    if macro and "insufficient" not in macro.lower():
        parts.append(macro)
    parts.append("See the structured brief below for full figures and citations.")
    return " ".join(p for p in parts if p).strip()


def load_same_day_brief(ticker: str) -> Optional[dict[str, Any]]:
    if not CHAT_REUSE_BRIEF:
        return None
    date_str = datetime.now(timezone.utc).date().isoformat()
    path = BRIEFS_DIR / f"{ticker.upper()}_{date_str}.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------
app = FastAPI(title="IntelliPortfolio analyst API", version="0.1")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=False,
)


class ChatRequest(BaseModel):
    """Optional ``ticker`` / ``asset_class`` skip server extraction (e.g. after ``/api/extract-ticker``)."""

    message: str = Field(..., min_length=1, max_length=2000)
    ticker: Optional[str] = Field(None, max_length=24)
    asset_class: Optional[str] = Field(None, max_length=16)


class ExtractTickerRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)


class ExtractTickerResponse(BaseModel):
    ticker: Optional[str] = None
    asset_class: str
    reason: str
    extract_ms: int = 0


class ChatResponse(BaseModel):
    ticker: str
    asset_class: str
    answer: str
    brief: dict[str, Any]
    timings_ms: dict[str, int]
    cache_hit: bool = False


@app.get("/api/health")
def health() -> dict[str, Any]:
    chroma: dict[str, Any] = {"enabled": False}
    try:
        import chroma_kb

        chroma = {
            "enabled": chroma_kb.chroma_enabled(),
            "host": os.getenv("CHROMA_HOST", ""),
            "collection": os.getenv("CHROMA_COLLECTION", "intelliportfolio_kb"),
        }
    except Exception:
        pass
    lc = os.getenv("USE_LANGCHAIN_AGENT", "1").strip().lower() not in (
        "0", "false", "no", "off",
    )
    return {
        "ok": True,
        "mcp_url": MCP_URL,
        "model": MODEL,
        "openai_key_present": bool(os.getenv("OPENAI_API_KEY")),
        "chat_max_turns": CHAT_MAX_TURNS,
        "chat_max_tool_result_chars": CHAT_MAX_TOOL_RESULT_CHARS,
        "chat_reuse_brief": CHAT_REUSE_BRIEF,
        "chat_skip_compose": CHAT_SKIP_COMPOSE,
        "langchain_agent": lc,
        "chroma": chroma,
    }


@app.post("/api/extract-ticker", response_model=ExtractTickerResponse)
def api_extract_ticker(req: ExtractTickerRequest) -> ExtractTickerResponse:
    """Same-origin BFF: map natural language to a ticker using the server OpenAI key.

    Use this from static production builds instead of calling OpenAI from the browser.
    """
    if not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(status_code=500, detail="OPENAI_API_KEY not set")

    t0 = time.time()
    extraction = try_extract_ticker_fast(req.message)
    if extraction is None:
        try:
            extraction = extract_ticker(req.message)
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"ticker extraction failed: {e}")

    extract_ms = int((time.time() - t0) * 1000)
    raw_t = (extraction.get("ticker") or "").strip().upper()
    ticker: Optional[str] = raw_t if raw_t else None
    ac_raw = (extraction.get("asset_class") or "unknown").strip().lower()
    asset_class = ac_raw if ac_raw in {"equity", "crypto", "unknown"} else "unknown"
    reason = str(extraction.get("reason", ""))
    return ExtractTickerResponse(
        ticker=ticker,
        asset_class=asset_class,
        reason=reason,
        extract_ms=extract_ms,
    )


@app.post("/api/chat", response_model=ChatResponse)
def chat(req: ChatRequest) -> ChatResponse:
    if not os.getenv("OPENAI_API_KEY"):
        raise HTTPException(status_code=500, detail="OPENAI_API_KEY not set")

    timings: dict[str, int] = {}

    # 1. ticker extraction (optional client hints from /api/extract-ticker or bare-symbol path)
    t0 = time.time()
    client_ticker = (req.ticker or "").strip().upper() if req.ticker else ""
    if client_ticker:
        ac_raw = (req.asset_class or "").strip().lower()
        if ac_raw in {"equity", "crypto"}:
            extraction = {
                "ticker": client_ticker,
                "asset_class": ac_raw,
                "reason": "client-provided",
            }
        else:
            extraction = {
                "ticker": client_ticker,
                "asset_class": "unknown",
                "reason": "client-provided",
            }
        timings["extract_ticker_ms"] = 0
    else:
        extraction = try_extract_ticker_fast(req.message)
        if extraction is None:
            try:
                extraction = extract_ticker(req.message)
            except Exception as e:
                raise HTTPException(status_code=502, detail=f"ticker extraction failed: {e}")
        timings["extract_ticker_ms"] = int((time.time() - t0) * 1000)

    ticker = (extraction.get("ticker") or "").strip().upper()
    if not ticker:
        raise HTTPException(
            status_code=422,
            detail=(
                "Could not identify a ticker in your message. "
                f"Reason: {extraction.get('reason', 'no asset named')}"
            ),
        )

    asset_class_hint = extraction.get("asset_class")
    if asset_class_hint not in {"equity", "crypto"}:
        asset_class_hint = None

    # 2. ensure data is ingested + indexed (per-ticker lock prevents races)
    t0 = time.time()
    lock = _ticker_lock(ticker)
    try:
        with lock:
            asset_class = _ensure_data(ticker, asset_class_hint)
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(
            status_code=500, detail=f"ingest/index failed for {ticker}: {e}"
        )
    timings["ensure_data_ms"] = int((time.time() - t0) * 1000)

    # 3. structured brief (reuse today's file if present — skips MCP + agent)
    t0 = time.time()
    cache_hit = False
    brief = load_same_day_brief(ticker)
    if brief is not None:
        cache_hit = True
        timings["generate_brief_ms"] = int((time.time() - t0) * 1000)
    else:
        mcp = MCPClient(MCP_URL)
        try:
            mcp.initialize()
        except Exception as e:
            raise HTTPException(
                status_code=503,
                detail=(
                    f"MCP server at {MCP_URL} is not reachable. Start it first: "
                    f"python scripts/mcp_server.py http  ({e})"
                ),
            )
        try:
            brief = generate_brief(
                ticker,
                max_turns=CHAT_MAX_TURNS,
                max_tool_chars=CHAT_MAX_TOOL_RESULT_CHARS,
            )
        except SystemExit as e:  # generate_brief calls sys.exit on MCP-unreachable
            raise HTTPException(status_code=503, detail=str(e))
        except Exception as e:
            traceback.print_exc()
            raise HTTPException(status_code=500, detail=f"agent run failed: {e}")
        timings["generate_brief_ms"] = int((time.time() - t0) * 1000)

    # 4. plain-language reply (optional second LLM)
    t0 = time.time()
    if CHAT_SKIP_COMPOSE:
        answer = answer_from_brief_fallback(req.message, brief)
    else:
        try:
            answer = compose_answer(req.message, brief)
        except Exception as e:
            answer = (
                "(Could not generate a natural-language summary; the structured "
                f"brief is still attached. Error: {e})"
            )
    timings["compose_answer_ms"] = int((time.time() - t0) * 1000)

    return ChatResponse(
        ticker=ticker,
        asset_class=asset_class,
        answer=answer,
        brief=brief,
        timings_ms=timings,
        cache_hit=cache_hit,
    )


# ---------------------------------------------------------------------------
# entrypoint
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print(
        f"[api_server] starting on http://{API_HOST}:{API_PORT} "
        f"(MCP at {MCP_URL}, model={MODEL}, "
        f"allow_origins={ALLOWED_ORIGINS}, started={datetime.now(timezone.utc).isoformat()})",
        flush=True,
    )
    uvicorn.run(app, host=API_HOST, port=API_PORT, log_level="info")
