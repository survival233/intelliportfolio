# IntelliPortfolio — Python pipeline

LLM-driven equity research assistant. Ingests fundamentals, SEC filings, news,
and macro data for a ticker, then produces a structured, source-cited research
brief via an MCP-based tool-using agent.

This directory holds all **CLI entrypoints** for the backend. Runtime outputs
(`data/`, `briefs/`, `eval_results.json`) are written at the **repository root**
(see `paths.py`). The dashboard UI lives in `../web/`.

> **What this is.** A pipeline that compresses an analyst's first-pass workflow
> from hours to minutes, with every claim traceable to a retrieved source.
>
> **What this is not.** A price predictor. The output is a balanced brief with
> a `qualitative_outlook` field and explicit `key_uncertainties` - not a
> directional forecast with a confidence score. Beating a 50% baseline on
> 30-day direction is not a defensible class-project claim; this pipeline does
> not try.

---

## Architecture

```
                     ┌────────────────────────────────────────┐
                     │           data sources                 │
                     │  yfinance  •  SEC EDGAR  •  FRED       │
                     └──────────────────┬─────────────────────┘
                                        │
                                        ▼
         ┌──────────────┐      ┌──────────────────────────┐
         │  ingest.py   │─────▶│  data/{TICKER}/          │
         │              │      │   prices.csv             │
         │  per-ticker  │      │   metrics.json           │
         │  pull        │      │   fundamentals.json      │
         └──────────────┘      │   news.json + news.txt   │
                               │   filings/*.txt          │
                               │   filings_index.json     │
                               │   macro.json             │
                               └────────────┬─────────────┘
                                            │
                                            ▼
                                  ┌──────────────────┐
                                  │ build_index.py   │
                                  │ chunk + embed    │
                                  └────────┬─────────┘
                                           │
                                           ▼
                          data/{TICKER}/knowledge_base.json
                                           │
   ┌───────────────────────────────────────┴────────────────────────────┐
   │                                                                    │
   ▼                                                                    ▼
┌────────────────────────────┐                       ┌─────────────────────────────┐
│   mcp_server.py            │  MCP/HTTP             │    analyst_agent.py         │
│                            │◀─────────────────────▶│                             │
│  list_available_tickers    │  tool calls           │  Phase 1+2: gather research │
│  get_company_overview      │                       │  Phase 3:   synthesize      │
│  get_key_metrics           │                       │             (JSON schema)   │
│  get_financial_statements  │                       └─────────────┬───────────────┘
│  search_filings  (RAG)     │                                     │
│  get_recent_news           │                                     ▼
│  get_macro_context         │                          briefs/{TICKER}_{DATE}.json
└────────────────────────────┘                                     │
                                                                   ▼
                                                            ┌────────────┐
                                                            │  eval.py   │
                                                            └────────────┘
```

---

## Setup

### 1. Clone and install

```bash
git clone <this repo>
cd intelliportfolio
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r scripts/requirements.txt
```

Python 3.11+ recommended (works on 3.10+).

### 2. Configure environment

```bash
cp .env.example .env                 # file lives at repository root
```

Edit `.env`:

| Variable           | Required | Notes |
|--------------------|----------|-------|
| `OPENAI_API_KEY`   | yes      | Used for embeddings + agent + synthesis + eval. |
| `SEC_USER_AGENT`   | yes      | SEC blocks programmatic access without an identifying User-Agent. Use a real name + email - they use it for abuse contact only. |
| `OPENAI_MODEL`     | no       | Defaults to `gpt-4o-mini`. Synthesis uses strict JSON schema, which requires `gpt-4o-mini-2024-07-18` or later. |
| `FRED_API_KEY`     | no       | Free from https://fred.stlouisfed.org/docs/api/api_key.html. Without it, macro tool returns a "disabled" note but everything else works. |
| `MCP_URL`          | no       | Override if you run the MCP server on a non-default host/port. |

### 3. Verify install

```bash
python scripts/market_data_client.py AAPL
```

You should see 1-year metrics and recent filings printed.

---

## End-to-end workflow

