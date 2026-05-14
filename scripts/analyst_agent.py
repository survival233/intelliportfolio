"""
Analyst agent.

Workflow:
  Phase 1+2  Agent loop that gathers research via MCP tool calls
  Phase 3    Structured-output synthesis into a JSON brief
  Output     briefs/{TICKER}_{DATE}.json (+ raw notes alongside)

Reframing vs the original proposal: the output is a *research brief*, not a
price prediction. The `qualitative_outlook` field gives a balanced view with
explicit uncertainty; there is no confidence-scored directional forecast.

Usage (from repository root):
    python scripts/analyst_agent.py AAPL
    python scripts/analyst_agent.py AAPL MSFT GOOGL --model gpt-4o-mini
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from openai import OpenAI

from paths import BRIEFS_DIR, REPO_ROOT

load_dotenv(REPO_ROOT / ".env")
oai = OpenAI()

MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
MCP_URL = os.getenv("MCP_URL", "http://127.0.0.1:8000/mcp/")
MAX_TURNS = 12
MAX_TOOL_RESULT_CHARS = 8000  # truncate large tool outputs to protect context
USE_LANGCHAIN_AGENT = os.getenv("USE_LANGCHAIN_AGENT", "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "off",
)

BRIEFS_DIR.mkdir(exist_ok=True)


RESEARCH_INSTRUCTIONS = """You are a research analyst gathering material for a structured asset brief.

Tickers can be either equities (e.g. AAPL, MSFT) or crypto assets (e.g. BTC,
ETH). Start by calling list_available_tickers OR get_asset_overview - the
overview tells you the asset_class so you can pick the right path.

If asset_class == 'equity':
  1. get_asset_overview       - sector, industry, what they do
  2. get_key_metrics          - valuation, profitability, growth, perf vs SPY
  3. get_financial_statements - income at minimum; balance/cashflow if relevant
  4. get_macro_context        - US rate / inflation / growth regime
  5. get_recent_news          - last 10-20 items
  6. search_filings           - targeted queries for:
       * "risk factors"
       * "revenue guidance and outlook"
       * "segment performance and growth drivers"
       * any topic raised by recent news

