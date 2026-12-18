"""Shared SQLite/libSQL read model. Append-only revisions, no ledger mutations."""

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import math
import db
import vault_engine as engine
import xirr

STATUS = ("Pending Verification", "User Reported", "Estimated", "Verified", "Projected")
LIFE = ("Active", "Archived", "Redeemed", "Closed")
ROLES = (
    "Other",
    "Emergency",
    "Cash",
    "Home",
    "Mid-Cap",
    "Fixed",
    "Chit receivable",
    "EPF",
    "Separate trading",
)
SCHEMA = """CREATE TABLE IF NOT EXISTS vault_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, ref TEXT NOT NULL,
    revision INTEGER NOT NULL, stamp TEXT NOT NULL, actor TEXT NOT NULL,
    body TEXT NOT NULL, UNIQUE(kind,ref,revision))"""
TABLES = {"holding": "holdings", "liability": "liabilities"}
FIELDS = {
    "holding": (
        "asset_name",
        "quantity",
        "manual_price",
        "buy_date",
        "maturity_date",
        "maturity_provenance",
    ),
    "liability": ("outstanding", "emi", "rate_pct", "tenure_months", "start_date"),
}


def snapshot():
    tables = {r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='table'")}
    names = ("holdings", "liabilities", "transactions", "vault_revisions", "networth_history")
    sql = [
        "SELECT * FROM " + name + (" ORDER BY id" if name == "vault_revisions" else "")
        if name in tables
        else "SELECT 1 WHERE 0"
        for name in names
    ]
    if db.backend_name() == "turso":
        sets = db._TURSO_CLIENT.batch(sql)
        return [[dict(zip(res.columns, row)) for row in res.rows] for res in sets]
    return [db.query(s) for s in sql]


def latest(history):
    return {
        (r["kind"], r["ref"]): dict(json.loads(r["body"]), revision=r["revision"]) for r in history
    }


def revision_statements(kind, ref, data, actor, revision=0, original=None, changes=None):
    if db.turso_error():
        raise ValueError("Shared storage is unavailable.")
    ref = str(ref).strip()
    if not ref or len(ref) > 80:
        raise ValueError("Use a name of 1 to 80 characters.")
    changes = changes or {}
    body = dict(data)
    body.pop("revision", None)
    statements = [(SCHEMA, ())]
    if kind in FIELDS:
        if not original or set(changes) - set(FIELDS[kind]) or str(original["id"]) != ref:
            raise ValueError("Check source record.")
        if body["life"] not in LIFE or body["status"] not in STATUS[:-1]:
            raise ValueError("Invalid reconciliation.")
        if body["status"] == "Verified" and (
            not body.get("notes", "").strip()
            or not body.get("asof")
            or date.fromisoformat(body["asof"]) > date.today()
        ):
            raise ValueError("Verified entries require dated evidence.")
        if any(
            isinstance(v, (float, int)) and (v < 0 or not math.isfinite(v))
            for v in changes.values()
        ):
            raise ValueError("Check amount.")
        if kind == "holding" and "maturity_date" in changes:
            changes = {
                **changes,
                "maturity_provenance": body["status"] if changes["maturity_date"] else None,
            }
        body["before"] = {k: original[k] for k in changes}
        body["after"] = changes
        body["source"] = fingerprint({**original, **changes})
        # A stale edit fails the NOT NULL constraint atomically, even across sessions.
        if not all(k.isidentifier() for k in original):
            raise ValueError("Unrecognized ledger column.")
        where = " AND ".join(f'"{k}" IS ?' for k in original)
        check = f"SELECT 1 FROM {TABLES[kind]} WHERE {where}"
        args = [v for k, v in original.items()]
    elif kind in ("scenario", "history", "checkin"):
        check, args = "SELECT 1", []
    else:
        raise ValueError("Unknown revision type.")
    statements.append(
        (
            f"""INSERT INTO vault_revisions(kind,ref,revision,stamp,actor,body)
        VALUES(?,?,?, ?,?,CASE WHEN EXISTS({check}) THEN ? END)""",
            [
                kind,
                ref,
                revision + 1,
                datetime.now(timezone.utc).isoformat(),
                actor,
                *args,
                json.dumps(body, allow_nan=False),
            ],
        )
    )
    if changes:
        clause = ", ".join(f"{k}=?" for k in changes)
        statements.append(
            (f"UPDATE {TABLES[kind]} SET {clause} WHERE id=?", [*changes.values(), ref])
        )
    return statements


def save(kind, ref, data, actor, revision=0, original=None, changes=None):
    db._atomic_batch(revision_statements(kind, ref, data, actor, revision, original, changes))


def fingerprint(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, default=str).encode()).hexdigest()


