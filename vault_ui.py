"""Authenticated family workspace, sharing the Vault's original storage and theme."""

from copy import deepcopy
from datetime import date
from html import escape
import json
import math
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import db
import vault_design as design
import vault_agent as agent
import vault_telegram as telegram
import vault_engine as e
import vault_records as rec
import vault_market as market
import vault_tools as tools
import returns

PAGES = (
    "Command Centre",
    "Current Assets and Net Worth",
    "Monthly Salary Planner",
    "Investment Playground",
    "Portfolio Analytics",
    "Debt Elimination",
    "Dream Home 2030",
    "Emergency Fund",
    "Fixed-Income Maturity Tracker",
    "Financial Timeline",
    "Long-Term Wealth and FIRE",
    "Scenario Comparison",
    "Financial Reports and Audit History",
    "EPF & Retirement",
    "Vault Intelligence",
)
COLORS = design.COLORS
PROFILE = Path(__file__).parent / ".streamlit" / "vault-plan.json"


def money(n):
    if n is None or not math.isfinite(n):
        return "Unknown"
    a = abs(n)
    sign = "−" if n < 0 else ""
    if a >= 1e7:
        return f"{sign}₹{a / 1e7:,.2f} Cr"
    if a >= 1e5:
        return f"{sign}₹{a / 1e5:,.2f} L"
    return f"{sign}₹{a:,.2f}"


def metrics(items):
    for col, (name, value) in zip(st.columns(len(items)), items):
        col.metric(name, value if isinstance(value, str) else money(value))


def frame(rows, height=None):
    df = pd.DataFrame(rows)
    if df.empty:
        st.caption("No records in this view.")
    else:
        st.dataframe(
            df, hide_index=True, use_container_width=True, **({"height": height} if height else {})
        )


def chart(fig, height=330):
    fig.update_xaxes(gridcolor="#22344b", zerolinecolor="#455c77", automargin=True)
    fig.update_yaxes(gridcolor="#283950", zerolinecolor="#455c77", automargin=True)
    fig.update_layout(
        colorway=COLORS,
        margin=dict(l=16, r=24, t=28, b=18),
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
        legend=dict(orientation="h", y=-0.18),
        font=dict(size=12, color="#c2d2e8"),
        hoverlabel=dict(bgcolor="#192a43", font_color="#f1f8ff", bordercolor="#43637f"),
    )
    st.plotly_chart(fig, use_container_width=True, theme=None, config={"displayModeBar": False})


def lines(rows, fields):
    fig = go.Figure()
    for k, name in fields.items():
        fig.add_scatter(
            x=[r["month"] for r in rows],
            y=[r[k] for r in rows],
            name=name,
            mode="lines",
            line=dict(width=2.5),
            hovertemplate="₹%{y:,.2f}",
        )
    fig.update_yaxes(gridcolor="#283345", tickprefix="₹")
    chart(fig)


def progress(title, value, target):
    st.caption(f"{title}   ·   {money(value)} of {money(target)}")
    st.progress(max(0.0, min(1.0, value / target if target else 0.0)))


def key(k):
    return f"v2_{st.session_state.get('generation', 0)}_{k}"


def number(p, field, title, minimum=0.0, maximum=None, step=1000.0, container=st, prefix=""):
    p[field] = container.number_input(
        title,
        value=float(p[field]),
        min_value=minimum,
        max_value=maximum,
        step=step,
        key=key(prefix + field),
    )


def when(p, field, title, container=st, prefix="", optional=False):
    val = p.get(field)
    d = container.date_input(
        title,
        value=date.fromisoformat(val[:7] + "-01") if val else None,
        min_value=date(1900, 1, 1),
        max_value=date(2150, 12, 31),
        key=key(prefix + field),
        format="DD/MM/YYYY",
    )
    if d or optional:
        p[field] = d.isoformat()[:7] if d else ""


def toggle(p, k, title, prefix=""):
    p[k] = st.checkbox(title, value=p[k], key=key(prefix + k))


def grid(p, names, cols=3, prefix=""):
    containers = st.columns(cols)
    for i, (k, title) in enumerate(names.items()):
        number(p, k, title, container=containers[i % cols], prefix=prefix)


def rates(p, fields):
    for c, (k, name) in zip(st.columns(len(fields)), fields.items()):
        number(p, k, name, -99.0, 100.0, 0.25, c)


def editor(k, initial, dynamic=False, **kwargs):
    # Keep an immutable widget baseline. Reusing a previous edited table as input
    # otherwise makes Streamlit discard alternate edits on successive reruns.
    base = st.session_state.setdefault("tables", {}).setdefault(k, initial)
    df = pd.DataFrame(base)
    for name in ("month", "item", "date"):
        if name in df:
            df[name] = df[name].astype("string")
    return st.data_editor(
        df,
        key=key(k),
        hide_index=True,
        use_container_width=True,
        num_rows="dynamic" if dynamic else "fixed",
        **kwargs,
    ).to_dict("records")


def clean_records(records):
    return [{k: v for k, v in r.items() if k not in ("row", "meta")} for r in records]


def save(kind, ref, body, rev, **kwargs):
    try:
        rec.save(kind, ref, body, st.session_state.get("user", "Household"), rev, **kwargs)
    except Exception:
        st.error("Could not save. Reload to check for a newer revision or storage issue.")
        return
    st.session_state["saved_message"] = "Private revision saved."
    st.rerun()


def switch(p):
    st.session_state["family_plan"] = deepcopy(p)
    st.session_state["generation"] = st.session_state.get("generation", 0) + 1
    st.session_state["tables"] = {}
    st.rerun()


def new_plan(records, saved_epf=None):
    p = e.defaults()
    if PROFILE.is_file():
        p.update(json.loads(PROFILE.read_text()))
    else:
        p["reported"] = False
    if saved_epf:
        p["epf"] = deepcopy(saved_epf)
    linked = [
        item["id"]
        for item in records
        if item["kind"] == "holding"
        and item["role"] == "Fixed"
        and item["meta"].get("maturity_amount")
    ]
    if linked:
        p["fixed_ids"] = linked
    p["loans"] = []
    for item in records:
        if (
            item["kind"] != "liability"
            or item["life"] != "Active"
            or item["role"] == "Personal loan"
        ):
            continue
        r = item["row"]
        p["loans"].append(
            dict(
                name=r["name"],
                balance=r["outstanding"],
                rate=r["rate_pct"] or 0.0,
                emi=r["emi"] or 0.0,
                term=r["tenure_months"] or 1,
                extra=0.0,
                fee=0.0,
                lock=0,
                allow_close=False,
                include=False,
                source_id=r["id"],
                changes={},
            )
        )
    return p


def rupees(amount):
    whole, cents = f"{abs(amount):.2f}".split(".")
    groups = [whole[-3:]]
    left = whole[:-3]
    while left:
        groups.insert(0, left[-2:])
        left = left[:-2]
    return ("−" if amount < 0 else "") + "₹" + ",".join(groups) + "." + cents


# Streamlit exposed fragments under an experimental name before 1.37.
fragment = getattr(st, "fragment", None) or st.experimental_fragment


@fragment(run_every="1h")
def market_panel(records, total, page):
    if not st.session_state.get("vault_v2_authed"):
        return
    active = market.active(records)
    if not active:
        return
    st.markdown("#### Latest market values")
    if st.button("Refresh prices", key="refresh_market"):
        market.clear_quotes()
        st.rerun()
    with st.spinner("Checking published prices…"):
        codes = market.symbols(records)
        if not codes and not any(rec.nsc_mark(item, market.today()) for item in active):
            st.caption("No market prices linked. Stored balances are shown above.")
            return
        data, sources, checked = market.load_quotes(codes, market.today())
        marks, legs = market.valuation(records, data, sources)
    count = sum(m["Status"] == "Estimated" for m in marks)
    assets = sum(m["Used (₹)"] for m in marks)
    metrics(
        [
            ("Estimated assets", assets),
            ("Estimated net", assets - total["Loan"] - total["Personal loan"]),
            ("Recent prices applied", f"{count} of {len(marks)}"),
        ]
    )
    st.caption(
        f"Checked {checked or market.today().isoformat()} · Refreshes hourly while this view is open. Linked NAV and NSC accrual estimates also feed relevant household projections. Recorded ledger marks remain dated."
    )
    if any(
        m["Status"].startswith(
            (
                "Stale",
                "Quote unavailable",
                "FX unavailable",
                "No matching",
                "Feed unavailable",
                "Check changed",
            )
        )
        for m in marks
    ):
        st.warning("Some prices are older or unavailable. Check the dates and sources below.")
    if page == 0:
        st.caption("See Portfolio Analytics for holdings, fund units, pricing sources and returns.")
        return
    for item, mark in zip(active, marks):
        meta = item["meta"]
        if not meta.get("positions"):
            continue
        st.markdown("**" + item["name"] + "**")
        st.metric("Fund value", rupees(mark["Used (₹)"]))
        st.caption(
            f"{mark['Source']} · NAV {mark['Price date'] or 'unavailable'} · Units as of {meta['units_asof']} · {mark['Status']}"
        )
        for leg in legs:
            if leg["ID"] != item["id"]:
                continue
            st.write(
                f"{leg['Plan']} · {leg['Units']:,.3f} units × ₹{leg['NAV']:.4f} = {rupees(leg['Value (₹)'])}"
            )
        if meta.get("current_sip"):
            target = next(x["label"] for x in meta["positions"] if x["code"] == meta["sip_code"])
            st.caption(
                f"{target} SIP · {rupees(meta['current_sip'])} monthly. Update statement units after allotment. Scheduled debits do not add units."
            )
    with st.expander("Prices, sources and monthly history", expanded=page == 4):
        frame(marks)
        st.caption(
            "NAV only means the unit balance needs confirmation. Statement balances include deposits and retirement accounts. A stale price is over four calendar days old."
        )
        options = [code for code in codes if data.get(code)]
        if not options:
            st.caption("Price history is temporarily unavailable.")
            return
        labels = {x["Code"]: x["Holding"] + " · " + x["Plan"] for x in legs}
        for item in active:
            if not item["meta"].get("positions"):
                labels.setdefault(market.symbol_for(item["row"]), item["name"])
        code = st.selectbox(
            "Price history",
            options,
            format_func=lambda c: f"{labels.get(c, c)} · {c}",
            key="market_history",
        )
        interval = st.radio(
            "Frequency", ["Monthly", "Daily"], horizontal=True, key="market_interval"
        )
        values = data[code]
        series = market.closing_prices(values) if interval == "Monthly" else sorted(values.items())
        currency = (
            "₹ per USD"
            if code == market.FX
            else ("₹" if code.isdigit() or code.endswith((".NS", ".BO")) else "USD")
        )
        st.caption(
            "Last available price in each period, including the current partial month. Historical unit prices exclude contributions and redemptions. Fund history from MFAPI, latest NAV from AMFI when available. Listed prices from Yahoo Finance and published NSE closing reports. FX from Yahoo Finance."
        )
        frame(
            [{"Price date": d, f"Unit price ({currency})": v} for d, v in reversed(series)],
            height=245,
        )


def fund_fields(item, extra):
    """Collect dated statement balances without posting purchases or changing cost."""
    meta, row = item["meta"], item["row"]
    positions = deepcopy(meta.get("positions", []))
    if not positions:
        suggestion = market.symbol_for(row)
        if not suggestion:
            return True
        positions = [
            dict(
                code=suggestion,
                label="Direct Growth" if "direct" in item["name"].lower() else "Regular Growth",
                units=None,
            )
        ]
    st.markdown("**Fund statement**")
    st.caption(
        "Confirm the scheme code and enter the full unit balance after each allotment. The ledger holds one combined value. This form does not post a transaction."
    )
    for pos in positions:
        pos["units"] = st.number_input(
            f"{pos['label']} units · AMFI {pos['code']}",
            min_value=0.0,
            value=pos["units"],
            format="%.6f",
            step=0.001,
        )
    reported = st.date_input(
        "Statement units as of",
        date.fromisoformat(meta["units_asof"]) if meta.get("units_asof") else None,
        min_value=date(1900, 1, 1),
        max_value=market.today(),
    )
    code = st.selectbox(
        "Monthly SIP plan",
        [x["code"] for x in positions],
        index=next((i for i, x in enumerate(positions) if x["code"] == meta.get("sip_code")), 0),
        format_func=lambda c: next(x["label"] for x in positions if x["code"] == c),
    )
    sip = st.number_input(
        "Current monthly SIP (₹)",
        min_value=0.0,
        value=float(meta.get("current_sip", 0)),
        step=500.0,
    )
    if (
        not reported
        and not sip
        and not meta.get("positions")
        and all(x["units"] is None for x in positions)
    ):
        return True
    if not reported or not all(x["units"] and x["units"] > 0 for x in positions):
        return False
    extra.update(
        positions=positions, units_asof=reported.isoformat(), current_sip=sip, sip_code=code
    )
    if positions == meta.get("positions") and extra["units_asof"] == meta.get("units_asof"):
        extra.update(
            {
                k: meta[k]
                for k in ("saved_navs", "nav_date", "reported_value", "reported_date")
                if k in meta
            }
        )
    return True


