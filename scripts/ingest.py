"""
Per-ticker ingestion (hybrid: equities + crypto).

Pulls structured data for one or more tickers and writes per-ticker artifacts
to ``data/{TICKER}/``. Auto-detects asset class:

  - Equities (e.g. AAPL, MSFT)   - yfinance + SEC EDGAR + (optional) FRED
  - Crypto   (e.g. BTC, ETH)     - CoinGecko + Kaiko reference + yfinance news

Use ``--asset-class equity|crypto`` to force detection if a symbol is ambiguous.

Per-ticker outputs (common across asset classes):
    overview.json          asset class + canonical fields the agent reads first
    metrics.json           computed quantitative metrics
    news.json, news.txt    recent headlines (JSON + flat text for indexing)
    ingest_summary.json    machine summary of what was fetched

Equity-only:
    fundamentals.json      yfinance company info + 3 financial statements
    prices.csv             daily OHLCV from yfinance
    filings/*.txt          SEC filings (10-K / 10-Q / 8-K) cleaned plain text
    filings_index.json     metadata for each saved filing
    macro.json             FRED snapshot (or 'disabled' note)

Crypto-only:
    profile.json           CoinGecko description, links, dev/community signals
    prices.csv             daily close + volume from CoinGecko
    kaiko_reference.json   canonical asset metadata (when KAIKO_API_KEY is set)
    global.json            BTC/ETH dominance + total mcap snapshot

Usage (from repository root):
    python scripts/ingest.py AAPL
    python scripts/ingest.py AAPL BTC MSFT ETH
    python scripts/ingest.py BTC --asset-class crypto
    python scripts/ingest.py AAPL --filings-limit 4 --forms 10-K 10-Q
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from typing import Any, Optional

from dotenv import load_dotenv

from crypto_data_client import CryptoDataClient
from market_data_client import MarketDataClient
from paths import DATA_DIR, REPO_ROOT

load_dotenv(REPO_ROOT / ".env")
MAX_FILING_CHARS = 200_000  # truncate enormous 10-Ks so chunking stays sane


# ----------------------------------------------------------------------
# equity path (legacy: yfinance + SEC EDGAR + FRED)
# ----------------------------------------------------------------------
def ingest_equity(
    client: MarketDataClient,
    ticker: str,
    filings_limit: int = 6,
    form_types: Optional[list[str]] = None,
) -> dict:
    ticker = ticker.upper()
    tdir = DATA_DIR / ticker
    (tdir / "filings").mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "ticker": ticker,
        "asset_class": "equity",
        "ingested_at": datetime.now(timezone.utc).isoformat(),
    }

    print(f"[{ticker}] prices...")
    try:
        prices = client.get_prices(ticker, period="1y")
        prices.to_csv(tdir / "prices.csv")
        summary["prices"] = {"rows": len(prices)}
    except Exception as e:
        summary["prices_error"] = str(e); print(f"  ! {e}")

    print(f"[{ticker}] metrics...")
    try:
        metrics = client.compute_metrics(ticker)
        (tdir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str))
        summary["metrics"] = metrics
    except Exception as e:
        summary["metrics_error"] = str(e); print(f"  ! {e}")

    print(f"[{ticker}] fundamentals...")
    try:
        fund = client.get_fundamentals(ticker)
        (tdir / "fundamentals.json").write_text(json.dumps(fund, indent=2, default=str))
        summary["fundamentals"] = {"path": "fundamentals.json"}
    except Exception as e:
        summary["fundamentals_error"] = str(e); print(f"  ! {e}")

    print(f"[{ticker}] news...")
    try:
        news = client.get_yf_news(ticker, limit=20)
        (tdir / "news.json").write_text(
            json.dumps(news, indent=2, default=str), encoding="utf-8"
        )
        text = "\n\n".join(
            f"[{n.get('published','')}] {n.get('title','')} "
            f"({n.get('publisher','')})\n{n.get('summary','')}"
            for n in news
        )
        (tdir / "news.txt").write_text(text, encoding="utf-8")
        summary["news"] = {"items": len(news)}
    except Exception as e:
        summary["news_error"] = str(e); print(f"  ! {e}")

    print(f"[{ticker}] filings index...")
    try:
        filings = client.list_filings(
            ticker, form_types=form_types, limit=filings_limit
        )
        saved = []
        for f in filings:
            safe_form = f["form"].replace("/", "-")
            fname = f"{safe_form}_{f['filed']}_{f['accession']}.txt"
            fpath = tdir / "filings" / fname
            if fpath.exists():
                print(f"  - {f['form']:6s} {f['filed']} (cached)")
            else:
                print(f"  - {f['form']:6s} {f['filed']} fetching...")
                try:
                    text = client.fetch_filing_text(f)
                    if len(text) > MAX_FILING_CHARS:
                        text = text[:MAX_FILING_CHARS] + "\n\n[TRUNCATED]"
                    fpath.write_text(text, encoding="utf-8")
                except Exception as e:
                    print(f"    ! {e}")
                    continue
            saved.append({
                **f,
                "local_path": f"filings/{fname}",
                "chars": fpath.stat().st_size if fpath.exists() else 0,
            })
        (tdir / "filings_index.json").write_text(json.dumps(saved, indent=2, default=str))
        summary["filings"] = {"count": len(saved)}
    except Exception as e:
        summary["filings_error"] = str(e); print(f"  ! {e}")

    print(f"[{ticker}] macro...")
    try:
        macro = client.get_macro_snapshot()
        (tdir / "macro.json").write_text(json.dumps(macro, indent=2, default=str))
        summary["macro"] = {"path": "macro.json"}
    except Exception as e:
        summary["macro_error"] = str(e); print(f"  ! {e}")

    # Unified overview the MCP server reads regardless of asset class.
    fund_info: dict[str, Any] = {}
    try:
        fund_info = (
            json.loads((tdir / "fundamentals.json").read_text())
        ).get("info", {})
    except Exception:
        pass
    overview = {
        "ticker": ticker,
        "asset_class": "equity",
        "name": fund_info.get("longName"),
        "sector": fund_info.get("sector"),
        "industry": fund_info.get("industry"),
        "market_cap": fund_info.get("marketCap"),
        "summary": fund_info.get("longBusinessSummary"),
        "beta": fund_info.get("beta"),
    }
    (tdir / "overview.json").write_text(json.dumps(overview, indent=2, default=str))

    (tdir / "ingest_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(f"[{ticker}] done.\n")
    return summary


# ----------------------------------------------------------------------
# crypto path (CoinGecko + Kaiko reference + yfinance news)
# ----------------------------------------------------------------------
def ingest_crypto(client: CryptoDataClient, symbol: str) -> dict:
    symbol = symbol.upper()
    tdir = DATA_DIR / symbol
    tdir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {
        "ticker": symbol,
        "asset_class": "crypto",
        "ingested_at": datetime.now(timezone.utc).isoformat(),
    }

    print(f"[{symbol}] prices (CoinGecko)...")
    try:
        prices = client.get_ohlc_history(symbol, days=365)
        if prices.empty:
            raise RuntimeError("CoinGecko returned no history")
        prices.to_csv(tdir / "prices.csv")
        summary["prices"] = {"rows": len(prices)}
    except Exception as e:
        summary["prices_error"] = str(e); print(f"  ! {e}")

    print(f"[{symbol}] metrics...")
    try:
        metrics = client.compute_metrics(symbol)
        (tdir / "metrics.json").write_text(json.dumps(metrics, indent=2, default=str))
        summary["metrics"] = metrics
    except Exception as e:
        summary["metrics_error"] = str(e); print(f"  ! {e}")

    print(f"[{symbol}] market snapshot + profile (CoinGecko)...")
    snapshot: dict[str, Any] = {}
    profile: dict[str, Any] = {}
    try:
        snapshot = client.get_market_snapshot(symbol)
    except Exception as e:
        summary["snapshot_error"] = str(e); print(f"  ! snapshot: {e}")
    try:
        profile = client.get_coin_profile(symbol)
    except Exception as e:
        summary["profile_error"] = str(e); print(f"  ! profile: {e}")
    got_real_data = bool(snapshot.get("price_usd")) or bool(profile.get("name"))
    prof_path = tdir / "profile.json"
    if got_real_data or not prof_path.exists():
        prof_path.write_text(
            json.dumps({"snapshot": snapshot, "profile": profile}, indent=2, default=str),
            encoding="utf-8",
        )
    else:
        print(f"  ~ keeping existing profile.json (this run hit rate limits)")
        try:
            cached = json.loads(prof_path.read_text(encoding="utf-8"))
            snapshot = snapshot or cached.get("snapshot") or {}
            profile = profile or cached.get("profile") or {}
        except Exception:
            pass

    print(f"[{symbol}] kaiko reference...")
    try:
        kref = client.get_kaiko_reference(symbol)
        (tdir / "kaiko_reference.json").write_text(json.dumps(kref, indent=2, default=str))
        summary["kaiko_reference"] = (
            "ok" if "code" in kref else kref.get("note", "unavailable")
        )
    except Exception as e:
        summary["kaiko_error"] = str(e); print(f"  ! {e}")

    print(f"[{symbol}] news (yfinance)...")
    try:
        news = client.get_yf_news(symbol, limit=20)
        (tdir / "news.json").write_text(
            json.dumps(news, indent=2, default=str), encoding="utf-8"
        )
        text = "\n\n".join(
            f"[{n.get('published','')}] {n.get('title','')} "
            f"({n.get('publisher','')})\n{n.get('summary','')}"
            for n in news
        )
        (tdir / "news.txt").write_text(text, encoding="utf-8")
        summary["news"] = {"items": len(news)}
    except Exception as e:
        summary["news_error"] = str(e); print(f"  ! {e}")

    print(f"[{symbol}] global market snapshot...")
    try:
        glob = client.get_global_snapshot()
        (tdir / "global.json").write_text(json.dumps(glob, indent=2, default=str))
    except Exception as e:
        summary["global_error"] = str(e); print(f"  ! {e}")

    overview = {
        "ticker": symbol,
        "asset_class": "crypto",
        "name": snapshot.get("name") or profile.get("name"),
        "categories": profile.get("categories") or [],
        "asset_platform_id": profile.get("asset_platform_id"),
        "market_cap": snapshot.get("market_cap_usd"),
        "market_cap_rank": snapshot.get("market_cap_rank"),
        "homepage": profile.get("homepage"),
        "summary": (profile.get("description_en") or "")[:4000],
        "genesis_date": profile.get("genesis_date"),
    }
    (tdir / "overview.json").write_text(json.dumps(overview, indent=2, default=str))

    (tdir / "ingest_summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(f"[{symbol}] done.\n")
    return summary


# ----------------------------------------------------------------------
# entrypoint
# ----------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="+", help="Tickers, e.g. AAPL MSFT BTC ETH")
    ap.add_argument(
        "--asset-class",
        choices=["auto", "equity", "crypto"],
        default="auto",
        help="Force the ingest path. Default 'auto' detects via Kaiko ref + "
             "CoinGecko + a curated crypto symbol list.",
    )
    ap.add_argument("--filings-limit", type=int, default=6)
    ap.add_argument(
        "--forms",
        nargs="+",
        default=["10-K", "10-Q", "8-K"],
        help="SEC form types to fetch (equities only).",
    )
    args = ap.parse_args()

    equity_client = MarketDataClient()
    crypto_client = CryptoDataClient()

    for t in args.tickers:
        try:
            if args.asset_class == "equity":
                is_crypto = False
            elif args.asset_class == "crypto":
                is_crypto = True
            else:
                is_crypto = crypto_client.is_crypto_symbol(t)
                if is_crypto:
                    print(f"[{t}] detected asset class: crypto")
                else:
                    print(f"[{t}] detected asset class: equity")

            if is_crypto:
                ingest_crypto(crypto_client, t)
            else:
                ingest_equity(
                    equity_client, t,
                    filings_limit=args.filings_limit,
                    form_types=args.forms,
                )
        except Exception as e:
            print(f"[{t}] FATAL: {e}\n")


if __name__ == "__main__":
    main()