def role_for(r):
    if r["asset_type"] == "epf":
        return "EPF"
    name = r["asset_name"].lower().replace("-", "").replace(" ", "")
    if "midcap" in name and r["asset_type"] in ("mf", "mutual_fund", "manual"):
        return "Mid-Cap"
    if "nsc" in name or r["asset_type"] in ("fd", "post_office"):
        return "Fixed"
    if "chit" in name:
        return "Chit receivable"
    if "emergency" in r["sleeve"].lower():
        return "Emergency"
    if "leverag" in name or "futures" in name:
        return "Separate trading"
    return "Other"


def exited(tx):
    sales = [t for t in tx if t["kind"] in ("SELL", "MATURITY")]
    purchases = [t for t in tx if t["kind"] in db.TRANSACTION_OUTFLOW_KINDS]
    if not sales:
        return False
    if any(t["kind"] == "MATURITY" for t in sales) and not purchases:
        return True
    if purchases and sales and all(t.get("date") for t in purchases + sales):
        if max(t["date"] for t in sales) < max(t["date"] for t in purchases):
            return False
    if not purchases or not all(t.get("units") for t in purchases + sales):
        return False
    return sum(t["units"] for t in sales) >= sum(t["units"] for t in purchases) - 1e-8


def inventory(holdings, loans, transactions, revisions):
    tx = defaultdict(list)
    for t in transactions:
        tx[t.get("holding_id")].append(t)

    def identity(r):
        return (r.get("ticker") or r.get("asset_name") or r.get("name") or "").strip().lower()

    duplicates = Counter(identity(r) for r in holdings + loans)
    records = []
    for kind, rows in (("holding", holdings), ("liability", loans)):
        for r in rows:
            asset = kind == "holding"
            meta = revisions.get((kind, str(r["id"])), {})
            status = meta.get("status", STATUS[0])
            life = meta.get("life", LIFE[0])
            reasons = []
            if meta and fingerprint(r) != meta.get("source"):
                reasons.append("Source changed")
                status = STATUS[0]
            if duplicates[identity(r)] > 1:
                reasons.append("Possible duplicate")
            if asset:
                value = next(
                    (
                        r[k]
                        for k in ("manual_price", "last_price", "buy_price")
                        if r.get(k) is not None
                    ),
                    0,
                )
                value *= r["quantity"]
                if r.get("manual_price") is None and not r.get("last_price"):
                    reasons.append("Cost only")
                    status = STATUS[0]
                if r.get("maturity_date") and r["maturity_date"] <= date.today().isoformat():
                    reasons.append("Maturity reached")
                if r["quantity"] <= 0 or exited(tx[r["id"]]):
                    life = "Closed"
                    reasons.append("No open units")
                if not tx[r["id"]] or all(t["kind"] == "OPENING_BASELINE" for t in tx[r["id"]]):
                    reasons.append("No purchase history")
                role = meta.get("role", role_for(r))
            else:
                value = r["outstanding"]
                if value <= 0:
                    life = "Closed"
                role = meta.get("role", "Loan")
                if any(r.get(k) is None for k in ("rate_pct", "emi", "tenure_months")):
                    reasons.append("Incomplete terms")
            if not meta.get("asof"):
                reasons.append("Check valuation date")
            elif (date.today() - date.fromisoformat(meta["asof"])).days > 90:
                reasons.append("Older than 90 days")
            records.append(
                dict(
                    id=r["id"],
                    kind=kind,
                    name=r["asset_name" if asset else "name"],
                    category=r.get("asset_type", "Loan"),
                    value=value,
                    role=role,
                    life=life,
                    status=status,
                    asof=meta.get("asof", ""),
                    review=" · ".join(reasons),
                    row=r,
                    meta=meta,
                )
            )
    return records


def totals(records, verified=True):
    buckets = defaultdict(float)
    for r in records:
        if r["life"] != "Active" or r["role"] == "Separate trading":
            continue
        if verified and r["status"] != "Verified":
            continue
        buckets[r["role"]] += r["value"]
    buckets["assets"] = sum(buckets[k] for k in ROLES[:-1])
    buckets["net"] = buckets["assets"] - buckets["Loan"] - buckets["Personal loan"]
    return dict(buckets)