The whole pipeline is four commands, in this order:

```bash
# Run from repository root (paths resolve to ./data and ./briefs)

# 1. Pull raw data for one or more tickers
python scripts/ingest.py AAPL MSFT NVDA

# 2. Build per-ticker vector index over filings + news
python scripts/build_index.py AAPL MSFT NVDA

# 3. Start the MCP server (leave running in a separate terminal)
python scripts/mcp_server.py http

# 4. Generate briefs (in a different terminal)
python scripts/analyst_agent.py AAPL MSFT NVDA
```

Briefs land in `briefs/{TICKER}_{DATE}.json` with raw research notes alongside
in `briefs/{TICKER}_{DATE}_notes.txt`.

To evaluate briefs:

```bash
python scripts/eval.py briefs/*.json
cat eval_results.json
```

---

## Components

### `market_data_client.py`
Single typed wrapper over yfinance, SEC EDGAR, and FRED. Same pattern as the
`kaiko_client` you've used before - session-backed, predictable return shapes,
per-source error tolerance.

### `ingest.py`
Per-ticker pull. Writes prices, fundamentals, computed metrics, news, filings,
and a macro snapshot to `data/{TICKER}/`. Filing text is truncated to 200k
chars to keep chunking tractable.

```bash
python scripts/ingest.py AAPL                          # default forms: 10-K, 10-Q, 8-K
python scripts/ingest.py AAPL --filings-limit 4
python scripts/ingest.py AAPL --forms 10-K 10-Q        # skip 8-K spam
```

### `build_index.py`
Tokenizes (tiktoken `o200k_base`), chunks (500 tokens, 100 overlap), embeds
(`text-embedding-3-small`), writes `knowledge_base.json` per ticker. JSON on
disk - no Pinecone, no PostgreSQL.

### `mcp_server.py`
Exposes the analyst toolkit as MCP tools. Built on the same `FastMCP` pattern
as `mcp_server-1.py`. Streamable-HTTP by default; stdio supported via
`python scripts/mcp_server.py stdio`.

Tools available to the agent:

| Tool                       | Purpose |
|----------------------------|---------|
| `list_available_tickers`   | Which tickers have been ingested |
| `get_company_overview`     | Name, sector, industry, business summary |
| `get_key_metrics`          | Valuation, profitability, growth, 1y perf |
| `get_financial_statements` | Raw income / balance / cashflow line items |
| `search_filings`           | Semantic RAG over filings + news |
| `get_recent_news`          | Recent headlines |
| `get_macro_context`        | FRED rates, inflation, GDP, unemployment |

### `analyst_agent.py`
The orchestrator. Two phases:

1. **Research gathering.** Agent loop with `tool_choice="auto"`. Up to
   `MAX_TURNS=12` iterations, tool results truncated at 8k chars to protect
   context. Produces plain-text research notes.

2. **Synthesis.** Single structured-output call constrained by a JSON schema.
   No new tool calls in this step - the model only operates over the notes.

The two-phase split exists because doing tool-use and structured-JSON output in
the same call confuses smaller models. The synthesis schema is `strict: true`
so the output is guaranteed to parse.

### `eval.py`
Honest measurement. Specifically does NOT try to backtest directional accuracy
against realized returns. Measures:

- **Completeness** - all required sections populated with non-trivial content
- **Balance** - bull-case count vs bear-case count
- **Citation density** - LLM-as-judge classifies factual claims and whether
  each has an inline citation marker
- **Numeric inventory** - extracts numbers from quant sections for human
  spot-check against ground truth in `fundamentals.json`

---

## Brief output schema

```json
{
  "ticker": "AAPL",
  "as_of": "2026-05-13",
  "company_profile": {
    "name": "Apple Inc.",
    "sector": "Technology",
    "industry": "Consumer Electronics",
    "business_summary_1line": "..."
  },
  "quantitative_summary": {
    "valuation": "... [get_key_metrics]",
    "profitability": "...",
    "growth": "...",
    "balance_sheet": "...",
    "performance_1y": "..."
  },
  "recent_developments": [
    {"headline": "...", "impact": "...", "citation": "[get_recent_news]"}
  ],
  "bull_case":  ["...", "...", "..."],
  "bear_case":  ["...", "...", "..."],
  "key_uncertainties": ["...", "...", "..."],
  "macro_context_note": "...",
  "qualitative_outlook": "Balanced bull/bear narrative. No price target.",
  "data_gaps": ["What was missing"]
}
```