def review(records, tx, revisions, p):
    st.markdown("#### Reconcile the household ledger")
    st.caption(
        "Stored prices and quantities. Review cash, land, EPF, gold, equity, funds and chit receivables. Use the new record form below for missing assets or loans. Trading positions can be excluded."
    )
    frame(clean_records(records))
    missing = []
    for title, terms in (
        ("Land / property", ("land", "plot", "property", "real estate")),
        ("Chit receivables", ("chit",)),
        ("Bank balances", ("savings account", "bank balance", "bank deposit")),
        ("Retirement", ("epf", "nps", "pension")),
        ("Gold", ("gold",)),
    ):
        if not any(
            term in (r["category"] + " " + r["name"]).lower()
            for r in records
            if r["life"] == "Active" and r["kind"] == "holding"
            for term in terms
        ):
            missing.append(title)
    if missing:
        st.caption(
            "No clearly labelled active record found · "
            + " · ".join(missing)
            + ". Confirm against statements before adding anything."
        )
    if tx and all(t["kind"] == "OPENING_BASELINE" for t in tx):
        st.info(
            "Only opening snapshots are present. Purchases, redemptions and actual historical returns remain unverified."
        )
    if not records:
        return
    ix = st.selectbox(
        "Record",
        range(len(records)),
        format_func=lambda i: f"{records[i]['name']} · {records[i]['kind']} {records[i]['id']}",
    )
    item = records[ix]
    r, meta = item["row"], item["meta"]
    kind = item["kind"]
    asset = kind == "holding"
    if item["role"] == "Mid-Cap" and not meta.get("positions"):
        st.info(
            f"User Reported · {p['mid_date']} · {money(p['mid'])} · Direct {p['direct']:,.3f} + Regular {p['regular']:,.3f} units. Estimated cost {money(p['mid_cost'])}. Check both plans before correcting a combined record."
        )
    st.caption(
        "Confirming changes updates this ledger record. Archiving preserves its history and excludes it from current totals."
    )
    with st.form(f"review_{kind}_{r['id']}_{meta.get('revision', 0)}_{rec.fingerprint(r)}"):
        life = st.selectbox("Lifecycle", rec.LIFE, index=rec.LIFE.index(item["life"]))
        status = st.selectbox("Evidence", rec.STATUS[:-1], index=rec.STATUS.index(item["status"]))
        roles = rec.ROLES if asset else ("Loan", "Personal loan")
        role = st.selectbox("Household treatment", roles, index=roles.index(item["role"]))
        asof = st.date_input(
            "Balance verified or reported on",
            date.fromisoformat(item["asof"]) if item["asof"] else None,
            min_value=date(1900, 1, 1),
            max_value=date.today(),
        )
        fields = {}
        descriptions = {
            "quantity": "Units",
            "manual_price": "Manual unit price in INR",
            "buy_date": "Original date",
            "maturity_date": "Maturity",
            "emi": "Monthly EMI",
            "outstanding": "Principal outstanding",
            "rate_pct": "Annual rate (%)",
            "tenure_months": "Remaining months",
            "start_date": "Start",
        }
        aggregate = (
            asset
            and item["category"] in market.FUNDS
            and r["quantity"] == 1
            and (meta.get("positions") or not r.get("ticker"))
        )
        if item["category"] == "epf":
            descriptions["manual_price"] = "Full passbook balance (₹)"
        if aggregate:
            descriptions["manual_price"] = "Stored combined value (₹)"
        for field in rec.FIELDS[kind]:
            if field in ("asset_name", "maturity_provenance") or (
                (aggregate or item["category"] == "epf") and field == "quantity"
            ):
                continue
            value = r.get(field)
            if "date" in field:
                parsed = pd.to_datetime(value, errors="coerce")
                selected = st.date_input(
                    descriptions[field],
                    None if pd.isna(parsed) else parsed.date(),
                    min_value=date(1900, 1, 1),
                    max_value=date(2150, 12, 31),
                )
                value = selected.isoformat() if selected else None
            elif field == "tenure_months":
                value = st.number_input(
                    descriptions[field], min_value=1, value=int(value) if value else None
                )
            else:
                value = st.number_input(
                    descriptions[field],
                    min_value=0.0,
                    value=float(value) if value is not None else None,
                    format="%.5f",
                )
            if value != r[field]:
                fields[field] = value
        extra = {k: meta[k] for k in ("broker_snapshot",) if k in meta}
        if "passbook" in meta and not fields and asof and asof.isoformat() == item["asof"]:
            extra["passbook"] = meta["passbook"]
        fund_ok = not aggregate or fund_fields(item, extra)
        if asset:
            for k, title in (
                ("product", "Product / scheme"),
                ("rate", "Contract rate (%)"),
                ("frequency", "Compounding frequency"),
                ("tax", "Tax treatment"),
                ("lien", "Lien / release conditions"),
                ("liquidity", "Liquidity and risks"),
            ):
                extra[k] = st.text_input(
                    title, meta.get(k, ""), disabled=bool(k == "lien" and meta.get("pledged_to"))
                )
        if asset and "maturity_amount" in meta:
            extra["maturity_amount"] = st.number_input(
                "Expected gross maturity (₹)",
                min_value=0.01,
                value=float(meta["maturity_amount"]),
                format="%.2f",
            )
            for k in ("certificate_holder", "pledged_to"):
                if k in meta:
                    extra[k] = meta[k]
            if (
                "accrual_rate_pct" in meta
                and not fields
                and all(extra.get(k) == meta.get(k) for k in ("product", "rate", "frequency"))
            ):
                for k in ("accrual_rate_pct", "accrual_method", "accrual_rate_source"):
                    if k in meta:
                        extra[k] = meta[k]
            if meta.get("pledged_to"):
                st.caption(
                    "A loan lien is linked. Changing a projected payoff date does not release it."
                )
        notes = st.text_input("Evidence reference or reason", meta.get("notes", ""))
        confirm = st.checkbox("I have checked these changes against the source.")
        submit = st.form_submit_button("Record reconciliation")
        if submit:
            if not confirm or (status == "Verified" and (not asof or not notes.strip())):
                st.error("Confirm the review. Verified entries need a date and evidence reference.")
            elif (
                asset
                and "maturity_amount" in meta
                and life == "Active"
                and (
                    role != "Fixed"
                    or not fields.get("maturity_date", r["maturity_date"])
                    or (meta.get("pledged_to") and not extra.get("lien", "").strip())
                )
            ):
                st.error(
                    "Keep active certificates restricted with a maturity date and any linked lien."
                )
            elif asset and ((role == "EPF") != (item["category"] == "epf")):
                st.error("Keep provident fund balances in the EPF category.")
            elif not fund_ok:
                st.error("Provide positive balances for each plan and their statement date.")
            elif any(
                fields.get(k, r.get(k)) is None
                for k in (("quantity",) if asset else ("outstanding",))
            ):
                st.error("Units and outstanding principal cannot be blank.")
            else:
                save(
                    kind,
                    r["id"],
                    dict(
                        status=status,
                        life=life,
                        role=role,
                        notes=notes,
                        asof=asof.isoformat() if asof else "",
                        **extra,
                    ),
                    meta.get("revision", 0),
                    original=r,
                    changes=fields,
                )
    if not asset:
        return
    st.markdown("#### Historical XIRR")
    st.caption(
        "Enter the complete statement history in INR. Use negative purchases and positive receipts, YYYY-MM-DD dates. Opening baselines and forward tracker estimates are excluded. The verified closing valuation is appended once."
    )
    ref = str(r["id"])
    hist = revisions.get(("history", ref), {})
    if item["status"] != "Verified" or item["life"] != "Active":
        st.info("Verify an active holding and its valuation before computing actual XIRR.")
        return
    if hist.get("source") == rec.fingerprint(r) and hist.get("asof") == item["asof"]:
        rate, roots = rec.historical_return(hist["flows"], item["asof"], item["value"])
        st.metric("Verified dated flows · annual XIRR", returns.fmt_xirr(rate, roots))
    else:
        st.caption(
            "Actual XIRR unavailable until cash flows and terminal valuation are confirmed together."
        )
    statement = [
        {
            "date": t["date"],
            "amount": float(t["amount"]) * (-1 if t["kind"] in ("BUY", "SIP") else 1),
        }
        for t in tx
        if t["holding_id"] == item["id"] and t["kind"] != "OPENING_BASELINE"
    ]
    flows = editor(
        "history" + ref, hist.get("flows") or statement or [{"date": "", "amount": 0.0}], True
    )
    if st.checkbox("Complete dated cash flows verified", key="cf" + ref) and st.button(
        "Save verified history"
    ):
        try:
            rec.historical_return(flows, item["asof"], item["value"])
        except (TypeError, ValueError):
            st.error("Check the dates, signed amounts and valuation date.")
        else:
            save(
                "history",
                ref,
                dict(flows=flows, source=rec.fingerprint(r), asof=item["asof"]),
                hist.get("revision", 0),
            )


def salary(p):
    first, second = p.get("members", ["Partner A", "Partner B"])
    st.caption(
        f"Projected budget · all dates use calendar months, inclusive. Household cash paid to {second} is spent in full. Bonuses and overtime are net monthly amounts while active."
    )
    grid(
        p,
        dict(
            salary_a=first + " · take-home",
            salary_b=second + " · take-home",
            bonus="Bonus",
            overtime="Overtime",
            household=second + " · household cash",
            expenses="Other expenses",
            chit="First chit contribution" if p.get("member_budget") else "Chit contribution",
            sip="Mid-Cap SIP",
            charges="Other charges",
        ),
    )
    if p.get("member_budget"):
        member = p["member_budget"]
        st.markdown("#### Household accounts and additional investments")
        st.caption(
            "Internal transfers change individual cash balances but do not change combined take-home pay."
        )
        fields = dict(
            transfer=f"{second} → {first} monthly transfer",
            second_chit="Second chit contribution",
            gold_sip="Separate monthly gold investment",
            earmarked="Joint emergency / travel monthly target",
        )
        split = member.get("mf_sip_breakdown", [])
        if not split:
            fields["mf_sip"] = f"{second} monthly fund SIP"
        grid(member, fields, 2, prefix="member_")
        if split:
            cols = st.columns(2)
            for i, item in enumerate(split):
                number(
                    item,
                    "monthly",
                    item["label"] + " planned SIP (₹)",
                    container=cols[i % 2],
                    prefix=f"member_fund_{item['holding_id']}_",
                )
            member["mf_sip"] = sum(item["monthly"] for item in split)
            st.caption(f"Combined provisional fund SIP {rupees(member['mf_sip'])} per month.")
        number(
            member,
            "gold_rate",
            "Separate gold annual return assumption (%)",
            -99.0,
            100.0,
            0.25,
            prefix="member_",
        )
        with st.expander("Additional commitment dates"):
            for field, label in (
                ("second_chit", "Second chit"),
                ("mf_sip", "Fund SIP"),
                ("gold_sip", "Gold investment"),
                ("earmarked", "Emergency / travel"),
            ):
                cols = st.columns(2)
                when(member, field + "_start", label + " from", cols[0], "member_", optional=True)
                when(member, field + "_end", label + " through", cols[1], "member_", optional=True)
        st.caption(
            "The first chit follows its own end date in the main commitments section. Linked existing mutual funds and additional fund SIPs use the diversified-weighted return assumption. Emergency / travel savings first fill the emergency goal, then the remainder accumulates in the travel fund."
        )
    target_col, end_col = st.columns(2)
    p["investment_target"] = target_col.number_input(
        "Monthly joint investment target (₹)",
        value=p.get("investment_target"),
        min_value=0.0,
        step=1000.0,
        key=key("investment_target"),
        help="Leave blank to allocate all available surplus. SIP and chit are separate. Positive net side income increases this target.",
    )
    when(p, "investment_target_end", "Fixed target through (optional)", end_col, optional=True)
    if p.get("investment_target") is not None:
        st.caption(
            "Invest through the joint account up to the combined target after commitments. Remaining surplus stays in unallocated cash. Full-surplus joint investing resumes after the target period."
        )
    for i, c in enumerate(st.columns(2)):
        p["salary_status"][i] = c.selectbox(
            (first, second)[i] + " · salary evidence",
            rec.STATUS[:-1],
            index=rec.STATUS.index(p["salary_status"][i]),
            key=key("evidence" + str(i)),
        )
    if p.get("reported_salary"):
        st.caption(
            f"User Reported · combined take-home {money(p['reported_salary'])}. Verify each individual split separately."
        )
    rates(p, dict(salary_growth="Annual salary change (%)", expense_growth="Expense growth (%)"))
    st.markdown("#### Optional business income")
    st.caption(
        "Aspirational net target · "
        + money(p["side_target"])
        + ". Enter receipts before the expenses and tax below. A loss reduces household cash."
    )
    grid(p, dict(side="Monthly receipts", setup="One-time setup", operations="Monthly operations"))
    c, d = st.columns(2)
    when(p["starts"], "side", "Business start", c, "start_")
    number(p, "side_tax", "Tax on positive profit (%)", 0.0, 100.0, 1.0, d)
    p["side_share"] = st.slider(
        "Net side income to home and reserve (%)",
        0.0,
        100.0,
        float(p["side_share"]),
        key=key("side_share"),
    )
    with st.expander("Chit proceeds and effective dates"):
        st.caption(
            "Pending Verification · count a single net payout only. A payout first reduces any verified opening chit receivable."
        )
        number(p, "chit_payout", "Net payout")
        when(p, "payout_date", "Payout month", optional=True)
        for k in e.FLOWS:
            a, b = st.columns(2)
            if k != "side":
                when(p["starts"], k, k.title() + " · from", a, "start_")
            when(p["ends"], k, k.title() + " · through", b, "end_", True)
    st.markdown("#### One-month overrides")
    st.caption(
        "Add a row per change, including irregular earnings. An override replaces that input for the selected month. EMI and extra are ignored in individual loan mode."
    )
    rows = [
        dict(month=d, item=k, amount=v) for d, vv in p["overrides"].items() for k, v in vv.items()
    ]
    out = editor(
        "overrides",
        rows or {"month": [], "item": [], "amount": []},
        True,
        column_config={
            "month": st.column_config.TextColumn("YYYY-MM"),
            "item": st.column_config.SelectboxColumn("Input", options=e.FLOWS),
            "amount": st.column_config.NumberColumn("INR", min_value=0.0),
        },
    )
    new = {}
    for r in out:
        if not r["month"] or not r["item"] or pd.isna(r["amount"]):
            continue
        if r["item"] in new.get(r["month"], {}):
            raise ValueError("Keep only one override per input and month.")
        new.setdefault(r["month"], {})[r["item"]] = r["amount"]
    p["overrides"] = new


@fragment(run_every="1h")
def linked_market_watch(records, base, current, nav_ids, equity_ids):
    if not st.session_state.get("vault_v2_authed"):
        return
    if st.button("Refresh linked market prices", key="refresh_projection_nav"):
        market.clear_quotes()
        st.rerun()
    latest = market.projection_market_sources(records, base, nav_ids | equity_ids)
    if latest != current:
        st.rerun()
    for ref in sorted(nav_ids):
        src = current.get(ref)
        if src and src["active"] and src["valid"] and not src["changed"]:
            st.caption(
                f"Linked Mid-Cap projection opening · {rupees(src['value'])} · NAV {src['asof']} · {src['source']} · {src['status']} · units confirmed {src['units_asof']}"
            )
    for ref in sorted(equity_ids):
        src = current.get(ref)
        if src and src["included"] and src["valid"] and not src["changed"]:
            st.caption(
                f"Linked equity projection opening · {src['label']} · {rupees(src['value'])} · "
                f"Price date {src['asof']} · {src['source']} · {src['status']}"
            )
        else:
            st.caption(
                "A linked equity position needs reconciliation before inclusion in projections."
            )
    st.caption(
        "Published NAVs, equity prices and FX refresh hourly while open and on the next calendar day. Latest dated values are scenario opening inputs."
    )


