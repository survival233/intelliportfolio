"""
Market Data Client
==================
Single typed interface over yfinance (prices, fundamentals, news),
SEC EDGAR (10-K / 10-Q / 8-K filings), and FRED (macro indicators).

Modeled on the kaiko_client pattern: session-backed wrapper, structured
returns, graceful degradation on per-source failures.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any, Optional

import numpy as np
import pandas as pd
import requests
import yfinance as yf
from bs4 import BeautifulSoup

# SEC requires a self-identifying User-Agent for all programmatic access.
SEC_USER_AGENT = os.getenv(
    "SEC_USER_AGENT", "IntelliPortfolio Research research@example.com"
)
FRED_API_KEY = os.getenv("FRED_API_KEY", "")

# Curated macro series we surface to the agent.
MACRO_SERIES = {
    "fed_funds_rate": "DFF",
    "ten_year_treasury": "DGS10",
    "cpi_level": "CPIAUCSL",
    "unemployment_rate": "UNRATE",
    "real_gdp": "GDPC1",
}


class MarketDataClient:
    """One client, three upstream sources, predictable return shapes."""

    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": SEC_USER_AGENT})
        self._cik_cache: Optional[dict[str, str]] = None

    # ------------------------------------------------------------------
    # yfinance
    # ------------------------------------------------------------------
    def get_prices(self, ticker: str, period: str = "1y") -> pd.DataFrame:
        """OHLCV history. period: '1mo' | '3mo' | '6mo' | '1y' | '2y' | '5y'."""
        return yf.Ticker(ticker).history(period=period, auto_adjust=True)

    def get_fundamentals(self, ticker: str) -> dict[str, Any]:
        """Curated company info + three financial statements as JSON-safe dicts."""
        t = yf.Ticker(ticker)
        out: dict[str, Any] = {
            "ticker": ticker,
            "info": {},
            "income_stmt": {},
            "balance_sheet": {},
            "cashflow": {},
        }
        keep = [
            "longName", "sector", "industry", "marketCap", "trailingPE",
            "forwardPE", "priceToBook", "profitMargins", "operatingMargins",
            "returnOnEquity", "totalRevenue", "debtToEquity", "currentRatio",
            "freeCashflow", "operatingCashflow", "earningsGrowth",
            "revenueGrowth", "beta", "fiftyTwoWeekHigh", "fiftyTwoWeekLow",
            "longBusinessSummary",
        ]
        try:
            info = t.info or {}
            out["info"] = {k: info.get(k) for k in keep if k in info}
        except Exception as e:
            out["info_error"] = str(e)

        for key, attr in [
            ("income_stmt", "income_stmt"),
            ("balance_sheet", "balance_sheet"),
            ("cashflow", "cashflow"),
        ]:
            try:
                out[key] = self._df_to_dict(getattr(t, attr))
            except Exception as e:
                out[f"{key}_error"] = str(e)

        return out

    def get_yf_news(self, ticker: str, limit: int = 20) -> list[dict[str, Any]]:
        """Recent news items from Yahoo. Tolerates both old and new yfinance shapes."""
        try:
            items = yf.Ticker(ticker).news or []
        except Exception:
            return []

        results: list[dict[str, Any]] = []
        for n in items[:limit]:
            content = n.get("content") if isinstance(n.get("content"), dict) else n
            provider = content.get("provider") or {}
            canon = content.get("canonicalUrl") or {}
            results.append({
                "title": content.get("title", "") or n.get("title", ""),
                "publisher": (provider.get("displayName") if isinstance(provider, dict) else "")
                             or n.get("publisher", ""),
                "published": content.get("pubDate", "") or n.get("providerPublishTime", ""),
                "summary": content.get("summary", "") or n.get("summary", ""),
                "url": (canon.get("url") if isinstance(canon, dict) else "")
                       or n.get("link", ""),
            })
        return results

    @staticmethod
    def _df_to_dict(df: Optional[pd.DataFrame]) -> dict[str, Any]:
        if df is None or df.empty:
            return {}
        df = df.copy()
        df.columns = [
            c.isoformat() if hasattr(c, "isoformat") else str(c) for c in df.columns
        ]
        return df.where(pd.notna(df), None).to_dict()

    # ------------------------------------------------------------------
    # SEC EDGAR
    # ------------------------------------------------------------------
    def _load_cik_map(self) -> dict[str, str]:
        if self._cik_cache is not None:
            return self._cik_cache
        url = "https://www.sec.gov/files/company_tickers.json"
        r = self.session.get(url, timeout=self.timeout)
        r.raise_for_status()
        data = r.json()
        self._cik_cache = {
            entry["ticker"].upper(): str(entry["cik_str"]).zfill(10)
            for entry in data.values()
        }
        return self._cik_cache

    def ticker_to_cik(self, ticker: str) -> Optional[str]:
        return self._load_cik_map().get(ticker.upper())

    def list_filings(
        self,
        ticker: str,
        form_types: Optional[list[str]] = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Recent filings index from EDGAR. Default form_types: 10-K, 10-Q, 8-K."""
        form_types = form_types or ["10-K", "10-Q", "8-K"]
        cik = self.ticker_to_cik(ticker)
        if not cik:
            return []

        url = f"https://data.sec.gov/submissions/CIK{cik}.json"
        r = self.session.get(url, timeout=self.timeout)
        r.raise_for_status()
        recent = r.json().get("filings", {}).get("recent", {})

        forms = recent.get("form", [])
        accessions = recent.get("accessionNumber", [])
        primary_docs = recent.get("primaryDocument", [])
        filed_dates = recent.get("filingDate", [])
        report_dates = recent.get("reportDate", [])

        out: list[dict[str, Any]] = []
        for form, accession, primary, filed, reported in zip(
            forms, accessions, primary_docs, filed_dates, report_dates
        ):
            if form not in form_types:
                continue
            acc_no_dashes = accession.replace("-", "")
            out.append({
                "form": form,
                "accession": accession,
                "filed": filed,
                "report_date": reported,
                "primary_doc": primary,
                "url": (
                    f"https://www.sec.gov/Archives/edgar/data/"
                    f"{int(cik)}/{acc_no_dashes}/{primary}"
                ),
                "cik": cik,
            })
            if len(out) >= limit:
                break
        return out

    def fetch_filing_text(self, filing: dict[str, Any]) -> str:
        """Download a filing's primary doc and return cleaned plain text."""
        time.sleep(0.15)  # be polite to EDGAR (~6 req/s ceiling)
        r = self.session.get(filing["url"], timeout=60)
        r.raise_for_status()
        soup = BeautifulSoup(r.content, "html.parser")
        for tag in soup(["script", "style"]):
            tag.decompose()
        lines = (ln.strip() for ln in soup.get_text(separator="\n").splitlines())
        return "\n".join(ln for ln in lines if ln)

    # ------------------------------------------------------------------
    # FRED
    # ------------------------------------------------------------------
    def get_macro_series(
        self, series_id: str, observations: int = 12
    ) -> list[dict[str, Any]]:
        if not FRED_API_KEY:
            return []
        url = "https://api.stlouisfed.org/fred/series/observations"
        params = {
            "series_id": series_id,
            "api_key": FRED_API_KEY,
            "file_type": "json",
            "sort_order": "desc",
            "limit": observations,
        }
        r = requests.get(url, params=params, timeout=self.timeout)
        r.raise_for_status()
        return r.json().get("observations", [])

    def get_macro_snapshot(self) -> dict[str, Any]:
        """Latest observation for each curated macro series."""
        snap: dict[str, Any] = {"as_of": datetime.now(timezone.utc).isoformat()}
        if not FRED_API_KEY:
            snap["note"] = "FRED_API_KEY not set; macro context unavailable."
            return snap
        for name, series_id in MACRO_SERIES.items():
            try:
                obs = self.get_macro_series(series_id, observations=1)
                if obs:
                    snap[name] = {
                        "value": obs[0].get("value"),
                        "date": obs[0].get("date"),
                        "series_id": series_id,
                    }
            except Exception as e:
                snap[name] = {"error": str(e)}
        return snap

    # ------------------------------------------------------------------
    # Computed metrics
    # ------------------------------------------------------------------
    def compute_metrics(self, ticker: str) -> dict[str, Any]:
        """1-year return, annualized vol, max drawdown, beta vs SPY."""
        prices = self.get_prices(ticker, period="1y")
        if prices.empty:
            return {"error": "No price data"}

        rets = prices["Close"].pct_change().dropna()
        spy = self.get_prices("SPY", period="1y")
        spy_rets = spy["Close"].pct_change().dropna()

        beta: Optional[float] = None
        if not spy_rets.empty:
            aligned = pd.concat([rets, spy_rets], axis=1, join="inner")
            aligned.columns = ["asset", "spy"]
            if len(aligned) > 30 and aligned["spy"].var() > 0:
                beta = float(aligned.cov().iloc[0, 1] / aligned["spy"].var())

        cummax = prices["Close"].cummax()
        drawdown = (prices["Close"] - cummax) / cummax

        return {
            "ticker": ticker,
            "period": "1y",
            "total_return": float(prices["Close"].iloc[-1] / prices["Close"].iloc[0] - 1),
            "annualized_volatility": float(rets.std() * np.sqrt(252)),
            "max_drawdown": float(drawdown.min()),
            "beta_vs_spy": beta,
            "latest_close": float(prices["Close"].iloc[-1]),
            "latest_date": prices.index[-1].isoformat(),
            "obs_count": int(len(prices)),
        }


# ----------------------------------------------------------------------
# Smoke test
# ----------------------------------------------------------------------
if __name__ == "__main__":
    import sys, json
    tk = sys.argv[1] if len(sys.argv) > 1 else "AAPL"
    c = MarketDataClient()
    print(f"\n--- metrics({tk}) ---")
    print(json.dumps(c.compute_metrics(tk), indent=2, default=str))
    print(f"\n--- filings({tk}) ---")
    for f in c.list_filings(tk, limit=3):
        print(f"  {f['form']:6s} {f['filed']}  {f['url']}")