---

## Known limitations and honest caveats

- **yfinance is unofficial and rate-limited.** Yahoo can return empty data
  for some tickers or throttle bursts. `ingest.py` tolerates per-source
  failures and continues. If a fetch fails, re-run with one ticker at a time.

- **EDGAR full-text quality varies.** Older filings can be `.htm` with heavy
  inline boilerplate. The text extractor strips scripts/styles but does not
  do table-aware parsing. For research questions that hinge on specific
  table values, read the filing PDF directly.

- **FRED is optional.** If you skip `FRED_API_KEY`, the agent will note that
  macro context is unavailable. Don't fake it.

- **The brief is decision-support, not advice.** The synthesis system prompt
  explicitly forbids price targets and directional predictions. If you change
  that, document why - it will weaken every defense of the pipeline.

- **One synthesis call per brief is non-deterministic.** Two runs against the
  same notes will produce different text (same structure). For reproducibility,
  log seeds and `notes.txt` alongside the brief.

- **Peer comparison is not implemented.** The proposal mentioned benchmarking
  against sector peers. To add it, ingest the peer tickers and add a
  `compare_to_peers(ticker, peer_tickers)` tool to `mcp_server.py` that pulls
  `get_key_metrics` for each and formats a side-by-side. Left as a follow-up.

---

## Troubleshooting

**`Cannot reach MCP server at http://127.0.0.1:8000/mcp/`**
You forgot to start the server in another terminal:
```bash
python scripts/mcp_server.py http
```

**`SEC returned 403`**
Set `SEC_USER_AGENT` to a real `Name email@domain` string. The default placeholder
will eventually get blocked.

**`yfinance returned empty data for TICKER`**
Yahoo flakes. Retry `python scripts/ingest.py TICKER` once or twice. If it persistently
fails, the ticker may have been delisted or renamed.

**`json_schema not supported by model`**
You're on an older model. Set `OPENAI_MODEL=gpt-4o-mini` (or any model
released after 2024-07-18) in `.env`.

**`No knowledge base for TICKER`**
Run `python scripts/build_index.py TICKER` after `python scripts/ingest.py TICKER`.

**Brief is short and full of "insufficient data"**
The agent ran out of turns or `search_filings` got no hits. Check
`briefs/{TICKER}_{DATE}_notes.txt` to see what the agent actually pulled.
Increase `MAX_TURNS` in `analyst_agent.py` if needed, or improve the filing
queries by editing `RESEARCH_INSTRUCTIONS`.

---

## Project layout

```
intelliportfolio/
├── README.md                 # repo overview (frontend + scripts)
├── .env.example
├── package.json              # npm workspaces; `npm run dev` runs web/
├── web/                      # Vite + React dashboard
│   ├── package.json
│   ├── src/
│   ├── index.html
│   └── …
├── scripts/                  # Python pipeline (this README)
│   ├── paths.py              # REPO_ROOT, DATA_DIR, BRIEFS_DIR
│   ├── requirements.txt
│   ├── market_data_client.py
│   ├── ingest.py
│   ├── build_index.py
│   ├── mcp_server.py
│   ├── analyst_agent.py
│   └── eval.py
├── data/                     # created at runtime (repo root)
│   └── {TICKER}/
│       ├── prices.csv
│       ├── metrics.json
│       ├── fundamentals.json
│       ├── news.json
│       ├── news.txt
│       ├── filings/*.txt
│       ├── filings_index.json
│       ├── macro.json
│       ├── ingest_summary.json
│       └── knowledge_base.json
└── briefs/                   # created at runtime (repo root)
    ├── {TICKER}_{DATE}.json
    └── {TICKER}_{DATE}_notes.txt
```