def playground(p, opening):
    st.caption(
        "End-of-month contributions by default. Rates are uncertain annual assumptions. Use negative values to test losses."
    )
    a, b, c = st.columns(3)
    when(p, "invest_start", "Investment start", a)
    when(p, "invest_end", "Investment end", b)
    p["timing"] = c.selectbox(
        "Contribution timing",
        ["End", "Beginning"],
        index=int(p["timing"] == "Beginning"),
        key=key("timing"),
    )
    p["share"] = st.slider(
        "Home and emergency allocation (%)", 0.0, 100.0, float(p["share"]), key=key("share")
    )
    st.caption(
        f"Diversified wealth receives {100 - p['share']:.0f}% of available joint investment contributions. The Mid-Cap SIP is paid first."
    )
    if p.get("investment_target") is not None:
        st.caption(
            f"Monthly joint investment target {rupees(p['investment_target'])}"
            + (f" through {p['investment_target_end']}" if p.get("investment_target_end") else "")
            + ". Positive net side income increases the target. Actual allocations use available surplus. Edit this in Monthly Salary Planner."
        )
    for k, names in (("A", e.A), ("B", e.B)):
        st.markdown(
            "#### "
            + ("Home and emergency" if k == "A" else "Diversified wealth")
            + " · allocation and annual assumptions"
        )
        data = [dict(asset=n, **p["mix"][n]) for n in names]
        if k == "B":
            data = [{f: r[f] for f in ("asset", "weight", "rate", "tax")} for r in data]
        out = editor(
            "mix" + k,
            data,
            disabled=["asset"],
            column_config={
                "weight": st.column_config.NumberColumn(
                    "Weight %", min_value=0.0, max_value=100.0, required=True
                ),
                "rate": st.column_config.NumberColumn(
                    "Return %", min_value=-99.0, max_value=100.0, required=True
                ),
                "tax": st.column_config.NumberColumn(
                    "Tax %", min_value=0.0, max_value=100.0, required=True
                ),
                "maturity": st.column_config.TextColumn("Liquid from YYYY-MM"),
                "immediate": st.column_config.CheckboxColumn("Immediate"),
            },
        )
        for r in out:
            name = r.pop("asset")
            if "maturity" in r:
                r["maturity"] = r["maturity"] or ""
            p["mix"][name].update(r)
        st.caption(f"Total {sum(p['mix'][n]['weight'] for n in names):.2f}%")
    st.caption(
        "A holdings become available on the marked month or immediately if checked. The emergency portion stays accessible at the cash return. Credit and duration are manual risk notes. Leveraged trading is excluded."
    )
    rates(p, dict(mid_rate="C · Mid-Cap return (%)", inflation="Annual inflation (%)"))
    number(p, "tax", "Mid-Cap tax on positive gains (%)", 0.0, 100.0, 0.5)
    toggle(
        p,
        "reported",
        "Use reported Mid-Cap and fixed balances in place of verified balances for those roles",
    )
    eligible = [
        ref
        for ref, item in opening.get("mid_nav_sources", {}).items()
        if item["valid"] and item["active"] and not item["changed"]
    ]
    links = p.get("mid_nav_ids", [])
    if links or eligible:
        use_nav = st.checkbox(
            "Link Mid-Cap starting value to daily NAV", value=bool(links), key=key("mid_nav_link")
        )
        if use_nav:
            p["mid_nav_ids"] = links or eligible
        else:
            p.pop("mid_nav_ids", None)
    if p.get("mid_nav_ids"):
        st.caption(
            f"Mid-Cap projection starting value {rupees(e.midcap_opening(p, opening))}. Linked NAV applies when using reported balances."
        )
        number(p, "sip", "Separate SIP")
    else:
        grid(p, dict(mid="Reported Mid-Cap value", sip="Separate SIP"), 2)
    equity_sources = opening.get("equity_sources", {})
    equity_links = p.get("equity_ids", [])
    equity_options = sorted(
        set(equity_links)
        | {
            ref
            for ref, item in equity_sources.items()
            if item["included"] and item["valid"] and not item["changed"]
        }
    )
    if equity_options:
        p["equity_ids"] = st.multiselect(
            "Equity positions linked to daily prices",
            equity_options,
            default=equity_links,
            format_func=lambda ref: equity_sources.get(ref, {}).get("label", f"Holding {ref}"),
            key=key("equity_links"),
        )
    if p.get("equity_ids"):
        linked_value, _ = e.equity_opening(p, opening)
        st.caption(
            f"Linked equity and ETF opening value {rupees(linked_value)} · "
            f"Annual return {p['mix']['Direct equity']['rate']:g}% from B · Direct equity. "
            "Their market marks replace the corresponding stored asset values."
        )
    st.caption(
        "Effective monthly returns. Tax on positive monthly gains is an estimate. Market declines can reduce principal."
    )
    with st.expander("Stress assumptions"):
        when(p, "shock_date", "Shock month")
        number(p, "shock", "One-time equity decline (%)", 0.0, 100.0, 5.0)
        number(p, "shock_cost", "One-time unexpected expense")


def loan_closure_warning(p, records):
    principal = rec.totals(records, False)["Loan"]
    gap = e.combined_loan_gap(p, principal)
    if gap and gap["shortfall"] > 0.005:
        st.warning(
            f"Assumed closure {p['target_close']} · Recorded bank balance {money(principal)} · "
            f"Planned bank repayments {money(gap['payments'])}. "
            f"Minimum repayment shortfall before interest {money(gap['shortfall'])}. "
            "Bank balance and payoff terms are pending confirmation."
        )


def debt(p, records):
    recipient = p.get("recipient", "Personal loan")
    st.markdown("#### Household repayment plan")
    grid(
        p,
        dict(
            emi="Combined monthly EMI",
            extra="Additional repayment",
            personal=recipient + " · total commitment",
        ),
    )
    a, b, c = st.columns(3)
    when(p, "target_close", "Target last EMI", a)
    when(p, "personal_start", recipient + " · first instalment", b)
    p["personal_months"] = c.number_input(
        "Instalments", 1, 360, int(p["personal_months"]), key=key("months")
    )
    toggle(p, "release", "Assume existing loans close on target in the combined budget")
    st.caption(
        "The target is conditional. Switch it off to continue payments. The last personal instalment absorbs rounding. Released cash rejoins the selected split."
    )
    p["personal_payment"] = st.number_input(
        "Fixed monthly personal repayment (₹) · blank uses equal instalments",
        min_value=0.0,
        value=p.get("personal_payment"),
        step=1000.0,
        key=key("personal_payment"),
    )
    if p["personal_payment"] is not None:
        p["personal_clear_final"] = st.checkbox(
            "Pay the remaining balance in the final instalment",
            value=p.get("personal_clear_final", False),
            key=key("personal_clear_final"),
        )
    payments = e.personal_payments(p)
    remainder = max(0.0, p["personal"] - sum(payments))
    if remainder:
        st.warning(
            f"Unscheduled personal loan balance {rupees(remainder)} stays outstanding after the planned instalments."
        )
    frame(
        [
            {"Month": e.label(e.month(p["personal_start"]) + i), "INR": v}
            for i, v in enumerate(payments)
        ]
    )
    st.markdown("#### Individual loans")
    current = [
        r
        for r in records
        if r["kind"] == "liability" and r["life"] == "Active" and r["role"] != "Personal loan"
    ]
    if current:
        frame(
            [
                {
                    "Loan": r["name"],
                    "Evidence": r["status"],
                    "Outstanding": r["value"],
                    "EMI": r["row"]["emi"],
                    "Rate %": r["row"]["rate_pct"],
                    "Recorded months": r["row"]["tenure_months"],
                    "Start": r["row"]["start_date"],
                }
                for r in current
            ]
        )
        st.caption(
            "Source terms can be original tenures. Verify remaining months and the opening principal at January 2027 before including a draft."
        )
    if p["detailed"] and any(
        r["id"] not in {loan.get("source_id") for loan in p["loans"] if loan["include"]}
        for r in current
    ):
        st.warning("One or more active ledger loans are outside this projection.")
    st.caption(
        "Model inputs are separate from the ledger. Check remaining tenure, declining balance rate, fees and written foreclosure conditions. Fees are charged on additional principal."
    )
    if st.button("Refresh loan drafts from active ledger"):
        switch({**p, "loans": new_plan(records)["loans"], "detailed": False})
    if st.button("Add simulated loan"):
        q = deepcopy(p)
        q["loans"].append(
            dict(
                name=f"Loan {len(q['loans']) + 1}",
                balance=0.0,
                rate=0.0,
                emi=0.0,
                term=12,
                extra=0.0,
                fee=0.0,
                lock=0,
                allow_close=False,
                include=False,
                changes={},
            )
        )
        switch(q)
    for i, loan in enumerate(p["loans"]):
        pre = f"loan{i}_"
        with st.expander(loan["name"]):
            toggle(loan, "include", "Include in scheduled repayments", pre)
            grid(
                loan,
                dict(balance="Opening principal", emi="EMI", extra="Monthly extra"),
                prefix=pre,
            )
            a, b = st.columns(2)
            number(loan, "rate", "Annual rate (%)", 0.0, 100.0, 0.1, a, pre)
            number(loan, "fee", "Prepayment fee (%)", 0.0, 100.0, 0.1, b, pre)
            loan["term"] = a.number_input(
                "Remaining months", 1, 1200, int(loan["term"]), key=key(pre + "term")
            )
            loan["lock"] = b.number_input(
                "No prepayments for months", 0, 1200, int(loan["lock"]), key=key(pre + "lock")
            )
            toggle(loan, "allow_close", "Foreclosure permitted after lock", pre)
            loan["conditions"] = st.text_input(
                "Lender conditions", loan.get("conditions", ""), key=key(pre + "notes")
            )
            extra = editor(
                pre + "changes",
                [dict(month=d, extra=v["extra"]) for d, v in loan.get("changes", {}).items()]
                or {"month": [], "extra": []},
                True,
                column_config={
                    "month": st.column_config.TextColumn("YYYY-MM"),
                    "extra": st.column_config.NumberColumn("Extra INR", min_value=0.0),
                },
            )
            loan["changes"] = {
                r["month"]: {"extra": r["extra"]}
                for r in extra
                if r["month"] and pd.notna(r["extra"])
            }
    toggle(p, "detailed", "Replace combined budget with included schedules")
    for loan in p["loans"]:
        if not loan["include"]:
            continue
        if not loan["balance"] or not loan["emi"]:
            st.error("Complete loan principal and payment.")
            continue
        q = {**p, "loans": [loan]}
        regular, fast = e.loan_table(q, False)[0], e.loan_table(q)[0]
        saved = sum(r["interest"] for r in regular) - sum(r["interest"] for r in fast)
        st.markdown("##### " + loan["name"])
        metrics(
            [
                ("Regular close", regular[-1]["month"]),
                ("Accelerated close", fast[-1]["month"]),
                ("Interest saved", saved),
                ("Net after fees", saved - sum(r["fee"] for r in fast)),
            ]
        )
        if regular[-1]["beyond_term"]:
            st.warning("EMI extends past the stated term. Check the contract.")
        fig = go.Figure()
        for name, s in (("Regular", regular), ("Accelerated", fast)):
            fig.add_scatter(x=[r["month"] for r in s], y=[r["balance"] for r in s], name=name)
        chart(fig)
        with st.expander("Monthly amortization · " + loan["name"]):
            frame(regular)
            frame(fast)


def home(p):
    st.caption(
        "Possession is evaluated before that month’s salary. Only available home funds may be spent. The full reserve target is protected."
    )
    c, d = st.columns(2)
    when(p, "purchase", "Purchase / possession", c)
    p["delay"] = d.number_input("Delay (months)", 0, 120, int(p["delay"]), key=key("delay"))
    grid(
        p,
        dict(
            price="Agreed price",
            down="Down payment",
            registration="Registration",
            stamp="Stamp duty",
            interiors="Interiors",
            other="Other costs",
        ),
    )
    a, b = st.columns(2)
    number(p, "home_rate", "Loan rate (%)", 0.0, 50.0, 0.1, a)
    p["term"] = b.number_input("Loan years", 1, 40, int(p["term"]), key=key("term"))
    toggle(p, "buy", "Simulate purchase when funded")
    toggle(p, "book", "Book now, buy later · simulate builder and loan flows")
    if p["book"]:
        st.warning(
            "Check builder acceptance, lender eligibility and delayed-payment terms in writing. Financing is conditional."
        )
        a, b, c = st.columns(3)
        when(p, "booking", "Booking", a)
        when(p, "apply", "Loan application", b)
        when(p, "disburse", "Full loan disbursement", c)
        if p.get("bookings"):
            st.caption(
                "Illustrative booking amounts · "
                + " / ".join(money(v) for v in p["bookings"])
                + " or custom"
            )
        number(p, "deposit", "Booking amount")
        st.caption(
            "Leave empty for possession-linked payments. Construction-linked entries are additional buyer instalments. A full bank draw goes directly to the builder and accrues pre-EMI interest until possession."
        )
        data = editor(
            "milestones",
            [dict(month=d, amount=v) for d, v in p["milestones"].items()]
            or {"month": [], "amount": []},
            True,
            column_config={
                "month": st.column_config.TextColumn("YYYY-MM"),
                "amount": st.column_config.NumberColumn("Buyer INR", min_value=0.0),
            },
        )
        milestones = {}
        for r in data:
            if r["month"] and pd.notna(r["amount"]):
                milestones[r["month"]] = milestones.get(r["month"], 0.0) + r["amount"]
        p["milestones"] = milestones
        a, b, c = st.columns(3)
        when(p, "cancel", "Cancel before draw", a, optional=True)
        number(p, "refund", "Refund (%)", 0.0, 100.0, 1.0, b)
        p["refund_delay"] = c.number_input(
            "Refund delay (months)", 0, 120, int(p["refund_delay"]), key=key("refund_delay")
        )
        for i, title in enumerate(
            ("Written agreement reviewed", "RERA registration checked", "Bank terms confirmed")
        ):
            p["agreements"][i] = st.checkbox(
                title, p["agreements"][i], key=key("agreement" + str(i))
            )
    if p["book"] and p["apply"] and p["disburse"]:
        st.caption(
            "Pre-EMI assumes interest-only servicing on the full draw. If possession cannot complete, the model carries that debt and interest until the end of the projection."
        )
    if p["down"] <= p["price"]:
        metrics(
            [
                (k.upper() if k in ("emi", "ltv") else k.title(), f"{v:.1f}%" if k == "ltv" else v)
                for k, v in e.mortgage(p).items()
                if k != "principal"
            ]
        )
        frame(
            [
                dict(price=price, years=term, **e.mortgage(p, term, price))
                for price in sorted(set(p.get("budgets", []) + [p["price"]]))
                if price >= p["down"]
                for term in sorted(set([10, 15, 20, 25, p["term"]]))
            ]
        )


def certificate_view(p, records):
    st.markdown("#### Certificate maturity schedule")
    linked = [
        r
        for r in records
        if r["kind"] == "holding"
        and r["life"] == "Active"
        and r["role"] == "Fixed"
        and r["id"] in p["fixed_ids"]
    ]
    if not linked:
        st.info("No linked certificates are active.")
        return
    rows = []
    for item in sorted(linked, key=lambda r: r["row"]["maturity_date"] or ""):
        raw, meta = item["row"], item["meta"]
        due = raw["maturity_date"]
        evidence = raw.get("maturity_provenance") or "Pending"
        if (
            meta.get("product") == "NSC"
            and due
            and raw.get("buy_date")
            and e.month(due[:7]) - e.month(raw["buy_date"][:7]) != 60
        ):
            st.warning(
                f"Check the dates for {meta.get('certificate_holder', item['name'])} · {money(raw['buy_price'] * raw['quantity'])}. The purchase and maturity months on file are not five years apart. The forecast uses the recorded maturity month until corrected."
            )
        if due and "estimat" in evidence.lower():
            due = due[:7] + " (estimate)"
        cost = raw["buy_price"] * raw["quantity"]
        accrued = rec.nsc_mark(item, market.today())
        rows.append(
            {
                "Maturity": due or "Pending",
                "Holder": meta.get("certificate_holder", item["name"]),
                "Original (₹)": cost,
                "Stored (₹)": item["value"],
                "Estimated today (₹)": accrued["value"] if accrued else item["value"],
                "Valuation date": accrued["asof"] if accrued else item["asof"] or "Pending",
                "Rate (%)": accrued["rate"] if accrued else meta.get("rate"),
                "Expected (₹)": meta.get("maturity_amount"),
                "Loan lien": meta.get("lien") or "None recorded",
                "Date evidence": evidence,
                "Purchase on file": raw.get("buy_date"),
                "Holding ID": item["id"],
            }
        )
    metrics(
        [
            ("Original cost", sum(r["Original (₹)"] for r in rows)),
            ("Estimated current value", sum(r["Estimated today (₹)"] for r in rows)),
            (
                "Expected gross",
                sum(r["Expected (₹)"] for r in rows)
                if all(r["Expected (₹)"] for r in rows)
                else "Review",
            ),
        ]
    )
    pledged = [r for r in linked if r["meta"].get("pledged_to")]
    st.caption(
        f"{len(rows)} active certificates · {len(pledged)} pledged. Each stored value is replaced once in its maturity month. The separate aggregate is excluded."
    )
    frame(rows)
    if pledged:
        st.info(
            "Pledged proceeds stay restricted. A projected loan payoff cannot release a lien or trigger reinvestment."
        )
    if not p["reported"]:
        st.caption(
            "The table includes all linked holdings. Only verified balances enter this projection."
        )
    st.caption(
        "Dated NSC estimates compound annually and prorate interest within the current anniversary year. Unknown rates carry the stored mark. These are accrued-value estimates and restricted until maturity or authorized release. Unpledged proceeds can be reinvested using the renewal assumptions."
    )
    return rows


