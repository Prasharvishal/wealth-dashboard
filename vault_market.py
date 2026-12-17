"""Read-only market overlays. Only public instrument identifiers reach quote providers."""

from concurrent.futures import ThreadPoolExecutor
import csv
import io
from zipfile import BadZipFile, ZipFile
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import math
import re

import requests
import streamlit as st

import prices
import vault_records as records_model

IST = timezone(timedelta(hours=5, minutes=30))
FX = "USDINR=X"
FUNDS = ("mf", "mutual_fund")


def today():
    return datetime.now(IST).date()


def usable(day, value):
    try:
        return (
            date.fromisoformat(day) <= today() and math.isfinite(float(value)) and float(value) > 0
        )
    except (ValueError, TypeError):
        return False


def monetary(value):
    return float(Decimal(str(value)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def total_at(positions, quotes, earliest=""):
    """Price a complete position at its latest common publication date."""
    if not positions or len({p["code"] for p in positions}) != len(positions):
        return None
    days = None
    for pos in positions:
        if not math.isfinite(pos["units"]) or pos["units"] <= 0:
            return None
        matching = {
            d for d, v in quotes.get(pos["code"], {}).items() if d >= earliest and usable(d, v)
        }
        days = matching if days is None else days & matching
    if not days:
        return None
    day = max(days)
    result = sum(Decimal(str(p["units"])) * Decimal(str(quotes[p["code"]][day])) for p in positions)
    return day, monetary(result)


def closing_prices(values):
    """One last observed price per calendar month, including the current partial month."""
    entries = {}
    for d, v in sorted(values.items()):
        if usable(d, v):
            entries[d[:7]] = (d, v)
    return list(entries.values())


def parse_nav_history(data, code):
    if str(data["meta"]["scheme_code"]) != code:
        return {}
    values = {}
    for row in data["data"][:280]:
        try:
            d = datetime.strptime(row["date"], "%d-%m-%Y").date().isoformat()
            if usable(d, row["nav"]):
                values[d] = float(row["nav"])
        except (ValueError, TypeError, KeyError):
            continue
    return values


def public_history(symbol):
    """Fetch only historical unit prices, never user names, values or quantities."""
    try:
        if symbol.isdigit():
            response = requests.get("https://api.mfapi.in/mf/" + symbol, timeout=(3, 7))
            response.raise_for_status()
            return parse_nav_history(response.json(), symbol)
        if not re.fullmatch(r"[A-Z0-9.=&_-]{1,28}", symbol) or prices.yf is None:
            return {}
        instrument = prices.yf.Ticker(symbol)
        history = instrument.history(period="1y", interval="1d", auto_adjust=False, timeout=8)
        expected = "INR" if symbol.endswith((".NS", ".BO")) or symbol == FX else "USD"
        if instrument.history_metadata.get("currency") != expected:
            return {}
        data = {}
        for stamp, price in history["Close"].dropna().items():
            day = stamp.date().isoformat()
            if usable(day, price):
                data[day] = float(price)
        return data
    except Exception:
        return {}


def active(records):
    return [
        r
        for r in records
        if r["kind"] == "holding" and r["life"] == "Active" and r["role"] != "Separate trading"
    ]


def fund_key(name):
    return " ".join(
        w
        for w in re.findall(r"[a-z0-9]+", name.lower())
        if w not in {"fund", "plan", "option", "direct", "regular", "growth", "g"}
    )


@st.cache_data(ttl=3600, show_spinner=False)
def growth_index():
    # Build a public-only index. Match the private label locally and only show
    # a NAV for an unambiguous growth option. Never infer the number of units.
    index = {}
    for code, (_, _, title) in prices.amfi_quotes().items():
        words = set(re.findall("[a-z0-9]+", title.lower()))
        if "growth" not in words or "idcw" in words or "dividend" in words:
            continue
        plan = "direct" if "direct" in words else "regular"
        key = (fund_key(title), plan)
        index[key] = code if key not in index else ""
    return index


def clear_quotes():
    prices.amfi_quotes.clear()
    growth_index.clear()
    load_quotes.clear()
    nse_daily_close.clear()


def symbol_for(row):
    code = str(row.get("ticker") or "").strip().upper()
    category = row["asset_type"]
    if category == "cash_usd":
        return FX
    if category in FUNDS:
        if code.isdigit():
            return code
        name = row["asset_name"].lower().split(" - ")[-1]
        words = set(re.findall("[a-z0-9]+", name))
        plans = words & {"direct", "regular"}
        if len(plans) == 1 and words & {"g", "growth"} and not words & {"idcw", "dividend"}:
            return growth_index().get((fund_key(name), plans.pop()), "")
        return ""
    if not code or not re.fullmatch(r"[A-Z0-9.&_-]{1,24}", code):
        return ""
    if category in ("stock", "etf"):
        return code if code.endswith((".NS", ".BO")) else code + ".NS"
    if category in ("global", "us_stock"):
        return code
    return ""


def symbols(records):
    codes = set()
    for item in active(records):
        positions = item["meta"].get("positions", [])
        if positions:
            codes.update(x["code"] for x in positions)
        else:
            symbol = symbol_for(item["row"])
            if symbol:
                codes.add(symbol)
                if item["category"] in ("global", "us_stock"):
                    codes.add(FX)
    return tuple(sorted(codes))


def expected_nse_day(calendar_day):
    day = calendar_day
    if datetime.now(IST).hour < 17:
        day -= timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def parse_nse_close(content, day):
    """Read the dated NSE capital-market close for its standard EQ series."""
    stamp = day.isoformat()
    filename = f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv"
    with ZipFile(io.BytesIO(content)) as archive:
        report = archive.getinfo(filename)
        if report.file_size > 15_000_000:
            raise ValueError("Unexpected exchange report size.")
        with archive.open(report) as entry:
            reader = csv.DictReader(io.TextIOWrapper(entry, encoding="utf-8-sig"))
            required = {"TradDt", "TckrSymb", "SctySrs", "ClsPric"}
            if not required.issubset(reader.fieldnames or []):
                raise ValueError("Unexpected exchange report columns.")
            return {
                row["TckrSymb"]: float(row["ClsPric"])
                for row in reader
                if row["TradDt"] == stamp
                and row["SctySrs"] == "EQ"
                and usable(stamp, row["ClsPric"])
            }


@st.cache_data(ttl=3600, max_entries=4, show_spinner=False)
def nse_daily_close(calendar_day):
    """Fetch the latest published public exchange report, skipping market holidays."""
    start = expected_nse_day(calendar_day)
    for offset in range(7):
        day = start - timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        filename = f"BhavCopy_NSE_CM_0_0_0_{day:%Y%m%d}_F_0000.csv.zip"
        try:
            response = requests.get(
                "https://archives.nseindia.com/content/cm/" + filename, timeout=(4, 10)
            )
            if response.status_code == 404:
                continue
            response.raise_for_status()
            prices_by_symbol = parse_nse_close(response.content, day)
            if prices_by_symbol:
                return day.isoformat(), prices_by_symbol
        except (requests.RequestException, ValueError, KeyError, OSError, BadZipFile):
            break
    return "", {}


@st.cache_data(ttl=3600, max_entries=16, show_spinner=False)
def load_quotes(codes, calendar_day):
    """Cache only public quotes. A new IST day invalidates the previous cache immediately."""
    if not codes:
        return {}, {}, None
    with ThreadPoolExecutor(max_workers=5) as pool:
        tasks = {code: pool.submit(public_history, code) for code in codes}
        published = prices.amfi_quotes() if any(c.isdigit() for c in codes) else {}
        data = {code: f.result() for code, f in tasks.items()}
    exchange_day, exchange_prices = "", {}
    nse_codes = [code for code in codes if code.endswith(".NS")]
    expected = expected_nse_day(calendar_day).isoformat()
    if any(max(data[code], default="") < expected for code in nse_codes):
        exchange_day, exchange_prices = nse_daily_close(calendar_day)
    for code in nse_codes:
        symbol = code.removesuffix(".NS")
        if symbol in exchange_prices:
            data[code][exchange_day] = exchange_prices[symbol]
    sources = {}
    for code, series in data.items():
        if code in published:
            day, nav, _ = published[code]
            if usable(day, nav):
                series[day] = nav
        if not series:
            continue
        if code.isdigit():
            sources[code] = (
                "AMFI" if code in published and max(series) == published[code][0] else "MFAPI"
            )
        elif (
            code in nse_codes
            and code.removesuffix(".NS") in exchange_prices
            and max(series) == exchange_day
        ):
            sources[code] = "NSE published close"
        else:
            sources[code] = "Yahoo Finance"
    return data, sources, datetime.now(IST).strftime("%d %b %Y · %H:%M IST")


def valuation(records, data, sources):
    """Overlay quotes on the existing holdings exactly once, keeping fallback marks explicit."""
    rows, legs = [], []
    for item in active(records):
        raw, meta = item["row"], item["meta"]
        positions = meta.get("positions", [])
        symbol = "" if positions else symbol_for(raw)
        result, status, source = None, "Statement required", "Ledger"
        unit_price = None
        accrued = records_model.nsc_mark(item, today())
        if accrued:
            result = accrued["asof"], accrued["value"]
            source = "NSC estimated accrual"
        elif positions and ("Source changed" in item.get("review", "") or raw["quantity"] != 1):
            status = "Check changed holding"
        elif positions:
            earliest = max(meta["units_asof"], item.get("asof", ""))
            result = total_at(positions, data, earliest)
            status = "No matching NAVs · stored value"
            # A confirmed, dated mark remains visible if a price provider is offline.
            if not result and meta.get("saved_navs") and meta.get("nav_date", "") >= earliest:
                saved = {k: {meta["nav_date"]: v} for k, v in meta["saved_navs"].items()}
                result = total_at(positions, saved, earliest)
                if result:
                    data_for_legs = saved
                    source = "Saved NAVs"
            else:
                data_for_legs = data
            if result:
                day = result[0]
                source = (
                    source
                    if source == "Saved NAVs"
                    else " / ".join(
                        sorted(
                            set(
                                sources.get(x["code"], "NAV")
                                if max(data[x["code"]]) == day
                                else "MFAPI history"
                                for x in positions
                            )
                        )
                    )
                )
                for pos in positions:
                    nav = data_for_legs[pos["code"]][day]
                    legs.append(
                        {
                            "ID": item["id"],
                            "Holding": item["name"],
                            "Plan": pos["label"],
                            "Code": pos["code"],
                            "Units": pos["units"],
                            "Units as of": meta["units_asof"],
                            "NAV date": day,
                            "NAV": nav,
                            "Value (₹)": monetary(Decimal(str(pos["units"])) * Decimal(str(nav))),
                            "Monthly SIP (₹)": meta.get("current_sip", 0)
                            if meta.get("sip_code") == pos["code"]
                            else 0,
                        }
                    )
                if len(positions) == 1:
                    unit_price = data_for_legs[positions[0]["code"]][day]
        elif symbol:
            status = "Quote unavailable"
            series = {
                d: v
                for d, v in data.get(symbol, {}).items()
                if usable(d, v) and d >= item.get("asof", "")
            }
            if series:
                day = max(series)
                unit_price = series[day]
                source = sources[symbol]
                if item["category"] in FUNDS and (
                    not raw.get("ticker")
                    or (raw["quantity"] == 1 and raw.get("manual_price") is not None)
                ):
                    status = "NAV only · confirm units"
                elif item["category"] in ("global", "us_stock"):
                    fx = data.get(FX, {})
                    status = "FX unavailable"
                    common = {d for d in series if d in fx and usable(d, fx[d])}
                    if common:
                        day = max(common)
                        unit_price = series[day] * fx[day]
                        result = day, monetary(unit_price * raw["quantity"])
                        source += " · USD/INR"
                    else:
                        unit_price = None
                elif usable(day, unit_price):
                    result = day, monetary(unit_price * raw["quantity"])
        if result:
            day, estimate = result
            status = (
                "Estimated"
                if (today() - date.fromisoformat(day)).days <= 4
                else "Stale · estimated"
            )
        else:
            estimate = item["value"]
            if unit_price is None:
                source = "Ledger"
            day = day if unit_price is not None else ""
            if not day and symbol:
                status += " · stored value"
        if source == "Saved NAVs":
            status = "Feed unavailable · saved NAVs"
        rows.append(
            {
                "Asset": item["name"],
                "Price date": day,
                "Source": source,
                "Price / NAV (₹)": unit_price,
                "Stored (₹)": item["value"],
                "Used (₹)": estimate,
                "Status": status,
            }
        )
    return rows, legs


def projection_market_sources(records, base, ids):
    """Refresh linked starting values using the same quote overlay as Portfolio."""
    result = {ref: dict(source) for ref, source in base.items()}
    linked = [
        r
        for r in active(records)
        if r["id"] in ids
        and r["id"] in result
        and result[r["id"]]["valid"]
        and result[r["id"]].get("included", True)
        and not result[r["id"]]["changed"]
    ]
    if not linked:
        return result
    data, sources, _ = load_quotes(symbols(linked), today())
    marks, _ = valuation(linked, data, sources)
    for item, mark in zip(linked, marks):
        target = result[item["id"]]
        if (
            mark["Price date"]
            and mark["Price date"] >= target["asof"]
            and (
                "stored_value" not in target or mark["Status"] in ("Estimated", "Stale · estimated")
            )
        ):
            target.update(
                value=mark["Used (₹)"],
                asof=mark["Price date"],
                source=mark["Source"],
                status=mark["Status"],
            )
        else:
            target["status"] = "Feed unavailable · stored valuation"
    return result


def projection_nav_sources(records, base, ids):
    """Keep the NAV-specific entry point for existing callers."""
    return projection_market_sources(records, base, ids)
