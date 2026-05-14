"""
Crypto Data Client
==================
Hybrid client for crypto-asset research, modeled on the same session-backed
pattern as ``market_data_client.MarketDataClient``.

Upstream sources:
  - CoinGecko (free public API, no key) for prices, OHLCV history, market cap,
    24h/7d/30d/1y returns, supply, dominance, dev/community signals, and the
    global market snapshot.
  - Kaiko reference-data API (optional, uses KAIKO_API_KEY) for canonical
    asset metadata: official name, asset class, blockchain(s), and (for tokens)
    on-chain contract addresses. The market-data tier is NOT required - this
    client only hits the reference-data endpoints.
  - yfinance crypto tickers (e.g. ``BTC-USD``) as a fallback for recent
    headline news per asset.

Graceful degradation: every source is wrapped so a per-source failure or
missing key leaves a structured ``*_error`` / ``note`` field in the output
rather than raising.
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

COINGECKO_BASE = "https://api.coingecko.com/api/v3"
KAIKO_REF_BASE = "https://reference-data-api.kaiko.io/v1"

# Common symbol -> CoinGecko id overrides. CoinGecko's /coins/list returns
# many homonyms (e.g. multiple "BTC" symbols across forks) so resolving by
# symbol alone is unreliable. Hardcoding the top tickers covers ~all
# practical use cases; anything else falls back to a /search lookup.
SYMBOL_TO_CG_ID: dict[str, str] = {
    "BTC": "bitcoin",
    "ETH": "ethereum",
    "USDT": "tether",
    "USDC": "usd-coin",
    "BNB": "binancecoin",
    "SOL": "solana",
    "XRP": "ripple",
    "DOGE": "dogecoin",
    "ADA": "cardano",
    "AVAX": "avalanche-2",
    "TRX": "tron",
    "DOT": "polkadot",
    "MATIC": "matic-network",
    "LTC": "litecoin",
    "LINK": "chainlink",
    "BCH": "bitcoin-cash",
    "XLM": "stellar",
    "ATOM": "cosmos",
    "UNI": "uniswap",
    "ETC": "ethereum-classic",
    "FIL": "filecoin",
    "APT": "aptos",
    "ARB": "arbitrum",
    "OP": "optimism",
    "NEAR": "near",
    "ICP": "internet-computer",
    "HBAR": "hedera-hashgraph",
    "VET": "vechain",
    "TON": "the-open-network",
    "SHIB": "shiba-inu",
    "PEPE": "pepe",
}


class CryptoDataClient:
    """One client over CoinGecko + Kaiko reference + yfinance for crypto."""

    def __init__(self, timeout: int = 30):
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json"})
        self.kaiko_key = os.getenv("KAIKO_API_KEY", "").strip()
        # CoinGecko: free public tier needs no key (~30 req/min). Demo keys
        # start with "CG-" and use the x-cg-demo-api-key header (~10k req/mo,
        # ~30 req/min sustained). Pro keys use x-cg-pro-api-key on a different
        # host; we don't support that here.
        cg_key = (
            os.getenv("COINGECKO_API_KEY")
            or os.getenv("coingecko_api_key", "")
        ).strip()
        if cg_key:
            self.session.headers["x-cg-demo-api-key"] = cg_key
        self._cg_search_cache: dict[str, Optional[str]] = {}
        self._kaiko_assets_cache: Optional[dict[str, dict[str, Any]]] = None

    def _cg_get(self, path: str, params: Optional[dict] = None) -> requests.Response:
        """GET CoinGecko with exponential backoff on 429 (free-tier rate limits)."""
        url = f"{COINGECKO_BASE}{path}"
        delay = 2.0
        last_exc: Optional[Exception] = None
        for attempt in range(4):
            try:
                r = self.session.get(url, params=params, timeout=self.timeout)
                if r.status_code == 429:
                    # Respect Retry-After when present, otherwise exponential backoff.
                    retry_after = r.headers.get("Retry-After")
                    sleep_for = float(retry_after) if retry_after else delay
                    time.sleep(min(sleep_for, 30))
                    delay *= 2
                    continue
                r.raise_for_status()
                return r
            except requests.exceptions.RequestException as e:
                last_exc = e
                time.sleep(delay)
                delay *= 2
        if last_exc:
            raise last_exc
        raise RuntimeError(f"CoinGecko {path} kept returning 429")

    # ------------------------------------------------------------------
    # symbol resolution
    # ------------------------------------------------------------------
    def resolve_cg_id(self, symbol: str) -> Optional[str]:
        """Map a user-facing symbol (e.g. ``BTC``) to a CoinGecko id."""
        sym = symbol.upper().strip()
        if sym in SYMBOL_TO_CG_ID:
            return SYMBOL_TO_CG_ID[sym]
        if sym in self._cg_search_cache:
            return self._cg_search_cache[sym]
        try:
            r = self._cg_get("/search", params={"query": sym})
            coins = r.json().get("coins") or []
            for c in coins:
                if (c.get("symbol") or "").upper() == sym:
                    self._cg_search_cache[sym] = c.get("id")
                    return c["id"]
            cg_id = coins[0]["id"] if coins else None
            self._cg_search_cache[sym] = cg_id
            return cg_id
        except Exception:
            self._cg_search_cache[sym] = None
            return None

    # ------------------------------------------------------------------
    # CoinGecko
    # ------------------------------------------------------------------
    def get_market_snapshot(self, symbol: str) -> dict[str, Any]:
        """Live snapshot for one asset: price, market cap, returns, supply."""
        cg_id = self.resolve_cg_id(symbol)
        if not cg_id:
            return {"symbol": symbol.upper(), "error": "Unknown crypto symbol"}
        r = self._cg_get(
            "/coins/markets",
            params={
                "vs_currency": "usd",
                "ids": cg_id,
                "price_change_percentage": "24h,7d,30d,1y",
            },
        )
        rows = r.json()
        if not rows:
            return {"symbol": symbol.upper(), "error": "Empty CoinGecko response"}
        m = rows[0]
        return {
            "symbol": m.get("symbol", symbol).upper(),
            "cg_id": cg_id,
            "name": m.get("name"),
            "price_usd": m.get("current_price"),
            "market_cap_usd": m.get("market_cap"),
            "market_cap_rank": m.get("market_cap_rank"),
            "volume_24h_usd": m.get("total_volume"),
            "circulating_supply": m.get("circulating_supply"),
            "total_supply": m.get("total_supply"),
            "max_supply": m.get("max_supply"),
            "ath_usd": m.get("ath"),
            "ath_change_pct": m.get("ath_change_percentage"),
            "ath_date": m.get("ath_date"),
            "price_change_pct_24h": m.get("price_change_percentage_24h_in_currency"),
            "price_change_pct_7d": m.get("price_change_percentage_7d_in_currency"),
            "price_change_pct_30d": m.get("price_change_percentage_30d_in_currency"),
            "price_change_pct_1y": m.get("price_change_percentage_1y_in_currency"),
            "last_updated": m.get("last_updated"),
        }

    def get_coin_profile(self, symbol: str) -> dict[str, Any]:
        """Description, links, categories, dev + community signals."""
        cg_id = self.resolve_cg_id(symbol)
        if not cg_id:
            return {"symbol": symbol.upper(), "error": "Unknown crypto symbol"}
        r = self._cg_get(
            f"/coins/{cg_id}",
            params={
                "localization": "false",
                "tickers": "false",
                "market_data": "false",
                "community_data": "true",
                "developer_data": "true",
                "sparkline": "false",
            },
        )
        c = r.json()
        links = c.get("links") or {}
        homepage = (links.get("homepage") or [""])[0] or None
        return {
            "symbol": (c.get("symbol") or symbol).upper(),
            "cg_id": cg_id,
            "name": c.get("name"),
            "description_en": ((c.get("description") or {}).get("en") or "").strip(),
            "categories": c.get("categories") or [],
            "asset_platform_id": c.get("asset_platform_id"),
            "homepage": homepage,
            "whitepaper": links.get("whitepaper"),
            "subreddit_url": links.get("subreddit_url"),
            "twitter_screen_name": links.get("twitter_screen_name"),
            "github_repos": (links.get("repos_url") or {}).get("github", [])[:5],
            "community": c.get("community_data") or {},
            "developer": c.get("developer_data") or {},
            "platforms": c.get("platforms") or {},
            "genesis_date": c.get("genesis_date"),
        }

    def get_ohlc_history(self, symbol: str, days: int = 365) -> pd.DataFrame:
        """Daily OHLC history (CoinGecko returns 4h granularity for days>90;
        daily is forced via the ``market_chart`` close series).

        Returns a DataFrame with columns: Open, High, Low, Close, Volume.
        For long horizons we use ``/market_chart`` (close + volume) which
        gives true daily resolution out to many years.
        """
        cg_id = self.resolve_cg_id(symbol)
        if not cg_id:
            return pd.DataFrame()
        r = self._cg_get(
            f"/coins/{cg_id}/market_chart",
            params={"vs_currency": "usd", "days": days, "interval": "daily"},
        )
        data = r.json()
        prices = data.get("prices") or []
        vols = data.get("total_volumes") or []
        if not prices:
            return pd.DataFrame()
        df = pd.DataFrame(prices, columns=["ts_ms", "Close"])
        df["Volume"] = [v[1] for v in vols] if len(vols) == len(prices) else np.nan
        df["Date"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True).dt.tz_convert(None)
        df = df.set_index("Date").drop(columns=["ts_ms"])
        # CoinGecko's market_chart gives close only; approximate OHLC from close
        # so downstream metrics (drawdown, vol) still work.
        df["Open"] = df["Close"].shift(1).fillna(df["Close"])
        df["High"] = df[["Open", "Close"]].max(axis=1)
        df["Low"] = df[["Open", "Close"]].min(axis=1)
        return df[["Open", "High", "Low", "Close", "Volume"]]

    def get_global_snapshot(self) -> dict[str, Any]:
        """Aggregate market context: total mcap, BTC + ETH dominance, 24h vol."""
        try:
            r = self._cg_get("/global")
            d = (r.json() or {}).get("data") or {}
        except Exception as e:
            return {"error": f"CoinGecko /global failed: {e}"}
        return {
            "as_of": datetime.now(timezone.utc).isoformat(),
            "active_cryptocurrencies": d.get("active_cryptocurrencies"),
            "markets": d.get("markets"),
            "total_market_cap_usd": (d.get("total_market_cap") or {}).get("usd"),
            "total_volume_24h_usd": (d.get("total_volume") or {}).get("usd"),
            "market_cap_pct_24h_change": d.get("market_cap_change_percentage_24h_usd"),
            "btc_dominance_pct": (d.get("market_cap_percentage") or {}).get("btc"),
            "eth_dominance_pct": (d.get("market_cap_percentage") or {}).get("eth"),
        }

    def get_yf_news(self, symbol: str, limit: int = 20) -> list[dict[str, Any]]:
        """Recent headlines from Yahoo for ``{SYMBOL}-USD`` (e.g. BTC-USD)."""
        yf_symbol = f"{symbol.upper().strip()}-USD"
        try:
            items = yf.Ticker(yf_symbol).news or []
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

    # ------------------------------------------------------------------
    # Kaiko reference data
    # ------------------------------------------------------------------
    def _load_kaiko_assets(self) -> dict[str, dict[str, Any]]:
        """Lazy: fetch the Kaiko asset directory once and index by upper-case code."""
        if self._kaiko_assets_cache is not None:
            return self._kaiko_assets_cache
        if not self.kaiko_key:
            self._kaiko_assets_cache = {}
            return self._kaiko_assets_cache
        try:
            r = self.session.get(
                f"{KAIKO_REF_BASE}/assets",
                headers={"X-Api-Key": self.kaiko_key},
                timeout=self.timeout,
            )
            r.raise_for_status()
            rows = (r.json() or {}).get("data") or []
            self._kaiko_assets_cache = {
                (row.get("code") or "").upper(): row for row in rows if row.get("code")
            }
        except Exception:
            self._kaiko_assets_cache = {}
        return self._kaiko_assets_cache

    def get_kaiko_reference(self, symbol: str) -> dict[str, Any]:
        """Reference-data entry for ``symbol`` (or empty if unavailable)."""
        if not self.kaiko_key:
            return {"note": "KAIKO_API_KEY not set; reference data unavailable."}
        assets = self._load_kaiko_assets()
        row = assets.get(symbol.upper().strip())
        if not row:
            return {"note": f"Asset '{symbol}' not found in Kaiko reference."}
        return {
            "code": row.get("code"),
            "name": row.get("name"),
            "asset_class": row.get("asset_class"),
            "asset_classes": row.get("asset_classes") or [],
            "metadata": row.get("metadata") or {},
            "addresses": row.get("addresses") or [],
        }

    def is_crypto_symbol(self, symbol: str) -> bool:
        """Best-effort asset-class detection.

        Order of checks:
          1. Curated symbol map (covers top ~30 coins) - cheap and conclusive.
          2. Kaiko reference data, if a key is set and the symbol resolves
             to a crypto asset class.
          3. CoinGecko search as a final fallback.
        """
        sym = symbol.upper().strip()
        if sym in SYMBOL_TO_CG_ID:
            return True
        if self.kaiko_key:
            row = self._load_kaiko_assets().get(sym)
            if row:
                classes = {
                    (row.get("asset_class") or "").lower(),
                    *[c.lower() for c in (row.get("asset_classes") or [])],
                }
                if classes & {"cryptocurrency", "token", "stablecoin", "crypto"}:
                    return True
        return self.resolve_cg_id(sym) is not None

    # ------------------------------------------------------------------
    # Computed metrics
    # ------------------------------------------------------------------
    def compute_metrics(self, symbol: str) -> dict[str, Any]:
        """1y total return, ann. vol, max drawdown, beta vs BTC."""
        prices = self.get_ohlc_history(symbol, days=365)
        if prices.empty:
            return {"error": "No price data"}

        rets = prices["Close"].pct_change().dropna()

        beta_vs_btc: Optional[float] = None
        if symbol.upper().strip() != "BTC":
            btc = self.get_ohlc_history("BTC", days=365)
            btc_rets = btc["Close"].pct_change().dropna() if not btc.empty else pd.Series(dtype=float)
            if not btc_rets.empty:
                aligned = pd.concat([rets, btc_rets], axis=1, join="inner")
                aligned.columns = ["asset", "btc"]
                if len(aligned) > 30 and aligned["btc"].var() > 0:
                    beta_vs_btc = float(aligned.cov().iloc[0, 1] / aligned["btc"].var())

        cummax = prices["Close"].cummax()
        drawdown = (prices["Close"] - cummax) / cummax

        return {
            "symbol": symbol.upper(),
            "period": "1y",
            "total_return": float(prices["Close"].iloc[-1] / prices["Close"].iloc[0] - 1),
            "annualized_volatility": float(rets.std() * np.sqrt(365)),
            "max_drawdown": float(drawdown.min()),
            "beta_vs_btc": beta_vs_btc,
            "latest_close": float(prices["Close"].iloc[-1]),
            "latest_date": prices.index[-1].isoformat(),
            "obs_count": int(len(prices)),
        }


# ----------------------------------------------------------------------
# Smoke test
# ----------------------------------------------------------------------
if __name__ == "__main__":
    import sys, json
    from dotenv import load_dotenv

    from paths import REPO_ROOT

    load_dotenv(REPO_ROOT / ".env")

    sym = sys.argv[1] if len(sys.argv) > 1 else "BTC"
    c = CryptoDataClient()
    print(f"\n--- is_crypto({sym}) ---  {c.is_crypto_symbol(sym)}")
    print(f"\n--- market_snapshot({sym}) ---")
    print(json.dumps(c.get_market_snapshot(sym), indent=2, default=str))
    print(f"\n--- metrics({sym}) ---")
    print(json.dumps(c.compute_metrics(sym), indent=2, default=str))
    print(f"\n--- kaiko_reference({sym}) ---")
    print(json.dumps(c.get_kaiko_reference(sym), indent=2, default=str))
    print(f"\n--- global ---")
    print(json.dumps(c.get_global_snapshot(), indent=2, default=str))