def fixed(p, records):
    st.caption(
        "Restricted · proceeds stay separate from emergency and home cash. Original costs and manual marks below are ledger data. Confirm each product, loan lien, tax, rate and compounding in Current Assets."
    )
    certificates = []
    if "fixed_ids" in p:
        certificates = certificate_view(p, records) or []
    else:
        rows = []
        for r in records:
            if r["role"] == "Fixed" and r["life"] == "Active":
                raw = r["row"]
                rows.append(
                    dict(
                        name=r["name"],
                        status=r["status"],
                        original=raw["buy_date"],
                        cost=raw["quantity"] * raw["buy_price"],
                        marked=r["value"],
                        maturity=raw["maturity_date"],
                        evidence=raw["maturity_provenance"],
                        **{
                            k: r["meta"].get(k, "Pending Verification")
                            for k in ("product", "rate", "frequency", "tax", "lien")
                        },
                    )
                )
        frame(sorted(rows, key=lambda r: r["maturity"] or ""))
        if rows:
            metrics(
                [
                    ("Original cost", sum(r["cost"] for r in rows)),
                    ("Stored marks", sum(r["marked"] for r in rows)),
                ]
            )
        st.markdown("#### Aggregate rollover scenario")
        st.caption(
            "Estimated · reported maturity window of two to three years needs confirmation. Leave maturity empty to hold the balance flat. A stated maturity value replaces the modelled amount once. Enter zero to compound instead."
        )
        grid(p, dict(fixed="Reported starting balance", proceeds="Estimated gross maturity"), 2)
        c, d = st.columns(2)
        when(p, "maturity", "Assumed maturity", c, optional=True)
        number(p, "fixed_rate", "Effective annual rate (%)", -99.0, 100.0, 0.1, d)
    number(p, "fixed_tax", "Estimated tax on gains at maturity (%)", 0.0, 100.0, 0.5)
    p["cycle"] = st.number_input(
        "Reinvestment term (years)", 1, 30, int(p["cycle"]), key=key("cycle")
    )
    p["renewal_limit"] = st.number_input(
        "Reinvestment cycles · blank repeats",
        min_value=0,
        max_value=30,
        value=p.get("renewal_limit"),
        key=key("renewal_limit"),
    )
    p["renewal"] = st.number_input(
        "Future effective rate (%) · blank holds value flat",
        min_value=-99.0,
        max_value=100.0,
        value=p["renewal"],
        key=key("renewal"),
    )
    if certificates and p.get("renewal") is not None and p.get("renewal_limit") == 1:
        multiplier = (1 + p["renewal"] / 100) ** p["cycle"]
        gross = sum(r["Expected (₹)"] or 0 for r in certificates)
        pledged_ids = {
            r["id"] for r in records if r["kind"] == "holding" and r["meta"].get("pledged_to")
        }
        eligible = sum(
            (r["Expected (₹)"] or 0) for r in certificates if r["Holding ID"] not in pledged_ids
        )
        st.markdown("#### One additional reinvestment")
        metrics(
            [
                ("Eligible gross after rollover", eligible * multiplier + gross - eligible),
                ("If all liens are released", gross * multiplier),
            ]
        )
        st.caption(
            f"Illustration after {p['cycle']} more years at {p['renewal']:g}% annually, before tax. Existing liens must be released before their proceeds can be reinvested."
        )
    if not p["reported"] and "fixed_ids" not in p:
        st.warning(
            "This scenario uses verified fixed balances. Check the aggregate proceeds against the selected deposits."
        )


def target_row(rows, p):
    goal = e.label(e.month(p["purchase"]) + p["delay"])
    return next((r for r in rows if r["month"] == goal), None)


def summary(name, p, opening):
    rows = e.project(p, opening)
    t = target_row(rows, p)
    return {
        "Plan": name,
        "End": rows[-1]["month"],
        "Target": t["month"] if t else "Outside horizon",
        "Cash gap": t["readiness_gap"] if t else None,
        "Reserve": t["reserve"] if t else None,
        "After EMI": t["disposable"] if t else None,
        "Worst month": min(r["free"] for r in rows),
        "Peak unfunded": max(r["unfunded"] for r in rows),
        "Emergency / travel contribution shortfall": sum(r["earmarked_shortfall"] for r in rows),
        "End net*": rows[-1]["net"],
        "EPF rate (%)": p.get("epf", {}).get("rate"),
        "End EPF": rows[-1]["epf"],
        "Mid-Cap starting value": e.midcap_opening(p, opening),
        "Equity starting value": e.equity_opening(p, opening)[0],
        "Equity return (%)": p["mix"]["Direct equity"]["rate"],
        "End existing equities": rows[-1]["existing_equity"],
        "Monthly investment target": p.get("investment_target"),
        "Fixed target through": p.get("investment_target_end") or None,
        "End cash": rows[-1]["cash"],
        "Funding": (
            "Cancelled"
            if t["cancelled"]
            else "Missed booking"
            if t["booking_failed"]
            else "Covered"
            if t["ready"]
            else "Short / delayed draw"
        )
        if t
        else "Unknown",
    }


def comparison(p, opening, revisions, records):
    st.caption(
        "Named plans save assumptions only. Each run uses the current verified opening ledger. Saving an existing name creates a new revision."
    )
    saved = {k[1]: v for k, v in revisions.items() if k[0] == "scenario"}
    name = st.text_input("Private scenario name", max_chars=80).strip()
    if st.button("Save named scenario", disabled=not name):
        e.validate(p)
        e.project(p, opening)
        save("scenario", name, dict(plan=p), saved.get(name, {}).get("revision", 0))
    if saved:
        selected = st.selectbox("Saved scenario", sorted(saved))
        if st.button("Load selected plan"):
            switch(saved[selected]["plan"])
    household = saved.get("Household", {}).get("plan", {})
    reset_label = (
        "Reset draft to saved household plan"
        if household.get("member_budget")
        else "Reset draft from private starting values"
    )
    if st.button(reset_label):
        if household.get("member_budget"):
            switch(household)
        else:
            draft = new_plan(records, household.get("epf"))
            for field in ("investment_target", "investment_target_end"):
                if field in household:
                    draft[field] = household[field]
            switch(draft)
    st.download_button(
        "Download private plan",
        json.dumps(p, ensure_ascii=False, indent=2),
        "vault-plan.json",
        "application/json",
    )
    st.caption(
        "To move a local draft to a private deployment, upload the plan here and save a scenario named Household for the default."
    )
    upload = st.file_uploader("Private plan JSON", type="json")
    if upload and st.button("Load private draft"):
        try:
            q = json.loads(upload.getvalue())
            if not isinstance(q, dict) or not e.defaults().keys() <= q.keys():
                raise ValueError
            e.project(q, opening)
        except Exception:
            st.error("The file is not a valid Vault plan.")
        else:
            switch(q)
    st.markdown("#### Return scenarios")
    st.caption(
        "Conservative and optimistic shift A, B and Mid-Cap rates by three percentage points. Conservative uses 7.5% EPF. Base, optimistic and crash use the draft EPF rate. Crash applies a one-time equity loss."
    )
    cases = e.scenarios(p)
    cases.update({"Saved · " + n: v["plan"] for n, v in saved.items()})
    for share in (80.0, 70.0, 60.0):
        cases[f"Salary {share:.0f}/{100 - share:.0f}"] = {**p, "share": share}
    for side in p.get("side_options", []):
        cases["Receipts · " + money(side)] = {**p, "side": side}
    if p.get("budgets"):
        for amount in p["budgets"]:
            if amount >= p["down"]:
                cases["Home · " + money(amount)] = {**p, "price": amount}
    for amount in p.get("sips", []):
        cases["SIP · " + money(amount)] = {**p, "sip": amount}

    def compare(items):
        results = []
        for name, plan in items:
            try:
                results.append(summary(name, plan, opening))
            except (KeyError, ValueError, TypeError, OverflowError):
                results.append({"Plan": name, "Funding": "Review inputs"})
        frame(results)

    e.validate(p)
    st.caption(
        "∗ Net totals cover the selected loans only. Combined budgets exclude bank principal. With different end dates, compare the horizon before comparing closing balances."
    )
    loan_closure_warning(p, records)
    compare(cases.items())
    st.markdown("#### Stress tests")
    st.caption(
        "Salary and market shocks start in the selected shock month. Unexpected cost equals one month of combined pay. Chit delay affects a scheduled payout only. Loan delay extends the assumed budget or removes accelerated payments for individual loans."
    )
    compare(e.stresses(p))


def annual(rows):
    sums = (
        "salary",
        "net_side",
        "commitments",
        "debt_payment",
        "debt_interest",
        "debt_principal",
        "debt_fees",
        "personal",
        "input_sip",
        "input_mf_sip",
        "input_gold_sip",
        "input_first_chit",
        "input_second_chit",
        "earmarked_contribution",
        "earmarked_shortfall",
        "travel_contribution",
        "direct_reserve_contribution",
        "contribution_a",
        "contribution_b",
        "new_investments",
        "cash_retained",
        "contributions",
        "epf_contribution",
        "epf_interest",
        "eps",
        "gains",
        "withdrawals",
        "investment_tax",
        "side_tax",
        "fees_and_taxes",
        "input_charges",
        "free",
        "payout",
        "booking_payment",
        "pre_emi",
        "home_emi",
        "closing",
    )
    stocks = (
        "net",
        "real",
        "debt",
        "liquid",
        "restricted",
        "cash",
        "travel",
        "additional_mf",
        "existing_equity",
        "additional_gold",
        "epf",
        "epf_accrued",
        "home",
        "reserve",
        "diversified",
        "mid",
        "fixed",
        "unfunded",
        "property",
    )
    out = []
    for year, g in pd.DataFrame(rows).groupby(lambda i: rows[i]["month"][:4]):
        out.append(
            {
                "year": year,
                "scope": g.iloc[0]["scope"],
                "opening": g.iloc[0]["opening"],
                **g[list(sums)].sum().to_dict(),
                "investment_target": g["investment_target"].sum(min_count=1),
                **g.iloc[-1][list(stocks)].to_dict(),
            }
        )
    return out


def download(name, rows):
    df = pd.DataFrame(rows)
    if df.empty:
        return

    def safe(v):
        return "'" + v if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@")) else v

    for col in df.select_dtypes(include=["object", "string"]).columns:
        df[col] = df[col].map(safe)
    st.download_button(
        "Export " + name, df.to_csv(index=False).encode("utf-8-sig"), name + ".csv", "text/csv"
    )


HORIZONS = (1, 10, 15, 20)


def horizon_projections(plan, opening):
    """Calculate the four requested horizons independently of the draft horizon slider."""
    assumptions = {**plan, "years": max(HORIZONS)}
    cases = e.scenarios(assumptions)
    return {
        name: e.project(cases[name], opening) for name in ("Conservative", "Base", "Optimistic")
    }


def horizon_table(fields, values):
    """Present comparable balances in lakh, while calculations remain in rupees."""
    return [
        {
            "Component": label,
            **{f"{year} yr": round(data.get(field, 0.0) / 1e5, 2) for year, data in values.items()},
        }
        for label, field in fields
    ]


@fragment(run_every="30s")
def projection_data_watch(signature):
    if not st.session_state.get("vault_v2_authed"):
        return
    try:
        current = rec.fingerprint(rec.snapshot())
    except Exception:
        st.warning(
            "Financial data refresh is temporarily unavailable. Retrying while this view is open."
        )
        return
    if current != signature:
        st.rerun()
    st.caption(
        "Financial records are checked every 30 seconds while this view is open. "
        "Linked market prices refresh hourly and on the next calendar day."
    )