def nsc_mark(item, asof=None):
    """Daily estimate only for dated, reconciled NSC terms. No redemptions are inferred."""
    meta = item.get("meta", {})
    rate = meta.get("accrual_rate_pct")
    if (
        item.get("kind") != "holding"
        or item.get("role") != "Fixed"
        or item.get("life") != "Active"
        or meta.get("product") != "NSC"
        or rate is None
        or "Source changed" in item.get("review", "")
    ):
        return None
    raw = item["row"]
    asof = asof or datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    try:
        issue = date.fromisoformat(raw["buy_date"])
        maturity = date.fromisoformat(raw["maturity_date"])
        principal = raw["buy_price"] * raw["quantity"]
        value = engine.nsc_accrued(principal, issue, maturity, asof, rate)
    except (ValueError, TypeError, KeyError):
        return None
    if asof >= maturity and meta.get("maturity_amount"):
        value = float(meta["maturity_amount"])
    return dict(
        value=value,
        asof=min(asof, maturity).isoformat(),
        principal=principal,
        issue=issue.isoformat(),
        maturity=maturity.isoformat(),
        rate=rate,
    )


def projection_inputs(records):
    """Resolve links against the live ledger without counting the rows as extra assets."""
    result = totals(records)
    result["epf_sources"] = {
        r["id"]: dict(
            value=r["value"],
            asof=r["asof"],
            verified=r["status"] == "Verified",
            active=r["life"] == "Active" and r["role"] == "EPF",
            changed="Source changed" in r["review"],
        )
        for r in records
        if r["kind"] == "holding" and r.get("category") == "epf"
    }
    result["mid_nav_sources"] = {}
    for r in records:
        if r["kind"] != "holding" or r["role"] != "Mid-Cap":
            continue
        meta = r["meta"]
        positions = meta.get("positions", [])
        valid = bool(
            positions and meta.get("units_asof") and r.get("asof") and r["row"].get("quantity") == 1
        )
        if valid:
            valid = len({pos["code"] for pos in positions}) == len(positions) and all(
                isinstance(pos["units"], (float, int))
                and math.isfinite(pos["units"])
                and pos["units"] > 0
                for pos in positions
            )
        result["mid_nav_sources"][r["id"]] = dict(
            value=r["value"],
            asof=r["asof"],
            units_asof=meta.get("units_asof", ""),
            active=r["life"] == "Active",
            valid=valid,
            changed="Source changed" in r["review"],
            source="Saved NAV valuation",
            status="Saved valuation",
        )
    result["fund_sources"] = {
        r["id"]: dict(
            value=r["value"],
            included=r["life"] == "Active" and r["role"] == "Other" and r["status"] == "Verified",
        )
        for r in records
        if r["kind"] == "holding" and r.get("category") in ("mf", "mutual_fund")
    }
    result["equity_sources"] = {
        r["id"]: dict(
            label=r["name"],
            value=r["value"],
            stored_value=r["value"],
            asof=r["asof"],
            active=r["life"] == "Active" and r["role"] == "Other",
            valid=bool(r["row"].get("ticker") and r["asof"] and r["row"]["quantity"] > 0),
            changed="Source changed" in r["review"],
            included=r["life"] == "Active" and r["role"] == "Other" and r["status"] == "Verified",
            source="Ledger",
            status="Saved valuation",
        )
        for r in records
        if r["kind"] == "holding" and r.get("category") in ("stock", "etf", "global", "us_stock")
    }
    result["fixed_sources"] = {
        r["id"]: dict(
            value=r["value"],
            life=r["life"],
            role=r["role"],
            changed="Source changed" in r["review"],
            verified=r["status"] == "Verified",
            date=r["row"].get("maturity_date"),
            amount=r["meta"].get("maturity_amount"),
            pledged=bool(r["meta"].get("pledged_to")),
        )
        for r in records
        if r["kind"] == "holding"
    }
    for r in records:
        accrued = nsc_mark(r)
        if accrued:
            result["fixed_sources"][r["id"]].update(value=accrued["value"], accrual=accrued)
    return result


def historical_return(flows, terminal_date, terminal_value):
    end = date.fromisoformat(terminal_date)
    dated = [(date.fromisoformat(f["date"]), float(f["amount"])) for f in flows]
    if (
        not dated
        or end > date.today()
        or any(t > end or not math.isfinite(a) or not a for t, a in dated)
    ):
        raise ValueError("Check dated cash flows and valuation.")
    if not any(a < 0 for _, a in dated):
        raise ValueError("Include the original investment as a negative flow.")
    rate, roots = xirr.xirr_detailed(dated + [(end, terminal_value)])
    if isinstance(rate, (int, float)):
        # Legacy solver discounts with 365.25 days. Preserve its roots while
        # converting the annualized result to the 365-day XIRR convention.
        rate = (1 + rate) ** (365 / xirr._DAYS_PER_YEAR) - 1
    return rate, roots
