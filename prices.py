"""
Live price fetchers for the Household Wealth Dashboard.

Three free, no-key data sources, one per asset class:
  - Indian mutual funds  -> AMFI daily NAV text dump
  - Stocks / indices / global ETFs -> yfinance
  - Crypto (BTC, SOL, ...) -> CoinGecko free API

Every fetcher follows the same contract and the same failure philosophy:
  * Network/parse calls are wrapped in @st.cache_data(ttl=3600) so we hit each
    upstream at most once an hour (the spec's anti-hammer requirement).
  * On ANY failure (timeout, HTTP error, missing symbol, parse error) the
    fetcher returns None instead of raising. The caller — get_price_for_holding
    — then falls back to the last-stored DB price and flags the row "stale".
    The app therefore never crashes on a bad fetch.

All prices are returned in INR. yfinance tickers for Indian instruments must
carry the exchange suffix (e.g. RELIANCE.NS); global tickers (e.g. VOO) are
fetched in their native currency and converted to INR via the USD/INR rate.
"""

from datetime import datetime

import requests
import streamlit as st

try:
    import yfinance as yf
except Exception:  # pragma: no cover - yfinance optional at import time
    yf = None

import db

AMFI_URL = "https://www.amfiindia.com/spages/NAVAll.txt"
COINGECKO_URL = "https://api.coingecko.com/api/v3/simple/price"
REQUEST_TIMEOUT = 15

# CoinGecko uses internal coin ids. Map common tickers the user might type.
COINGECKO_IDS = {
    "BTC": "bitcoin",
    "BTCUSD": "bitcoin",
    "BITCOIN": "bitcoin",
    "SOL": "solana",
    "SOLUSD": "solana",
    "SOLANA": "solana",
    "ETH": "ethereum",
    "USDT": "tether",
    "USDC": "usd-coin",
}


# ---------------------------------------------------------------------------
# USD -> INR (needed to normalise global/US holdings into INR)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def get_usd_inr():
    """USD/INR spot via yfinance (USDINR=X).

    Source: yfinance FX pair. Failure behaviour: returns a conservative
    fallback of 83.0 so global-asset valuation degrades gracefully rather than
    crashing — the number is clearly labelled as approximate in the UI.
    """
    if yf is None:
        return 83.0
    try:
        fx = yf.Ticker("USDINR=X")
        px = _yf_last_price(fx)
        return float(px) if px else 83.0
    except Exception:
        return 83.0


# ---------------------------------------------------------------------------
# AMFI mutual-fund NAVs
# ---------------------------------------------------------------------------
def parse_amfi(text):
    """AMFI publishes both a six-column file and a split scheme/plan/option file."""
    import math
    navs = {}
    for line in text.splitlines():
        fields = [s.strip() for s in line.split(";")]
        if len(fields) < 6 or not fields[0].isdigit():
            continue
        try:
            price = float(fields[-2])
            day = datetime.strptime(fields[-1], "%d-%b-%Y").date().isoformat()
        except ValueError:
            continue
        if math.isfinite(price) and price > 0:
            navs[fields[0]] = (day, price, " · ".join(fields[3:-2]))
    return navs


@st.cache_data(ttl=3600, show_spinner=False)
def amfi_quotes():
    for url in (AMFI_URL, "https://portal.amfiindia.com/spages/NAVAll.txt"):
        try:
            response = requests.get(url, timeout=(3, 7))
            response.raise_for_status()
            quotes = parse_amfi(response.text)
            if quotes:
                return quotes
        except requests.RequestException:
            continue
    return {}


def fetch_amfi_navs():
    """Backward-compatible price-only mapping for Classic tools."""
    return {code: row[1] for code, row in amfi_quotes().items()}


def get_mf_nav(scheme_code):
    """Look up one scheme's NAV from the cached AMFI table. None if absent."""
    if not scheme_code:
        return None
    return fetch_amfi_navs().get(str(scheme_code).strip())