def render_projection_summary(p, opening, records, total, revision=None):
    cases = horizon_projections(p, opening)
    rows = cases["Base"]
    horizons = {year: rows[12 * year - 1] for year in HORIZONS}
    scope = f"Saved Household · revision {revision}" if revision else "Current planning draft"
    st.markdown("### 1, 10, 15 & 20-year projection summary")
    taxes = [p["tax"], p["fixed_tax"], *[asset["tax"] for asset in p["mix"].values()]]
    tax_scope = "Pre-tax projection" if not any(taxes) else "Configured investment tax assumptions"
    st.caption(
        f"{scope} · Starts {p['start']} · Inflation {p['inflation']:g}% annually · {tax_scope}."
    )
    design.tiles(
        [
            (
                f"{year} year{'s' if year > 1 else ''} · {row['month']}",
                money(row["net"]),
                f"Today's rupees {money(row['real'])}",
                None,
            )
            for year, row in horizons.items()
        ],
        compact=True,
    )
    if not p["detailed"]:
        st.caption(
            "Projected wealth includes modeled debts only. The combined-EMI budget excludes outstanding bank principal from the wealth calculation."
        )
        loan_closure_warning(p, records)
        if total["Loan"] > 0:
            floor = max(0.0, total["Loan"] - sum(r["debt_payment"] for r in rows[:12]))
            if floor:
                st.caption(
                    f"At the one-year horizon, the reported bank balance implies at least {money(floor)} "
                    f"still outstanding before interest. Conditional net wealth ceiling {money(horizons[1]['net'] - floor)}."
                )
    else:
        st.caption(
            "Projected wealth deducts the included loan schedules. Check all active liabilities are covered."
        )
    opening_debt = p["personal"] + sum(
        loan["balance"] for loan in p["loans"] if p["detailed"] and loan["include"]
    )
    st.caption(
        f"Recorded assets {money(total['assets'])} · liabilities {money(total['Loan'] + total['Personal loan'])} "
        f"· recorded net {money(total['net'])} · modeled opening assets {money(rows[0]['opening'] + opening_debt)}."
    )

    st.markdown("#### Wealth by return scenario")
    trajectory = go.Figure()
    for name, color in (
        ("Conservative", "#8ba4ff"),
        ("Base", "#52e3c2"),
        ("Optimistic", "#bf9afc"),
    ):
        annual_rows = cases[name][11::12]
        trajectory.add_scatter(
            x=[r["month"][:4] for r in annual_rows],
            y=[r["net"] / 1e7 for r in annual_rows],
            name=name,
            mode="lines",
            line=dict(color=color, width=3 if name == "Base" else 2),
            hovertemplate="₹%{y:,.2f} Cr<extra>%{fullData.name}</extra>",
        )
    trajectory.add_scatter(
        x=[r["month"][:4] for r in rows[11::12]],
        y=[r["real"] / 1e7 for r in rows[11::12]],
        name="Base · today's rupees",
        mode="lines",
        line=dict(color="#f4c47c", width=2, dash="dash"),
        hovertemplate="₹%{y:,.2f} Cr<extra>%{fullData.name}</extra>",
    )
    trajectory.update_yaxes(title_text="₹ crore", rangemode="tozero")
    chart(trajectory, height=380)
    forecasts = {
        year: {
            "base": row["net"],
            "real": row["real"],
            "conservative": cases["Conservative"][year * 12 - 1]["net"],
            "optimistic": cases["Optimistic"][year * 12 - 1]["net"],
        }
        for year, row in horizons.items()
    }
    st.caption("Projected wealth by horizon · ₹ lakh")
    frame(
        horizon_table(
            (
                ("Base projection", "base"),
                ("Base in today's rupees", "real"),
                ("Conservative", "conservative"),
                ("Optimistic", "optimistic"),
            ),
            forecasts,
        )
    )
    st.caption(
        "Return scenarios shift home, diversified and Mid-Cap assumptions by ±3 percentage points. "
        "Conservative EPF uses 7.5%. Market returns and future EPF rates remain assumptions."
    )

    st.markdown("#### Asset-wise projection")
    assets = (
        ("Home fund", "home"),
        ("Emergency reserve", "reserve"),
        ("Travel fund", "travel"),
        ("Joint diversified investments", "diversified"),
        ("Existing stocks and ETFs", "existing_equity"),
        ("Existing and ongoing mutual funds", "additional_mf"),
        ("Mid-Cap investment", "mid"),
        ("Separate gold", "additional_gold"),
        ("NSC and fixed income", "fixed"),
        ("EPF credited balance", "epf"),
        ("Unallocated cash", "cash"),
        ("Other assets", "other"),
        ("Property", "property"),
        ("Builder payments", "builder_credit"),
        ("Chit receivable", "chit_receivable"),
    )
    # Reflect any remaining modeled asset (e.g. a pending booking refund) exactly once.
    for row in horizons.values():
        row["gross_assets"] = row["net"] + row["debt"]
        row["other_modeled_assets"] = row["gross_assets"] - sum(row[k] for _, k in assets)
    asset_groups = (
        ("Home and property", ("home", "property", "builder_credit")),
        ("Emergency and travel", ("reserve", "travel")),
        ("Diversified, stocks and funds", ("diversified", "existing_equity", "additional_mf")),
        ("Mid-Cap", ("mid",)),
        ("EPF", ("epf",)),
        ("Fixed income and gold", ("fixed", "additional_gold")),
        ("Cash and other", ("cash", "other", "chit_receivable", "other_modeled_assets")),
    )
    composition = go.Figure()
    labels = [f"{year} yr" for year in HORIZONS]
    for i, (name, fields) in enumerate(asset_groups):
        composition.add_bar(
            x=labels,
            y=[sum(row[field] for field in fields) / 1e7 for row in horizons.values()],
            name=name,
            marker_color=COLORS[i],
            hovertemplate="₹%{y:,.2f} Cr<extra>%{fullData.name}</extra>",
        )
    composition.update_layout(barmode="stack", bargap=0.36)
    composition.update_yaxes(title_text="₹ crore", rangemode="tozero")
    chart(composition, height=400)
    asset_fields = list(assets[:11])
    asset_fields.extend(
        (label, field)
        for label, field in assets[11:]
        if any(abs(row[field]) > 0.005 for row in horizons.values())
    )
    if any(abs(row["other_modeled_assets"]) > 0.005 for row in horizons.values()):
        asset_fields.append(("Other modeled assets or refunds", "other_modeled_assets"))
    asset_fields.extend(
        (
            ("Gross modeled assets", "gross_assets"),
            ("Modeled outstanding debt", "debt"),
            ("Projected wealth", "net"),
            ("Available liquid subtotal", "liquid"),
            ("Restricted subtotal", "restricted"),
        )
    )
    st.caption("Closing balances · ₹ lakh. The liquid and restricted figures are subtotals.")
    frame(horizon_table(asset_fields, horizons), height=570)

    st.markdown("#### Cumulative contributions and gains")
    flow_fields = (
        ("Joint investments", "new_investments"),
        ("Emergency and travel deposits", "earmarked_contribution"),
        ("Mid-Cap SIP", "input_sip"),
        ("Mutual fund SIPs", "input_mf_sip"),
        ("Separate gold deposits", "input_gold_sip"),
        ("Payroll EPF deposits", "epf_contribution"),
        ("Total investment contributions", "contributions"),
        ("Estimated gains and credited interest", "gains"),
        ("Cash retained", "cash_retained"),
        ("Bank repayments", "debt_payment"),
        ("Personal loan repayments", "personal"),
        ("Chit contributions", "chit_total"),
        ("Emergency / travel shortfall", "earmarked_shortfall"),
        ("Fixed joint investment target shortfall", "joint_target_shortfall"),
        ("Estimated investment tax", "investment_tax"),
    )
    cumulative = {}
    for year in HORIZONS:
        through = rows[: year * 12]
        cumulative[year] = {
            field: sum(r[field] for r in through)
            for _, field in flow_fields
            if field not in ("chit_total", "joint_target_shortfall")
        }
        cumulative[year]["joint_target_shortfall"] = sum(
            max(0.0, (r["investment_target"] or 0.0) - r["new_investments"])
            for r in through
            if r["investment_target"] is not None
        )
        cumulative[year]["chit_total"] = sum(
            r["input_first_chit"] + r["input_second_chit"] for r in through
        )
        cumulative[year]["eps"] = sum(r["eps"] for r in through)
    st.caption("Cumulative cash flows from projection start · ₹ lakh")
    frame(horizon_table(flow_fields, cumulative), height=505)

    st.markdown("#### Retirement and fixed income")
    retirement_fields = [
        ("Combined credited EPF", "epf"),
        ("Accrued interest awaiting credit", "epf_accrued"),
    ]
    if p.get("epf"):
        names = p.get("members", ["Partner A", "Partner B"])
        retirement_fields[1:1] = [(f"{names[0]} EPF", "epf_a"), (f"{names[1]} EPF", "epf_b")]
    eps_values = {
        year: {**row, "cumulative_eps": cumulative[year]["eps"]} for year, row in horizons.items()
    }
    retirement_fields.append(("Cumulative EPS contributions", "cumulative_eps"))
    st.caption(
        "Retirement totals · ₹ lakh. Pending interest and pension contributions remain separate from credited EPF."
    )
    frame(horizon_table(retirement_fields, eps_values))
    schedule = e.fixed_schedule(p, opening)
    if schedule:
        metrics(
            [
                ("Opening fixed income", sum(x["value"] for x in schedule)),
                ("Expected first maturity", sum(x["amount"] or 0 for x in schedule)),
                (
                    "Pledged maturity proceeds",
                    sum((x["amount"] or 0) for x in schedule if x["pledged"]),
                ),
            ]
        )
        if p["renewal"] is not None:
            cycles = p.get("renewal_limit")
            st.caption(
                f"Unpledged proceeds renew at {p['renewal']:g}% annually for {p['cycle']} years per cycle."
                + (f" Maximum renewal cycles {cycles}." if cycles is not None else "")
                + " Linked liens remain in force until confirmed."
            )
            if (
                cycles == 1
                and any(x["pledged"] for x in schedule)
                and all(x["amount"] for x in schedule)
            ):
                maturity_total = sum(x["amount"] for x in schedule)
                st.caption(
                    f"If all liens are released and the entire maturity proceeds renew for one cycle, "
                    f"the illustrative fixed-income balance is {money(maturity_total * (1 + p['renewal'] / 100) ** p['cycle'])}."
                )

    st.markdown("#### Financial milestones")

    def first_month(field, target):
        return next(
            (r["month"] for r in rows if r[field] >= target - 0.005), "Outside 20-year horizon"
        )

    goals = []
    if p["reserve"]:
        goals.append(("Emergency target reached", first_month("reserve", p["reserve"])))
    if p.get("travel_target"):
        goals.append(("Travel milestone reached", first_month("travel", p["travel_target"])))
    if p["personal"]:
        goals.append(
            (
                "Personal repayment ends",
                next(
                    (r["month"] for r in rows if r["commitment_left"] <= 0.005),
                    "Outside 20-year horizon",
                ),
            )
        )
    if p["release"] and not p["detailed"]:
        goals.append(("Assumed existing bank loan closure", p["target_close"]))
    member = p.get("member_budget") or {}
    if member.get("gold_sip") and member.get("gold_sip_end"):
        goals.append(("Separate gold contribution ends", member["gold_sip_end"]))
    if p.get("investment_target") is not None and p.get("investment_target_end"):
        goals.append(
            ("Full-surplus investing resumes", e.label(e.month(p["investment_target_end"]) + 1))
        )
    if goals:
        frame([{"Milestone": name, "Month": day} for name, day in goals])
    target = target_row(rows, p)
    if p["price"] and target:
        st.markdown(f"#### Home funding at target · {target['month']}")
        metrics(
            [
                ("Home funds at month open", target["available_at_open"]),
                ("Required planned cash", target["buyer_cash_due"]),
                ("Funding gap", target["readiness_gap"]),
            ]
        )
        if not p["buy"] and not p["book"]:
            st.caption("Home purchase simulation is disabled. The home fund continues compounding.")
    home_rate = sum(p["mix"][k]["weight"] * p["mix"][k]["rate"] / 100 for k in e.A)
    wealth_rate = sum(p["mix"][k]["weight"] * p["mix"][k]["rate"] / 100 for k in e.B)
    with st.expander("Return and budget assumptions"):
        assumptions = [
            ("Monthly combined base salary", rupees(p["salary_a"] + p["salary_b"])),
            ("Home and emergency weighted annual return", f"{home_rate:g}%"),
            ("Diversified weighted annual return", f"{wealth_rate:g}%"),
            ("Mid-Cap annual return", f"{p['mid_rate']:g}%"),
            ("Annual salary increase", f"{p['salary_growth']:g}%"),
            ("Annual expense increase", f"{p['expense_growth']:g}%"),
            ("Inflation", f"{p['inflation']:g}%"),
        ]
        if p.get("epf"):
            assumptions.append(("EPF annual reference assumption", f"{p['epf']['rate']:g}%"))
        if p.get("investment_target") is not None:
            assumptions.append(("Joint investment target", rupees(p["investment_target"])))
        frame([{"Assumption": label, "Value": value} for label, value in assumptions])
        st.caption(
            "Returns, cash flow and taxes use the saved assumptions. Any modeled market or funding risk remains conditional."
        )