If asset_class == 'crypto':
  1. get_asset_overview            - name, category, blockchain, summary
  2. get_key_metrics               - price, market cap, returns, perf vs BTC
  3. get_kaiko_reference           - canonical asset metadata when available
  4. get_crypto_market_snapshot    - BTC/ETH dominance, total mcap
  5. get_recent_news               - last 10-20 items
  6. search_filings                - targeted queries for:
       * "tokenomics supply emission unlocks"
       * "protocol risks security exploits"
       * "competition and ecosystem positioning"
       * any topic raised by recent news
  Do NOT call get_financial_statements for crypto (it's a no-op).

When you call search_filings, note the chunk_id of relevant results - the
synthesis step will cite them by id.

After you have enough, stop calling tools and write a plain-text summary of
your findings. Be specific: numbers, dates, chunk_ids, source types. If
something is missing or stale, say so.

Do NOT produce a final investment view here. Just the facts.
"""

SYNTHESIS_SYSTEM = """You are a research analyst writing a structured asset brief.

Inputs are research notes assembled from primary sources, which differ by
asset class:
  - equity: SEC filings, financial statements, Yahoo news, FRED macro
  - crypto: CoinGecko price/market data, Kaiko reference data, news, project
            description, global crypto market context

Synthesize the notes into a JSON brief matching the schema you are
constrained to.

Hard rules:
  - Every claim with a specific number, quote, or attributable fact MUST cite
    its source inline. Citation format: [tool_name] or [search_filings:chunk_N].
  - If data is missing for a section, write "insufficient data" rather than
    inventing content. For crypto assets, sector/industry and most financial-
    statement fields will be unavailable - mark them "n/a (crypto asset)".
  - The qualitative_outlook field is balanced - present bull AND bear cases.
    Do NOT issue a price target. Do NOT predict direction. This is
    decision-support, not a recommendation.
  - key_uncertainties must list 3+ concrete risks/unknowns. Generic phrases
    like "market volatility" do NOT count.
  - data_gaps lists what would have improved the brief but wasn't available.
"""

BRIEF_SCHEMA = {
    "type": "object",
    "properties": {
        "ticker": {"type": "string"},
        "as_of": {"type": "string"},
        "company_profile": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "sector": {"type": "string"},
                "industry": {"type": "string"},
                "business_summary_1line": {"type": "string"},
            },
            "required": ["name", "sector", "industry", "business_summary_1line"],
            "additionalProperties": False,
        },
        "quantitative_summary": {
            "type": "object",
            "properties": {
                "valuation": {"type": "string"},
                "profitability": {"type": "string"},
                "growth": {"type": "string"},
                "balance_sheet": {"type": "string"},
                "performance_1y": {"type": "string"},
            },
            "required": [
                "valuation", "profitability", "growth",
                "balance_sheet", "performance_1y",
            ],
            "additionalProperties": False,
        },
        "recent_developments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "headline": {"type": "string"},
                    "impact": {"type": "string"},
                    "citation": {"type": "string"},
                },
                "required": ["headline", "impact", "citation"],
                "additionalProperties": False,
            },
        },
        "bull_case": {"type": "array", "items": {"type": "string"}},
        "bear_case": {"type": "array", "items": {"type": "string"}},
        "key_uncertainties": {"type": "array", "items": {"type": "string"}},
        "macro_context_note": {"type": "string"},
        "qualitative_outlook": {"type": "string"},
        "data_gaps": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "ticker", "as_of", "company_profile", "quantitative_summary",
        "recent_developments", "bull_case", "bear_case",
        "key_uncertainties", "macro_context_note",
        "qualitative_outlook", "data_gaps",
    ],
    "additionalProperties": False,
}


# ----------------------------------------------------------------------
# MCP client (lifted from local_agent-1.py)
# ----------------------------------------------------------------------
class MCPClient:
    """JSON-RPC over streamable HTTP."""

    def __init__(self, url: str):
        self.url = url
        self.session = requests.Session()
        self._sid: str | None = None
        self._headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }

    def _post(self, payload: dict) -> dict:
        headers = dict(self._headers)
        if self._sid:
            headers["Mcp-Session-Id"] = self._sid
        r = self.session.post(self.url, headers=headers, json=payload, timeout=60)
        r.raise_for_status()
        if "Mcp-Session-Id" in r.headers and self._sid is None:
            self._sid = r.headers["Mcp-Session-Id"]
        if "text/event-stream" in r.headers.get("Content-Type", ""):
            for line in r.text.splitlines():
                if line.startswith("data: "):
                    return json.loads(line[6:])
            raise RuntimeError(f"No SSE data: {r.text!r}")
        return r.json()

    def initialize(self) -> None:
        self._post({
            "jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "analyst_agent", "version": "0.1"},
            },
        })
        self.session.post(
            self.url,
            headers={
                **self._headers,
                **({"Mcp-Session-Id": self._sid} if self._sid else {}),
            },
            json={
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
                "params": {},
            },
            timeout=10,
        )

    def list_tools(self) -> list[dict]:
        return self._post({
            "jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tools/list"
        })["result"]["tools"]

    def call_tool(self, name: str, arguments: dict) -> str:
        resp = self._post({
            "jsonrpc": "2.0", "id": str(uuid.uuid4()), "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        })
        if "error" in resp:
            return json.dumps(resp["error"])
        blocks = resp["result"].get("content") or []
        return "\n".join(
            b.get("text", "") for b in blocks if b.get("type") == "text"
        ) or "(empty)"


def mcp_tool_to_openai(tool: dict) -> dict:
    schema = tool.get("inputSchema") or {"type": "object", "properties": {}}
    return {
        "type": "function",
        "function": {
            "name": tool["name"],
            "description": tool.get("description", ""),
            "parameters": schema,
        },
    }


# ----------------------------------------------------------------------
# phases
# ----------------------------------------------------------------------
def _gather_research_langchain(
    mcp: MCPClient,
    tool_specs: list[dict[str, Any]],
    turns: int,
    tool_limit: int,
    user_intro: str,
) -> str:
    """LangChain AgentExecutor + OpenAI tool-calling over MCP-backed tools."""
    from langchain.agents import AgentExecutor, create_tool_calling_agent
    from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
    from langchain_openai import ChatOpenAI

    from lc_mcp_tools import mcp_tools_to_langchain

    lc_tools = mcp_tools_to_langchain(mcp, tool_specs, tool_limit)
    llm = ChatOpenAI(model=MODEL, temperature=0)
    prompt = ChatPromptTemplate.from_messages(
        [
            ("system", RESEARCH_INSTRUCTIONS),
            ("human", "{input}"),
            MessagesPlaceholder("agent_scratchpad"),
        ]
    )
    agent = create_tool_calling_agent(llm, lc_tools, prompt)
    executor = AgentExecutor(
        agent=agent,
        tools=lc_tools,
        max_iterations=max(2, turns),
        return_intermediate_steps=False,
        handle_parsing_errors=True,
        verbose=False,
    )
    result = executor.invoke({"input": user_intro})
    text = str((result or {}).get("output") or "").strip()
    return text if text else "(no notes produced)"


def _gather_research_legacy_openai(
    mcp: MCPClient,
    tools: list[dict],
    turns: int,
    tool_limit: int,
    user_intro: str,
) -> str:
    """Hand-rolled OpenAI tool loop (fallback if LangChain path fails)."""
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": RESEARCH_INSTRUCTIONS},
        {"role": "user", "content": user_intro},
    ]

    for _ in range(turns):
        resp = oai.chat.completions.create(
            model=MODEL, messages=messages, tools=tools, tool_choice="auto",
        )
        msg = resp.choices[0].message

        if not msg.tool_calls:
            return msg.content or ""

        messages.append({
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id, "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in msg.tool_calls
            ],
        })

        for tc in msg.tool_calls:
            args = json.loads(tc.function.arguments or "{}")
            print(f"  -> {tc.function.name}({json.dumps(args)})")
            result = mcp.call_tool(tc.function.name, args)
            if len(result) > tool_limit:
                result = result[:tool_limit] + "\n[TRUNCATED]"
            messages.append({
                "role": "tool", "tool_call_id": tc.id, "content": result,
            })

    messages.append({
        "role": "user",
        "content": "Stop calling tools. Summarize your findings in plain text now.",
    })
    resp = oai.chat.completions.create(model=MODEL, messages=messages)
    return resp.choices[0].message.content or "(no notes produced)"


def gather_research(
    ticker: str,
    mcp: MCPClient,
    tool_specs: list[dict[str, Any]],
    max_turns: int | None = None,
    max_tool_chars: int | None = None,
) -> str:
    """Phase 1+2: agent loop that gathers facts via tool calls.

    Uses LangChain's tool-calling agent by default (``USE_LANGCHAIN_AGENT``).
    Falls back to the legacy OpenAI loop on failure.

    ``max_turns`` caps assistant steps that may invoke tools (default: global
    ``MAX_TURNS``, typically 12). The HTTP chat API passes a lower value so
    dashboard queries return in tens of seconds instead of a minute+.

    ``max_tool_chars`` truncates each tool result (default ``MAX_TOOL_RESULT_CHARS``).
    Smaller values speed up the model on chat-sized requests.
    """
    turns = MAX_TURNS if max_turns is None else max(1, min(max_turns, MAX_TURNS))
    tool_limit = (
        MAX_TOOL_RESULT_CHARS
        if max_tool_chars is None
        else max(2000, min(max_tool_chars, MAX_TOOL_RESULT_CHARS))
    )
    user_intro = f"Gather research material for ticker: {ticker}"
    if turns < MAX_TURNS:
        user_intro += (
            f"\n\nEfficiency: you have at most {turns} assistant steps that may call tools. "
            "Call each high-value tool at most once (overview, key metrics, one financial "
            "statement or macro snapshot as relevant, recent news, one or two "
            "search_filings queries). Then stop calling tools and write your plain-text "
            "summary—do not burn turns on redundant searches."
        )

    if USE_LANGCHAIN_AGENT:
        try:
            return _gather_research_langchain(
                mcp, tool_specs, turns, tool_limit, user_intro,
            )
        except Exception as e:
            print(
                f"[gather_research] LangChain agent failed ({e!r}); "
                "falling back to OpenAI loop.",
                file=sys.stderr,
                flush=True,
            )

    tools_oai = [mcp_tool_to_openai(t) for t in tool_specs]
    return _gather_research_legacy_openai(mcp, tools_oai, turns, tool_limit, user_intro)


def synthesize_brief(ticker: str, notes: str) -> dict:
    """Phase 3: structured-output synthesis."""
    resp = oai.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": SYNTHESIS_SYSTEM},
            {
                "role": "user",
                "content": (
                    f"Ticker: {ticker}\n"
                    f"As-of: {datetime.now(timezone.utc).date().isoformat()}\n\n"
                    f"Research notes:\n{notes}\n\n"
                    "Produce the JSON brief now."
                ),
            },
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {
                "name": "research_brief",
                "strict": True,
                "schema": BRIEF_SCHEMA,
            },
        },
    )
    return json.loads(resp.choices[0].message.content)


# ----------------------------------------------------------------------
# orchestration
# ----------------------------------------------------------------------
def generate_brief(
    ticker: str,
    *,
    max_turns: int | None = None,
    max_tool_chars: int | None = None,
) -> dict:
    ticker = ticker.upper()
    print(f"\n=== Generating brief for {ticker} ===")

    mcp = MCPClient(MCP_URL)
    try:
        mcp.initialize()
    except requests.exceptions.ConnectionError:
        sys.exit(
            f"\nCannot reach MCP server at {MCP_URL}. "
            f"Start it first:  python mcp_server.py http"
        )

    tool_specs = mcp.list_tools()
    tools_oai = [mcp_tool_to_openai(t) for t in tool_specs]
    print(f"  tools: {', '.join(t['function']['name'] for t in tools_oai)}")

    print("\n  Phase 1+2: gathering research")
    notes = gather_research(
        ticker, mcp, tool_specs, max_turns=max_turns, max_tool_chars=max_tool_chars,
    )
    print(f"\n  notes ({len(notes)} chars)")

    print("\n  Phase 3: structured synthesis")
    brief = synthesize_brief(ticker, notes)

    date_str = datetime.now(timezone.utc).date().isoformat()
    out_path = BRIEFS_DIR / f"{ticker}_{date_str}.json"
    out_path.write_text(json.dumps(brief, indent=2))
    (BRIEFS_DIR / f"{ticker}_{date_str}_notes.txt").write_text(notes)

    print(f"\n  saved {out_path}")
    return brief


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="+")
    ap.add_argument("--model", default=None, help="Override OPENAI_MODEL")
    args = ap.parse_args()

    if args.model:
        global MODEL
        MODEL = args.model

    if not os.getenv("OPENAI_API_KEY"):
        sys.exit("OPENAI_API_KEY not set.")

    for t in args.tickers:
        try:
            brief = generate_brief(t)
            outlook = brief.get("qualitative_outlook", "")
            print(f"\n  Outlook preview: {outlook[:200]}...\n")
        except Exception as e:
            print(f"\n[{t}] ERROR: {e!r}")
            import traceback
            traceback.print_exc()


if __name__ == "__main__":
    main()