# ---------------------------------------------------------------------------
# Stocks / indices / global ETFs (yfinance)
# ---------------------------------------------------------------------------
def _yf_last_price(ticker_obj):
    """Best-effort last price from a yfinance Ticker, across API variants."""
    # fast_info is cheapest; fall back to history if it's unavailable.
    try:
        fi = ticker_obj.fast_info
        px = fi.get("last_price") if hasattr(fi, "get") else fi["last_price"]
        if px:
            return float(px)
    except Exception:
        pass
    try:
        hist = ticker_obj.history(period="5d")
        if not hist.empty:
            return float(hist["Close"].dropna().iloc[-1])
    except Exception:
        pass
    return None


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_stock_price(ticker, is_global=False):
    """Last price for a stock/index/ETF via yfinance, returned in INR.

    Source: yfinance (Yahoo Finance). Indian tickers need a .NS/.BO suffix and
    are already in INR; global tickers (is_global=True) come back in USD and
    are multiplied by the USD/INR rate. Failure behaviour: returns None on any
    error or unknown symbol so the caller can use the last-stored price.
    """
    if yf is None or not ticker:
        return None
    try:
        px = _yf_last_price(yf.Ticker(ticker))
        if px is None:
            return None
        if is_global:
            px *= get_usd_inr()
        return float(px)
    except Exception:
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def fetch_stock_close_on(ticker, date_str):
    """Close price on (or the last trading day at/before) `date_str` (ISO),
    via yfinance history. Used by the transactions ledger's lazy bench_units
    backfill (returns.py) — a row recorded while the live NIFTYBEES fetch was
    down gets its benchmark leg reconstructed from that day's actual close.
    Same failure philosophy as every other fetcher here: None on any error,
    never raises. Cached per (ticker, date) so a persistently unfetchable
    date costs at most one upstream call per hour.
    """
    if yf is None or not ticker or not date_str:
        return None
    try:
        from datetime import timedelta
        d = datetime.fromisoformat(str(date_str)).date()
        # 7-day lookback window so weekends/holidays resolve to the last
        # trading close at/before the requested date.
        hist = yf.Ticker(ticker).history(
            start=(d - timedelta(days=7)).isoformat(),
            end=(d + timedelta(days=1)).isoformat(),
        )
        if hist.empty:
            return None
        return float(hist["Close"].dropna().iloc[-1])
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Crypto (CoinGecko)
#
# DORMANT since the 2026-07-21 targets sitting: the Vault's Crypto sleeve was
# retired (db.py's TARGET_ALLOCATION no longer carries it, and the Holdings
# add-forms in app.py no longer offer asset_type "crypto"), so nothing in the
# app can create a holding that reaches this function anymore. Left in place
# harmlessly rather than deleted — crypto exposure now lives only via the
# Sentinel probation charter (dt_system/RUNBOOK.md §4), never the Vault.
# ---------------------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner=False)
def fetch_crypto_price(coin_key):
    """Spot price in INR for a crypto asset via CoinGecko's free simple/price.

    Source: https://api.coingecko.com/api/v3/simple/price (no key required).
    `coin_key` may be a friendly ticker (BTC/SOL) mapped via COINGECKO_IDS or a
    raw CoinGecko id (e.g. 'bitcoin'). Failure behaviour: returns None on any
    error so the holding falls back to its last-stored price and is flagged
    stale.
    """
    if not coin_key:
        return None
    coin_id = COINGECKO_IDS.get(str(coin_key).upper(), str(coin_key).lower())
    try:
        resp = requests.get(
            COINGECKO_URL,
            params={"ids": coin_id, "vs_currencies": "inr"},
            timeout=REQUEST_TIMEOUT,
        )
        resp.raise_for_status()
        data = resp.json()
        return float(data[coin_id]["inr"])
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Unified resolver used by the app
# ---------------------------------------------------------------------------
def get_price_for_holding(holding):
    """Resolve the current INR price for one holding row.

    Routing:
      - manual override set        -> use it (never stale)
      - asset_type == 'mf'         -> AMFI NAV by scheme code
      - asset_type == 'stock'      -> yfinance (.NS etc., INR)
      - asset_type == 'global'     -> yfinance in USD -> INR
      - asset_type == 'crypto'     -> CoinGecko (INR)
      - asset_type == 'manual'     -> stored manual price / last price

    Returns (price, is_stale, source_label). On a live-fetch miss we return the
    last-stored DB price with is_stale=True; if there is no stored price either,
    we fall back to the holding's buy_price (still flagged stale) so the row can
    render rather than crash. On a successful live fetch we also persist the
    price back to the DB via db.cache_price for future fallback.
    """
    atype = (holding.get("asset_type") or "manual").lower()
    manual = holding.get("manual_price")

    # Explicit manual override always wins and is considered fresh.
    if manual not in (None, "") and atype == "manual":
        return float(manual), False, "manual"
    if manual not in (None, ""):
        return float(manual), False, "manual override"

    price = None
    source = atype
    if atype == "mf":
        price = get_mf_nav(holding.get("ticker"))
        source = "AMFI"
    elif atype == "stock":
        price = fetch_stock_price(holding.get("ticker"), is_global=False)
        source = "yfinance"
    elif atype == "global":
        price = fetch_stock_price(holding.get("ticker"), is_global=True)
        source = "yfinance (USD→INR)"
    elif atype == "crypto":
        # Dormant path (see the Crypto/CoinGecko section note above): no UI
        # path creates asset_type "crypto" holdings since the 2026-07-21
        # targets sitting. Kept for any pre-existing row / direct DB entry.
        price = fetch_crypto_price(holding.get("ticker"))
        source = "CoinGecko"

    if price is not None:
        # Persist for future stale-fallback, then return fresh.
        try:
            db.cache_price(holding["id"], price)
        except Exception:
            pass
        return price, False, source

    # --- Fetch failed: graceful degradation ---
    last = holding.get("last_price")
    if last not in (None, ""):
        return float(last), True, f"{source} (stale)"
    # No stored price at all — fall back to buy price so we never crash.
    return float(holding.get("buy_price") or 0.0), True, "buy price (no data)"


def last_price_age(holding):
    """Human-readable age of the stored price, for the 'stale' tooltip."""
    ts = holding.get("last_price_time")
    if not ts:
        return "never"
    try:
        dt = datetime.fromisoformat(ts)
        delta = datetime.now() - dt
        hours = delta.total_seconds() / 3600
        if hours < 1:
            return f"{int(delta.total_seconds() // 60)}m ago"
        if hours < 48:
            return f"{int(hours)}h ago"
        return f"{int(hours // 24)}d ago"
    except Exception:
        return ts