def results(page, p, rows, records, history, tx, snapshots, verified):
    t = target_row(rows, p)
    end = rows[-1]
    if page == 0:
        show = rows
        lines(
            show,
            dict(
                home="Home",
                reserve="Emergency",
                diversified="Long term",
                mid="Mid-Cap",
                existing_equity="Existing equities",
                epf="EPF",
            ),
        )
        metrics(
            [
                ("End wealth*", end["net"]),
                ("Today's rupees*", end["real"]),
                ("Accessible", end["liquid"]),
                ("EPF included", end["epf"]),
            ]
        )
    if not p["detailed"]:
        st.caption(
            "∗ Partial net worth · combined mode deducts EMIs as cash expenses. Bank principal is excluded until individual schedules are enabled."
        )
        if page in (0, 5, 6, 9, 10):
            loan_closure_warning(p, records)
    else:
        st.caption(
            "∗ Includes only selected loan schedules. Check coverage and the opening balance date."
        )
    if p["book"] and not all(p["agreements"]):
        st.warning(
            "Unverified booking simulation. Written terms, RERA and bank conditions all need confirmation."
        )
    if p["book"] and any(r["booking_failed"] for r in rows):
        st.error(
            "A builder payment could not be funded. The purchase is blocked. Review earlier payments and refund rights."
        )
    if p["book"] and e.month(p["disburse"]) > e.month(p["purchase"]) + p["delay"]:
        st.warning("Financing is scheduled after possession. A funding bridge is unresolved.")
    if not t:
        st.warning("Target possession falls outside the model horizon.")
    if max(r["deficit"] for r in rows) > 0.005:
        worst = min(rows, key=lambda r: r["free"])
        st.warning(
            f"Worst monthly shortfall {money(worst['deficit'])} in {worst['month']}. Peak unfunded balance {money(max(r['unfunded'] for r in rows))}."
        )
    if max([p["mid_rate"], p["salary_growth"]] + [a["rate"] for a in p["mix"].values()]) >= 15:
        st.warning(
            "High growth assumption. Compare a lower-return case before relying on this plan."
        )
    if page in (0, 6) and t:
        if not p["price"]:
            st.info("Enter a target price and down payment in Dream Home 2030.")
            t = None
    if page in (0, 6) and t:
        st.markdown("#### Possession · " + t["month"])
        metrics(
            [
                ("Opening funding gap", t["readiness_gap"]),
                ("After proposed EMI", t["disposable"]),
                ("Debt / take-home", "Unknown" if t["dti"] is None else f"{t['dti']:.1f}%"),
            ]
        )
        st.caption(
            f"Available for the home at month open {money(t['available_at_open'])} · protected reserve {money(t['reserve_at_open'])}. Set A maturity dates or check immediate access in Investment Playground."
        )
        if t["disposable"] < 0:
            st.error("Proposed EMI exceeds available monthly income.")
        if t["purchased"] and t["reserve"] + 0.005 < p["reserve"]:
            st.warning(
                "The reserve is protected at closing but drops below target during the first payment month."
            )
        if t["cancelled"]:
            st.info("Booking cancelled. No purchase is assumed.")
        elif not t["ready"]:
            st.warning("Funding conditions are incomplete. No property is added at possession.")
        elif t["purchased"]:
            st.success(
                "Purchase modelled with reserve protected at closing. Lender approval is still conditional."
            )
        else:
            st.info("Cash requirement covered in the simulation. Financing still needs approval.")
    if page == 0:
        return
    elif page == 2:
        idx = st.select_slider("Budget month", options=[r["month"] for r in rows])
        r = next(x for x in rows if x["month"] == idx)
        st.caption(
            f"Payroll EPF {rupees(r['epf_contribution'])} · EPS {rupees(r['eps'])} separately. Both are outside the take-home budget."
        )
        amounts = [
            r["salary"],
            r["net_side"],
            r["payout"],
            -r["debt_payment"],
            -r["personal"],
            -r["input_household"],
            -r["input_chit"],
            -r["input_sip"],
            -r["input_mf_sip"],
            -r["input_gold_sip"],
            -r["input_expenses"]
            - r["input_charges"]
            - r["surprise"]
            - r["home_emi"]
            - r["pre_emi"],
            0.0,
        ]
        chart(
            go.Figure(
                go.Waterfall(
                    x=[
                        "Pay",
                        "Side",
                        "Payout",
                        "Loans",
                        "Personal loan",
                        "Household",
                        "Chit",
                        "Mid-Cap SIP",
                        "Fund SIP",
                        "Gold investment",
                        "Other",
                        "Free",
                    ],
                    y=amounts,
                    measure=["relative"] * 11 + ["total"],
                    increasing_marker_color=COLORS[0],
                    decreasing_marker_color=COLORS[3],
                    totals_marker_color=COLORS[1],
                )
            )
        )
        metrics(
            [
                ("Salary surplus", r["salary_surplus"]),
                ("Home and emergency", r["contribution_a"]),
                ("Diversified wealth", r["contribution_b"]),
            ]
        )
        metrics(
            [
                (
                    "Joint investment target",
                    r["investment_target"]
                    if r["investment_target"] is not None
                    else "Full surplus",
                ),
                ("Joint account investment", r["new_investments"]),
                ("Unallocated cash retained", r["cash_retained"]),
            ]
        )
        if r["investment_target"] is not None:
            st.caption(
                "The joint target includes positive net side income. Existing SIPs and chit commitments are covered separately. The remaining pooled surplus funds the joint investment up to the target."
            )
        else:
            st.caption(
                "All available household surplus after planned commitments and arrears funds the joint investment account."
            )
        if p.get("member_budget"):
            metrics(
                [
                    ("First chit", r["input_first_chit"]),
                    ("Second chit", r["input_second_chit"]),
                    ("Joint emergency / travel", r["earmarked_contribution"]),
                ]
            )
            st.caption(
                f"Joint emergency and travel target for the selected month {rupees(r['input_earmarked'])}. "
                "Funded from pooled surplus before other new investments."
            )
            if r["earmarked_shortfall"] > 0.005:
                st.warning(
                    f"Emergency and travel contribution shortfall {rupees(r['earmarked_shortfall'])}."
                )
        frame(
            [
                {
                    k: r[k]
                    for k in (
                        "month",
                        "salary",
                        "net_side",
                        "commitments",
                        "personal",
                        "salary_surplus",
                        "investment_target",
                        "new_investments",
                        "cash_retained",
                        "input_sip",
                        "input_first_chit",
                        "input_second_chit",
                        "input_mf_sip",
                        "input_gold_sip",
                        "input_earmarked",
                        "earmarked_contribution",
                        "earmarked_shortfall",
                        "epf_contribution",
                        "eps",
                        "contribution_a",
                        "contribution_b",
                        "deficit",
                    )
                }
                for r in rows
            ]
        )
    elif page == 3:
        lines(
            rows,
            dict(
                home="Home",
                reserve="Reserve",
                diversified="Diversified",
                mid="Mid-Cap",
                fixed="Fixed",
                epf="EPF",
                additional_mf="Fund portfolio",
                existing_equity="Existing equities",
                additional_gold="Additional gold",
                travel="Travel fund",
            ),
        )
        st.caption("Projected balances by instrument at the end of the selected horizon.")
        instrument_rows = [{"Instrument": k, "Closing": end[k]} for k in e.A + e.B]
        if p.get("equity_ids"):
            instrument_rows.append(
                {
                    "Instrument": "Existing linked equities and ETFs",
                    "Closing": end["existing_equity"],
                }
            )
        frame(instrument_rows)
        if p.get("investment_target") is not None:
            metrics(
                [
                    ("Joint account investments", sum(r["new_investments"] for r in rows)),
                    ("Closing unallocated cash", end["cash"]),
                ]
            )
    elif page == 4:
        active = [
            r
            for r in records
            if r["life"] == "Active" and r["kind"] == "holding" and r["role"] != "Separate trading"
        ]
        st.markdown("#### Ledger allocation · includes pending records")
        if active:
            chart(
                go.Figure(
                    go.Pie(
                        labels=[r["category"] for r in active],
                        values=[r["value"] for r in active],
                        hole=0.64,
                        marker=dict(colors=COLORS, line=dict(color="#0f1929", width=3)),
                        textinfo="none",
                        sort=False,
                        hovertemplate="%{label} · %{percent}<br>₹%{value:,.2f}<extra></extra>",
                    )
                )
            )
            frame(
                [
                    dict(
                        asset=r["name"],
                        marked=r["value"],
                        cost=r["row"]["quantity"] * r["row"]["buy_price"],
                        source=r["status"],
                        asof=r["asof"],
                    )
                    for r in active
                ]
            )
        st.caption(
            "Historical snapshots preserve their original scope. Actual XIRR requires a verified statement in Current Assets."
        )
        if snapshots:
            lines(
                [dict(s, month=s["date"]) for s in sorted(snapshots, key=lambda s: s["date"])],
                dict(assets="Recorded assets", loans="Recorded loans"),
            )
        frame(tx)
    elif page == 5:
        lines(
            rows,
            dict(
                debt_payment="Bank payments",
                personal=p.get("recipient", "Personal loan"),
                existing_debt="Scheduled balance",
            ),
        )
    elif page == 6:
        metrics(
            [
                ("Builder payments", sum(r["booking_payment"] for r in rows)),
                ("Pre-EMI", sum(r["pre_emi"] for r in rows)),
                ("Foregone growth", end["opportunity"]),
            ]
        )
        st.caption(
            "Opportunity cost uses the weighted gross A return on early buyer cash until possession. Cash gap is measured at month open. Balances below are month-end."
        )
        frame(
            [
                {
                    k: r[k]
                    for k in (
                        "month",
                        "home_available",
                        "reserve",
                        "booking_payment",
                        "remaining",
                        "builder_credit",
                        "pre_emi",
                        "closing",
                        "refund",
                        "cancellation_loss",
                        "mortgage",
                        "home_emi",
                        "disposable",
                    )
                }
                for r in rows
                if r["month"] <= e.label(e.month(p["purchase"]) + p["delay"] + 12)
            ]
        )
    elif page == 7:
        progress("Verified emergency reserve", verified.get("Emergency", 0.0), p["reserve"])
        if verified.get("Emergency", 0.0) < p["reserve_low"]:
            st.warning(
                "Verified accessible reserves are below the minimum. Confirm bank balances before relying on projected liquidity."
            )
        first = next(
            (r["month"] for r in rows if r["reserve"] >= p["reserve"] - 0.005), "Outside horizon"
        )
        st.caption("First projected full funding · " + first)
        if p.get("member_budget"):
            member = p["member_budget"]
            metrics(
                [
                    ("Joint monthly contribution target", member["earmarked"]),
                    ("Emergency reserve", end["reserve"]),
                    ("Travel balance", end["travel"]),
                ]
            )
            st.caption(
                "The fixed joint contribution is funded before other new investments from available household cash. "
                "Edit the planned amount and dates in Monthly Salary Planner."
            )
            shortfall = sum(r["earmarked_shortfall"] for r in rows)
            if shortfall > 0.005:
                first_short = next(r["month"] for r in rows if r["earmarked_shortfall"] > 0.005)
                st.warning(
                    f"Projected contribution shortfall {money(shortfall)} across the horizon, first occurring {first_short}."
                )
        travel_target = p.get("travel_target")
        if travel_target:
            first_travel = next(
                (r["month"] for r in rows if r["travel"] >= travel_target - 0.005),
                "Outside horizon",
            )
            metrics(
                [
                    ("Travel milestone", travel_target),
                    ("First projected travel milestone", first_travel),
                ]
            )
            st.caption("Projected travel contributions continue after the milestone.")
        lines(
            rows,
            dict(
                reserve="Emergency",
                travel="Travel",
                home_available="Home available",
                reserve_draw="Emergency draw",
            ),
        )
    elif page == 8:
        lines(rows, dict(fixed="Restricted balance"))
        frame(
            [
                {"Maturity": r["month"], "Net retained (₹)": r["maturity"]}
                for r in rows
                if r["maturity"]
            ]
        )
    elif page == 9:
        lines(
            rows,
            dict(
                net="Nominal*",
                real="Real*",
                liquid="Available",
                restricted="Restricted",
                epf="EPF within restricted",
                debt="Known debt",
            ),
        )
        frame(annual(rows))
        frame(rows)
    elif page == 10:
        st.caption(
            "Illustrative real FIRE assets include diversified wealth, linked existing equity and ETFs, Mid-Cap and additional fund and gold investments. Home, reserves and locked wealth are excluded. No retirement withdrawals are executed."
        )
        target = p["fire_spend"] * 1200 / p["withdrawal"]
        for i, r in enumerate(rows):
            r["fire"] = (
                r["diversified"]
                + r["existing_equity"]
                + r["mid"]
                + r["additional_mf"]
                + r["additional_gold"]
            ) / (1 + p["inflation"] / 100) ** ((i + 1) / 12)
        metrics(
            [
                ("Target today", target),
                ("At horizon", end["fire"]),
                (
                    "First crossing",
                    next((r["month"] for r in rows if target and r["fire"] >= target), "None"),
                ),
            ]
        )
        for i, r in enumerate(rows):
            r["retirement"] = r["fire"] + r["epf"] / (1 + p["inflation"] / 100) ** ((i + 1) / 12)
        st.caption(
            "The retirement line adds inflation-adjusted EPF. Locked EPF stays outside the FIRE crossing test."
        )
        lines(rows, dict(fire="FIRE assets", retirement="With EPF", real="Real net*"))
    elif page == 12:
        st.caption(
            "Private exports include sensitive household data. Keep them offline. Amounts are INR. Stocks are closing balances, cash flows are monthly totals."
        )
        download("monthly-projection", rows)
        download("annual-projection", annual(rows))
        download("reconciliation", clean_records(records))
        download("transactions", tx)
        download("audit", history)
        st.markdown("#### Revision history · UTC")
        frame([{k: v for k, v in h.items() if k != "body"} for h in reversed(history)])
        if history:
            row = st.selectbox(
                "Inspect revision",
                list(reversed(history)),
                format_func=lambda h: f"{h['id']} · {h['kind']} · {h['ref']}",
            )
            st.json(json.loads(row["body"]), expanded=False)
        st.caption(
            "A month opens with the previous close. Positive surplus is allocated after the SIP, deficits use available cash, and uncovered amounts carry forward. Portfolio rates compound monthly. EPF uses monthly accrual with a March credit. Property and debt are recorded separately. See the annual and monthly files for every component."
        )
        frame(annual(rows))


def open_page(page):
    st.session_state["vault_page"] = PAGES[page]


def broker_view(records):
    positions = []
    for item in records:
        saved = item["meta"].get("broker_snapshot")
        if not saved or item["life"] != "Active" or item["role"] == "Separate trading":
            continue
        positions.append(
            dict(
                Holding=item["name"],
                Group="Funds" if item["category"] in market.FUNDS else "Stocks & ETFs",
                Date=saved["asof"],
                Units=saved["units"],
                Invested=saved["invested"],
                Value=saved["value"],
                Change=round(saved["value"] - saved["invested"], 2),
            )
        )
    if not positions:
        return
    st.markdown("#### Broker statements")
    st.caption(
        "Dated statement balances for the corresponding holdings in the household ledger. The statement subtotal covers these holdings."
    )
    tiles = []
    for group in ("Funds", "Stocks & ETFs", "Combined"):
        group_rows = [r for r in positions if group == "Combined" or r["Group"] == group]
        if not group_rows:
            continue
        invested = sum(r["Invested"] for r in group_rows)
        mark = sum(r["Value"] for r in group_rows)
        tiles.append(
            (
                "Statement subtotal" if group == "Combined" else group,
                rupees(mark),
                f"{rupees(invested)} invested · {rupees(mark - invested)} change",
                None,
            )
        )
    design.tiles(tiles)
    changes = go.Figure(
        go.Bar(
            x=[r["Change"] for r in positions],
            y=[r["Holding"] for r in positions],
            orientation="h",
            marker_color=[COLORS[0] if r["Change"] >= 0 else COLORS[4] for r in positions],
            customdata=[[r["Invested"], r["Value"]] for r in positions],
            hovertemplate="%{y}<br>Cost ₹%{customdata[0]:,.2f}<br>Statement ₹%{customdata[1]:,.2f}<br>Change ₹%{x:,.2f}<extra></extra>",
        )
    )
    changes.update_yaxes(visible=False)
    for r in positions:
        changes.add_annotation(
            x=0,
            xref="paper",
            y=r["Holding"],
            yshift=17,
            showarrow=False,
            font=dict(size=11, color="#c5d5ec"),
            xanchor="left",
            text=escape(r["Holding"]),
        )
    changes.update_layout(bargap=0.72)
    changes.update_xaxes(tickprefix="₹", nticks=5)
    st.caption("Change from invested amount · Statement values in INR")
    chart(changes, max(260, 52 * len(positions) + 60))
    frame(positions)
    if any(r["Units"] is None for r in positions):
        st.caption(
            "A blank unit count means only the statement value is known. Enter the full units in Current Assets to enable NAV-based valuation."
        )


def passbook_update(accounts):
    with st.expander("Update a passbook balance"):
        r = accounts[st.selectbox("EPF account", [0, 1], format_func=lambda i: accounts[i]["name"])]
        raw, meta = r["row"], r["meta"]
        if (
            r["life"] != "Active"
            or raw["quantity"] != 1
            or r["role"] != "EPF"
            or "Source changed" in r["review"]
        ):
            st.warning("Resolve this account in Current Assets before updating its passbook.")
            return
        st.caption(
            "Enter the full balance across all memberships, excluding pension. This replaces the stored balance and keeps the original cost and history."
        )
        with st.form(f"epf_statement_{r['id']}_{meta.get('revision', 0)}_{rec.fingerprint(raw)}"):
            balance = st.number_input(
                "New full EPF balance (₹)", min_value=0.0, value=None, format="%.2f"
            )
            asof = st.date_input("Statement date", value=None, max_value=date.today())
            confirm = st.checkbox("I checked the date and full balance against the passbook.")
            if st.form_submit_button("Confirm passbook update"):
                if not confirm or not asof or balance is None or asof.isoformat() < r["asof"]:
                    st.error("Confirm a balance and a date on or after the current statement.")
                elif asof.isoformat() == r["asof"] and balance == r["value"]:
                    st.info("This balance and date are already recorded.")
                else:
                    updated = {
                        k: v
                        for k, v in meta.items()
                        if k not in ("before", "after", "source", "revision", "passbook")
                    }
                    updated.update(
                        status="Verified",
                        life="Active",
                        role="EPF",
                        asof=asof.isoformat(),
                        notes="Household checked full EPF passbook balance excluding EPS.",
                    )
                    save(
                        "holding",
                        r["id"],
                        updated,
                        meta.get("revision", 0),
                        original=raw,
                        changes={"manual_price": round(balance, 2)},
                    )


def retirement_model(p, opening):
    cfg = p["epf"]
    years = list(range(1, 31))
    rates = sorted(
        {max(0, min(30, cfg["rate"] + delta * 0.5)) for delta in range(-6, 7)}
        | {e.EPF_REFERENCE_RATE, e.EPF_CONSERVATIVE_RATE}
    )
    z = []
    for rate in rates:
        variant = {**p, "epf": {**cfg, "rate": rate}}
        path = e.epf_path(variant, opening, 360)
        z.append([path[12 * y - 1]["epf"] / 1e5 for y in years])
    height = z[rates.index(cfg["rate"])][p["years"] - 1]
    fig = go.Figure(
        go.Surface(
            x=years,
            y=rates,
            z=z,
            showscale=False,
            colorscale=[[0, "#253c72"], [0.28, "#677ceb"], [0.6, "#4cdaca"], [1, "#f8de98"]],
            hovertemplate="Year %{x} · %{y:.2f}%<br>₹%{z:.2f} lakh<extra></extra>",
        )
    )
    fig.add_scatter3d(
        x=[p["years"]],
        y=[cfg["rate"]],
        z=[height],
        mode="markers",
        marker=dict(size=6, color="#fff9e9", line=dict(width=2, color="#19334f")),
        hovertemplate="Your plan · ₹%{z:.2f} lakh<extra></extra>",
        showlegend=False,
    )
    axis = dict(
        gridcolor="#344762",
        backgroundcolor="#101c2e",
        showbackground=True,
        zeroline=False,
        showspikes=False,
    )
    fig.update_layout(
        paper_bgcolor="#0f1929",
        height=420,
        margin=dict(l=0, r=0, b=0, t=10),
        font=dict(size=11, color="#cddcf3"),
        uirevision="retirement",
        scene=dict(
            xaxis=dict(**axis, title="Years"),
            yaxis=dict(**axis, title="Rate %"),
            zaxis=dict(**axis, title="", ticksuffix="L"),
            camera=dict(eye=dict(x=1.96, y=-2.06, z=1.35)),
            aspectratio=dict(x=1.25, y=1, z=0.92),
        ),
    )
    st.plotly_chart(
        fig,
        use_container_width=True,
        theme=None,
        config={"displaylogo": False, "scrollZoom": False},
    )
    with st.expander("Rate comparison table · ₹ lakh"):
        frame(
            [
                {
                    "Rate (%)": rate,
                    **{f"Year {y}": round(values[y - 1], 2) for y in (1, 5, 10, 15, 20, 25, 30)},
                }
                for rate, values in zip(rates, z)
            ]
        )


def retirement(p, records, opening):
    cfg = p.get("epf")
    if not cfg:
        st.info(
            "This scenario has no EPF contribution schedule. Verified balances stay flat. Load a linked household plan in Scenario Comparison."
        )
        frame(
            [
                {"Account": r["name"], "Balance": r["value"], "Date": r["asof"]}
                for r in records
                if r["category"] == "epf" and r["life"] == "Active"
            ]
        )
        return
    names = p.get("members", ["Partner A", "Partner B"])
    linked = {r["id"]: r for r in records if r["kind"] == "holding" and r["category"] == "epf"}
    if any(i not in linked for i in cfg["ids"]):
        st.warning("Review the EPF account links in Current Assets.")
        return
    accounts = [linked[i] for i in cfg["ids"]]
    opening_total = sum(r["value"] for r in accounts)
    design.hero(
        "Passbook balance",
        rupees(opening_total),
        "EPF savings · Pension excluded",
        [(names[i], rupees(r["value"])) for i, r in enumerate(accounts)],
        {names[i]: r["value"] for i, r in enumerate(accounts)},
        rupees,
    )
    st.caption(
        " · ".join(
            f"{names[i]} as of {r['asof'] or 'date pending'}" for i, r in enumerate(accounts)
        )
    )
    with st.expander("Passbook details and monthly updates"):
        for r in accounts:
            ev = r["meta"].get("passbook")
            st.write(r["name"], " · ", rupees(r["value"]))
            if ev:
                if "members" in ev:
                    st.caption(
                        "Member balances included once · " + " + ".join(map(rupees, ev["members"]))
                    )
                else:
                    st.caption(
                        f"Employee {rupees(ev['employee'])} · Employer {rupees(ev['employer'])}"
                    )
                st.caption(
                    f"Latest visible credit {ev['latest']} for {ev['wage']} · Employee {rupees(ev['last_employee'])} + employer {rupees(ev['last_employer'])} · EPS separate {rupees(ev['last_eps'])}"
                )
        st.caption(
            "Each new statement replaces one starting balance. The calculator skips that member’s projected deposits through the statement month. Earlier periods use the latest balance as a planning baseline."
        )
    passbook_update(accounts)
    if any(r["status"] != "Verified" for r in accounts):
        st.warning(
            "Check these statements in Current Assets. Verified-only forecasts skip unverified opening balances."
        )
    st.markdown("#### EPF projection")
    st.caption(
        "Try changes here. The dashboard, timeline and retirement charts use the same draft. Save it in Scenario Comparison to keep it."
    )
    cols = st.columns(2)
    for i, col in enumerate(cols):
        cfg["monthly"][i] = col.number_input(
            f"{names[i]} · monthly EPF (₹)",
            value=float(cfg["monthly"][i]),
            min_value=0.0,
            step=500.0,
            key=key(f"pf_amount_{i}"),
        )
    a, b = st.columns(2)
    number(cfg, "rate", "Annual interest assumption (%)", 0.0, 30.0, 0.25, a, "pf_")
    number(cfg, "step", "Yearly increase in deposits (%)", 0.0, 30.0, 0.5, b, "pf_")
    st.caption(
        f"Reference {e.EPF_REFERENCE_RATE:g}% (approved FY 2025–26 rate) · "
        f"Conservative {e.EPF_CONSERVATIVE_RATE:g}%. Future rates remain assumptions. "
        "[Government confirmation](https://www.pib.gov.in/PressReleasePage.aspx?PRID=2311968)"
    )
    with st.expander("Pension and contribution dates"):
        number(
            cfg, "pension", f"{names[1]} · separate monthly EPS (₹)", 0.0, None, 100.0, prefix="pf_"
        )
        when(cfg, "start", "First contribution month", prefix="pf_")
        when(cfg, "end", "Final contribution month (optional)", prefix="pf_", optional=True)
        st.caption(
            "Blank end date assumes contributions throughout the projection. With a stop date, the calculator still models interest after deposits stop."
        )
    p["years"] = st.slider("Projection years", 1, 30, int(p["years"]), key=key("pf_years"))
    path = e.epf_path(p, opening, 12 * p["years"])
    amount = sum(cfg["monthly"])
    st.caption(
        f"From {cfg['start']} · {rupees(amount)} monthly EPF + {rupees(cfg['pension'])} separate EPS. {names[0]}’s full monthly contribution is assumed to go to EPF. Take-home pay is unchanged."
    )
    completed = e.month(market.today().isoformat()[:7]) - e.month(p["start"])
    if 0 < completed <= 360:
        current = e.epf_path(p, opening, completed)[-1]
        st.info(
            f"Estimated through {current['month']} · {rupees(current['epf'])} in EPF. This estimate advances each completed month. Confirm actual credits with your passbooks."
        )
    else:
        st.caption(
            "The monthly estimate advances after each completed plan month. Passbook balances update only after reconciliation."
        )
    paid = interest = 0.0
    for row in path:
        paid += row["epf_contribution"]
        interest += row["epf_interest"]
        row["capital"] = row["epf"] - interest
        row["credited"] = interest
    end = path[-1]
    total = end["epf"]
    conservative = e.epf_path(e.scenarios(p)["Conservative"], opening, len(path))[-1]["epf"]
    design.tiles(
        [
            (f"EPF · {end['month']}", money(total), rupees(total), None),
            (
                "New contributions",
                money(paid),
                f"{len(path)} months modelled",
                paid / total if total else 0,
            ),
            (
                "Interest credited",
                money(interest),
                f"{rupees(end['epf_accrued'])} pending",
                interest / total if total else 0,
            ),
        ]
    )
    st.caption(
        f"At the same horizon, EPF in the conservative {e.EPF_CONSERVATIVE_RATE:g}% scenario is {rupees(conservative)}."
    )
    st.caption(
        "Interest accrues on each monthly opening balance and compounds at the March year-end. The estimate starts in January 2027. It omits earlier unposted interest, EPS, withdrawals and tax. Future rates can change."
    )
    view = st.radio(
        "Chart view",
        ["Growth", "By member", "3D comparison"],
        horizontal=True,
        label_visibility="collapsed",
        key="epf_chart",
    )
    if view == "Growth":
        fig = go.Figure()
        for field, name, color in [
            ("capital", "Opening + deposits", COLORS[1]),
            ("credited", "Interest", COLORS[0]),
        ]:
            fig.add_scatter(
                x=[r["month"] for r in path],
                y=[r[field] for r in path],
                line=dict(width=2, color=color),
                stackgroup="savings",
                name=name,
                hovertemplate="₹%{y:,.2f}",
            )
        chart(fig)
    elif view == "By member":
        lines(path, dict(epf_a=names[0], epf_b=names[1], epf="Together"))
    else:
        st.caption(
            "Drag to rotate. The white point marks your draft. Height shows EPF in ₹ lakh across 30 years and different rates."
        )
        retirement_model(p, opening)
    with st.expander("When would EPF reach my target?"):
        target = st.number_input(
            "Target EPF balance (₹)", min_value=1.0, value=None, step=100000.0, key=key("epf_goal")
        )
        if target:
            crossing = next((r["month"] for r in path if r["epf"] >= target), None)
            if opening_total >= target and all(r["status"] == "Verified" for r in accounts):
                st.success("The latest balances already cover this target.")
            elif crossing:
                st.success(f"First projected month at or above {money(target)} · {crossing}")
            else:
                st.caption(f"Projected gap in {end['month']} · {rupees(target - total)}")
            progress("Projected coverage", total, target)
    st.markdown("#### Monthly projection")
    ledger = [
        {
            "Month": r["month"],
            "EPF deposit": r["epf_contribution"],
            "Interest credited": r["epf_interest"],
            "Closing EPF": r["epf"],
            names[0] + " EPF": r["epf_a"],
            names[1] + " EPF": r["epf_b"],
            "Pending interest": r["epf_accrued"],
            "EPS excluded": r["eps"],
        }
        for r in path
    ]
    frame(ledger, height=335)
    download("epf-projection", ledger)


def open_intelligence(view="Ask adviser"):
    open_page(14)
    st.session_state["agent_view"] = view


def intelligence_overview(ctx, compact=False):
    month = agent.current_month(ctx)
    items = agent.checkins(ctx, month)
    done = sum(item["actual"] is not None for item in items)
    priorities = agent.insights(ctx)
    row = agent.monthly_row(ctx, month)
    design.intelligence_panel(
        month,
        done,
        len(items),
        money(row["new_investments"]),
        priorities[0] if priorities else None,
    )
    if compact:
        a, b = st.columns(2)
        a.button(
            "Open Vault Intelligence",
            type="primary",
            key="jump_adviser",
            on_click=open_intelligence,
            use_container_width=True,
        )
        b.button(
            "Monthly check-ins",
            key="jump_checkins",
            on_click=open_intelligence,
            args=("Monthly check-ins",),
            use_container_width=True,
        )
        return
    if priorities:
        st.markdown("#### Financial priorities")
        for item in priorities:
            with st.container(border=True):
                text, action = st.columns([3, 1])
                text.markdown(f"**{item['title']}**")
                text.caption(item["detail"])
                action.button(
                    "Review",
                    key=f"agent_review_{item['key']}",
                    on_click=open_page,
                    args=(item["page"],),
                    use_container_width=True,
                )
    else:
        st.success("No material review items in the current saved plan.")


def intelligence_chat(ctx):
    st.caption(
        "Ask about your saved household financial plan. Calculations use the Vault engine and linked prices."
    )
    history = st.session_state.setdefault("agent_chat", [])
    for question, reply in history:
        with st.chat_message("user"):
            st.write(question)
        with st.chat_message("assistant"):
            st.markdown(reply)
    prompts = (
        "20-year projection",
        "Loan payoff gap",
        "What if salary drops by 10%?",
        "Home funding",
    )
    selected = None
    for col, prompt in zip(st.columns(2) + st.columns(2), prompts):
        if col.button(prompt, key=f"agent_prompt_{prompt}", use_container_width=True):
            selected = prompt
    typed = st.chat_input("Ask about your finances", key="agent_question")
    question = typed or selected
    if question:
        try:
            answer = agent.answer(ctx, question)
        except (ValueError, KeyError, ArithmeticError):
            answer = "The current plan lacks some inputs for this calculation. Review its saved assumptions."
        st.session_state["agent_chat"] = [*history, (question, answer)][-20:]
        st.rerun()
    if history and st.button("Clear conversation", key="agent_clear"):
        st.session_state["agent_chat"] = []
        st.rerun()


def intelligence_checkins(ctx):
    st.markdown("#### Confirm actual amounts together")
    st.caption(
        "Select all items you can verify and enter the actual amounts, including zero when a payment was missed. Confirmations are dated evidence for comparison with your plan."
    )
    current = agent.current_month(ctx)
    options = [row["month"] for row in ctx["rows"] if row["month"] <= current]
    month = st.selectbox(
        "Review month", options, index=len(options) - 1, key="agent_month"
    )
    items = agent.checkins(ctx, month)
    if not items:
        st.info("No planned cash-flow items for this month.")
        return
    upcoming = month > agent.today().strftime("%Y-%m")
    done = sum(x["actual"] is not None for x in items)
    metrics(
        [
            ("Confirmed", f"{done}/{len(items)}"),
            (
                "Differences",
                str(sum(x["status"] == "Review difference" for x in items)),
            ),
        ]
    )
    if upcoming:
        st.info(
            "This plan starts in a future month. You can review its expected amounts now and confirm actual credits once the month starts."
        )
    table = pd.DataFrame(
        [
            {
                "Confirm": False,
                "Item": x["label"],
                "Expected (₹)": x["expected"],
                "Actual (₹)": x["actual"],
                "Status": x["status"],
            }
            for x in items
        ]
    )
    table["Actual (₹)"] = pd.to_numeric(table["Actual (₹)"], errors="coerce")
    with st.form(f"agent_confirm_{month}"):
        edited = st.data_editor(
            table,
            hide_index=True,
            use_container_width=True,
            disabled=["Item", "Expected (₹)", "Status"] if not upcoming else True,
            column_config={
                "Confirm": st.column_config.CheckboxColumn("Confirm"),
                "Actual (₹)": st.column_config.NumberColumn(
                    "Actual (₹)", min_value=0.0, format="%.2f"
                ),
            },
            key=f"agent_editor_{month}",
        )
        submit = st.form_submit_button(
            "Save selected confirmations", disabled=upcoming, use_container_width=True
        )
    if submit:
        chosen = {
            item["key"]: float(edited.iloc[index]["Actual (₹)"])
            for index, item in enumerate(items)
            if edited.iloc[index]["Confirm"]
        }
        if not chosen:
            st.info("Select at least one check-in.")
        else:
            try:
                count = agent.confirm_checkins(
                    ctx, month, chosen, st.session_state.get("user", "Household")
                )
                st.session_state["saved_message"] = (
                    f"{count} confirmation(s) saved. Review any differences below."
                )
                st.rerun()
            except ValueError as err:
                st.warning(str(err))
            except Exception:
                st.error("The confirmations could not be saved. Reload and try again.")


def intelligence_telegram(saved):
    st.markdown("#### Telegram alerts and private check-ins")
    st.caption(
        "The notification worker checks for your confirmations and sends one monthly reminder. Forward bank credit or debit alerts to the bot for confirmation. Direct bank feeds require a separate authorized connection."
    )
    worker_status = telegram.cloud_worker_status()
    if worker_status["available"]:
        st.success("The cloud notification worker is online independently of your device.")
    elif worker_status["last_run"]:
        st.warning("The cloud notification worker has missed its latest check. Review the hosting service.")
    status = telegram.status()
    if status["paired"]:
        design.tiles(
            [
                (
                    "Connected bot",
                    "@" + status["username"],
                    "Private paired chat",
                    None,
                ),
                (
                    "Monthly review",
                    f"Day {status['review_day']}",
                    "Reminder date",
                    None,
                ),
                (
                    "Background worker",
                    "Checked" if status.get("last_run") else "Awaiting run",
                    status.get("last_run") or "No check received yet",
                    None,
                ),
            ]
        )
        if status.get("last_error"):
            st.warning(status["last_error"])
        st.caption("Telegram verification commands: /testalert, /testconfirm and /ask 20-year projection.")
        if any(status.get(key) for key in ("last_alert_test", "last_confirmation_test", "last_adviser_reply")):
            st.caption("Latest worker responses · " + " · ".join(
                f"{label}: {status[key]}" for label, key in (
                    ("Alert test", "last_alert_test"),
                    ("Confirmation test", "last_confirmation_test"),
                    ("Adviser", "last_adviser_reply"),
                ) if status.get(key)
            ))
        st.caption(
            "Financial amounts in Telegram are "
            + ("enabled." if status["share_details"] else "disabled.")
        )
        a, b = st.columns(2)
        if a.button(
            "Send test message", use_container_width=True, key="agent_test_telegram"
        ):
            try:
                telegram.send_test()
                st.success("Test message sent to your paired chat.")
            except ValueError as err:
                st.warning(str(err))
        if b.checkbox("Confirm disconnect", key="agent_disconnect_confirm"):
            if st.button("Disconnect Telegram", key="agent_disconnect"):
                telegram.disconnect()
                st.rerun()
        st.caption(
            "The separate notification worker needs an online host for scheduled reminders."
        )
        return
    if not saved:
        st.info("Save the Household scenario before connecting a notification channel.")
        return
    pending = st.session_state.get("agent_pair")
    if pending:
        st.write(
            "Open your bot in Telegram and tap Start using the one-time pairing link."
        )
        st.link_button(
            "Open private Telegram pairing",
            f"https://t.me/{pending['username']}?start={pending['nonce']}",
        )
        a, b = st.columns(2)
        if a.button("Complete pairing", type="primary", key="agent_pair_done"):
            try:
                opts = st.session_state["agent_pair_options"]
                if telegram.complete_pair(pending, *opts):
                    st.session_state.pop("agent_pair", None)
                    st.session_state.pop("agent_pair_options", None)
                    st.session_state["saved_message"] = (
                        "Telegram is paired. Send a test message to verify delivery."
                    )
                    st.rerun()
                else:
                    st.info(
                        "Waiting for you to tap Start in the private Telegram chat."
                    )
            except ValueError as err:
                st.warning(str(err))
            except Exception:
                st.error("Pairing could not be saved. Please retry.")
        if b.button("Cancel pairing", key="agent_pair_cancel"):
            st.session_state.pop("agent_pair", None)
            st.session_state.pop("agent_pair_options", None)
            st.rerun()
        return
    st.markdown(
        "1. Open [@BotFather](https://t.me/BotFather) and create a dedicated bot with `/newbot`.\n2. Paste the token into the private field below.\n3. Open the one-time link to verify your chat."
    )
    with st.form("agent_pair_form", clear_on_submit=True):
        token = st.text_input("BotFather token", type="password")
        review_day = st.number_input(
            "Monthly review day", min_value=1, max_value=28, value=28, step=1
        )
        share = st.checkbox(
            "Include amounts and adviser answers in my Telegram chat", value=False
        )
        pair = st.form_submit_button("Start secure pairing", use_container_width=True)
    if pair:
        try:
            st.session_state["agent_pair"] = telegram.begin_pair(token)
            st.session_state["agent_pair_options"] = (review_day, share)
            st.rerun()
        except ValueError as err:
            st.warning(str(err))


def render_vault_intelligence(ctx):
    intelligence_overview(ctx)
    view = st.radio(
        "Vault Intelligence workspace",
        ("Ask adviser", "Monthly check-ins", "Telegram & alerts"),
        key="agent_view",
        horizontal=True,
        label_visibility="collapsed",
    )
    if view == "Ask adviser":
        intelligence_chat(ctx)
    elif view == "Monthly check-ins":
        intelligence_checkins(ctx)
    else:
        intelligence_telegram(ctx["revision"] is not None)


def render():
    design.header()
    page = PAGES.index(
        st.selectbox("Workspace", PAGES, key="vault_page", label_visibility="collapsed")
    )
    if st.session_state.get("last_page") != page:
        st.session_state["tables"] = {}
        st.session_state["last_page"] = page
    try:
        holdings, loans, tx, history, snapshots = rec.snapshot()
        rev = rec.latest(history)
        records = rec.inventory(holdings, loans, tx, rev)
        if "family_plan" not in st.session_state:
            saved = rev.get(("scenario", "Household"))
            st.session_state["family_plan"] = (
                deepcopy(saved["plan"]) if saved else new_plan(records)
            )
    except Exception:
        st.error(
            "Could not read the private ledger or plan. Check storage and private configuration."
        )
        return
    if "saved_message" in st.session_state:
        st.success(st.session_state.pop("saved_message"))
    p = st.session_state["family_plan"]
    saved_household = rev.get(("scenario", "Household"))
    summary_plan = saved_household["plan"] if saved_household else p
    verified = rec.projection_inputs(records)
    nav_base = verified["mid_nav_sources"]
    equity_base = verified["equity_sources"]
    nav_ids = set(p.get("mid_nav_ids", []))
    equity_ids = set(p.get("equity_ids", []))
    if page in (0, 9, 14):
        nav_ids.update(summary_plan.get("mid_nav_ids", []))
        equity_ids.update(summary_plan.get("equity_ids", []))
    if page == 11:
        for (kind, _), saved in rev.items():
            if kind == "scenario":
                nav_ids.update(saved["plan"].get("mid_nav_ids", []))
                equity_ids.update(saved["plan"].get("equity_ids", []))
    if page == 3:
        nav_ids.update(
            ref
            for ref, item in nav_base.items()
            if item["valid"] and item["active"] and not item["changed"]
        )
        equity_ids.update(
            ref
            for ref, item in equity_base.items()
            if item["valid"] and item["included"] and not item["changed"]
        )
    linked_ids = nav_ids | equity_ids
    projection_pages = (0, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 14)
    if linked_ids and page in projection_pages:
        market_base = {**nav_base, **equity_base}
        with st.spinner("Checking linked market prices…"):
            market_current = market.projection_market_sources(records, market_base, linked_ids)
        verified["mid_nav_sources"] = {ref: market_current[ref] for ref in nav_base}
        verified["equity_sources"] = {ref: market_current[ref] for ref in equity_base}
    total = rec.totals(records, False)
    pending = sum(r["life"] == "Active" and r["status"] != "Verified" for r in records)
    st.sidebar.caption("Shared Turso" if db.backend_name() == "turso" else "Local SQLite")
    st.sidebar.caption(
        "Changes to the plan remain in this session until saved in Scenario Comparison."
    )
    st.subheader(PAGES[page])
    if page in (9, 14):
        projection_data_watch(rec.fingerprint([holdings, loans, tx, history, snapshots]))
    if linked_ids and page in projection_pages:
        if page in (9, 14):
            with st.expander("Linked market valuation sources"):
                linked_market_watch(records, market_base, market_current, nav_ids, equity_ids)
        elif p.get("mid_nav_ids") or p.get("equity_ids") or page == 11:
            linked_market_watch(records, market_base, market_current, nav_ids, equity_ids)
    if page in (0, 14):
        ctx = agent.make_context(
            summary_plan, records, verified, rev,
            saved_household["revision"] if saved_household else None,
        )
        if page == 14:
            render_vault_intelligence(ctx)
            return
        design.dashboard(records, total, rupees)
        intelligence_overview(ctx, compact=True)
        with st.container():
            for col, idx, title in zip(
                st.columns(3), (13, 4, 3), ("EPF", "Portfolio", "Investments")
            ):
                col.button(
                    title,
                    key=f"jump_{idx}",
                    on_click=open_page,
                    args=(idx,),
                    use_container_width=True,
                )
        st.button(
            "1, 10, 15 & 20-year projections",
            key="jump_projection_summary",
            on_click=open_page,
            args=(9,),
            use_container_width=True,
        )
    if page == 4:
        st.caption(
            "One household portfolio includes all active reconciled holdings, including family-owned investments. Recorded ownership follows the original statements."
        )
        broker_view(records)
        member = p.get("member_budget") or {}
        split = member.get("mf_sip_breakdown", [])
        if split:
            st.markdown("#### Planned mutual fund contributions")
            st.caption(
                "Provisional monthly amounts from the household plan. Confirm against the actual fund mandates in a future reconciliation."
            )
            frame(
                [
                    {
                        "Fund": item["label"],
                        "Monthly SIP (₹)": item["monthly"],
                        "Through": member.get("mf_sip_end") or "Open",
                    }
                    for item in split
                ]
            )
    if page in (0, 1, 4):
        verified_count = sum(r["life"] == "Active" and r["status"] == "Verified" for r in records)
        accessible = sum(verified.get(k, 0.0) for k in ("Cash", "Emergency", "Home"))
        if page != 0:
            st.caption("CURRENT   /   Stored marks · excludes closed holdings and separate trading")
            metrics(
                [
                    ("Recorded assets", total["assets"]),
                    ("Recorded debt", total["Loan"] + total["Personal loan"]),
                    ("Recorded net", total["net"]),
                    ("Verified accessible", accessible if verified_count else "Pending"),
                ]
            )
        else:
            st.caption(
                f"Verified accessible · {money(accessible) if verified_count else 'pending'} · Closed assets and separate trading excluded"
            )
        subtotal = money(verified["net"]) if verified_count else "pending"
        st.caption(
            f"{pending} active records to verify · Verified net subtotal {subtotal}. Reported commitments are excluded until recorded."
        )
        if page != 0:
            market_panel(records, total, page)
        mid = [r for r in records if r["role"] == "Mid-Cap" and r["life"] == "Active"]
        if (
            mid
            and p["reported"]
            and not all(r["meta"].get("positions") for r in mid)
            and (
                abs(sum(r["value"] for r in mid) - p["mid"]) > 0.01
                or abs(sum(r["row"]["quantity"] for r in mid) - p["direct"] - p["regular"]) > 0.0001
            )
        ):
            st.warning(
                "Mid-Cap units or value differ from the report. Reconcile the Direct and Regular statements before using the ledger mark."
            )
        if (
            abs(
                sum(
                    (r["row"]["emi"] or 0.0)
                    for r in records
                    if r["role"] == "Loan" and r["life"] == "Active"
                )
                - p["emi"]
            )
            > 0.01
        ):
            st.warning(
                f"Budgeted EMI {rupees(p['emi'])} differs from the loan records. Check the statements in Current Assets."
            )
        if page == 1:
            review(records, tx, rev, p)
            tools.add_records(records)
            tools.transaction_entry(records, tx)
            return
    if page == 0:
        st.markdown("#### Wealth projection")
        p["years"] = st.slider("Years from January 2027", 1, 30, int(p["years"]), key=key("years"))
    if page not in (4, 13):
        with st.expander("Projection assumptions and coverage"):
            if p.get("epf"):
                st.caption(
                    "EPF is included once in restricted wealth. Pension and pending interest stay outside projected assets."
                )
            if p["reported"]:
                st.caption(
                    "User Reported · salary total and Mid-Cap mark. Estimated · salary split, costs and fixed income. Pending Verification · loan closure and chit terms."
                )
            st.caption(
                "Projected · "
                + (
                    "reported Mid-Cap and fixed starting values replace those ledger roles"
                    if p["reported"]
                    else "verified opening balances only"
                )
                + ". Other unverified assets are excluded. Values can fall."
            )
            if p.get("fixed_ids") and p["reported"] and page in (0, 9, 12):
                st.caption(
                    "Fixed income uses individual certificate dates and stored values. Restricted proceeds are excluded from home and emergency funding."
                )
        if p["detailed"] and any(
            loan.get("source_id")
            and loan["include"]
            and not any(
                r["kind"] == "liability"
                and r["id"] == loan["source_id"]
                and r["life"] == "Active"
                and r["role"] == "Loan"
                and r["status"] == "Verified"
                and r["value"] == loan["balance"]
                for r in records
            )
            for loan in p["loans"]
        ):
            st.warning(
                "Simulated loan inputs include an unverified, changed or inactive source. Refresh or confirm draft balances in Debt Elimination."
            )
        if p["release"] and not p["detailed"]:
            st.caption("Assumed loan release after " + p["target_close"] + " · unverified")
    try:
        if page == 13:
            retirement(p, records, verified)
            return
        if page == 2:
            salary(p)
        elif page == 3:
            playground(p, verified)
        elif page == 5:
            debt(p, records)
        elif page == 6:
            home(p)
        elif page == 7:
            st.caption(
                "Reserve is funded first from A. Household deficits can draw it down. Booking and closing costs cannot."
            )
            grid(p, dict(reserve_low="Minimum reserve", reserve="Protected target"), 2)
            p["travel_target"] = st.number_input(
                "Travel fund milestone (₹)",
                min_value=0.0,
                value=float(p["travel_target"]) if p.get("travel_target") is not None else None,
                step=10000.0,
                key=key("travel_target"),
                help="Contributions continue after this milestone.",
            )
        elif page == 8:
            fixed(p, records)
        elif page == 10:
            number(p, "fire_spend", "Desired monthly spending today")
            number(p, "withdrawal", "Illustrative withdrawal rate (%)", 0.1, 100.0, 0.1)
        elif page == 11:
            comparison(p, verified, rev, records)
            return
        elif page == 9:
            render_projection_summary(
                summary_plan,
                verified,
                records,
                total,
                saved_household["revision"] if saved_household else None,
            )
            timeline_title = (
                "Detailed timeline · current working draft"
                if saved_household and p != summary_plan
                else "Detailed annual and monthly timeline"
            )
            with st.expander(timeline_title):
                rows = e.project(p, verified)
                results(page, p, rows, records, history, tx, snapshots, verified)
            return
        rows = e.project(p, verified)
        results(page, p, rows, records, history, tx, snapshots, verified)
        if page == 2:
            tools.cashflow_history()
        elif page == 4:
            tools.portfolio_targets(records, rows[0]["contribution_b"])
            with st.expander("Market scanner"):
                tools.stock_scanner()
        elif page == 10:
            st.markdown("#### Recorded net worth milestones")
            tools.net_worth_goals(total["net"])
        if page == 0:
            market_panel(records, total, page)
    except (ValueError, TypeError, OverflowError, KeyError) as ex:
        msg = str(ex) if isinstance(ex, ValueError) and ex.__traceback__ else ""
        st.error(
            msg
            if msg and len(msg) < 110 and not any(x in msg for x in ("'", "/", "<"))
            else "Check month formats, amounts and required fields. The projection is paused."
        )
