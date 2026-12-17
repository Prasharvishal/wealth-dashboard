"""Ledger entry and portfolio tools within the household workspace."""

from datetime import date, datetime
import json
import math

import pandas as pd
import streamlit as st

import db
import scan_engine
from parse_entry import parse_entry


def stock_scanner():
    st.markdown("##### 🔎 Stock scanner — Codex-081 quantitative screen")
    st.caption(
        "Nifty 500 quality/growth screen + Smallcap-250 satellite experiment · "
        "**advisory only, two-stage**: this screen shortlists → ask Claude for "
        "the judgment pass (news · governance · thesis) before any buy."
    )

    # --- In-app "Scan the market now" -------------------------------------
    # Server-side scan in this app's own process (outbound HTTP only via
    # scan_engine.py — no new credentials/ports/daemons). Writes to the SAME
    # app_state "scanner" key the Mac's weekly regen pushes to; last-writer-
    # wins is intended, both carry timestamps so it's always clear which one
    # is showing. 6h anti-fidget gate: fundamentals move quarterly, the list
    # shouldn't churn — an override checkbox un-gates it for genuine needs.
    _scanner_pre = db.get_app_state("scanner")
    _last_scan_at = db.get_app_state("scanner_last_scan_at").get("ts")
    _newest_ts = _last_scan_at or _scanner_pre.get("generated") or _scanner_pre.get("_updated")
    _gate_active = False
    _gate_reason = ""
    if _newest_ts:
        _parsed_ts = None
        for _fmt in (None, "%d %b %Y · %H:%M IST"):
            try:
                _parsed_ts = (
                    datetime.fromisoformat(_newest_ts)
                    if _fmt is None
                    else datetime.strptime(_newest_ts, _fmt)
                )
                break
            except Exception:
                continue
        if _parsed_ts is not None:
            _age_h = (datetime.now(_parsed_ts.tzinfo) - _parsed_ts).total_seconds() / 3600.0
            if _age_h < 6:
                _gate_active = True
                _gate_reason = (
                    f"Last scan was {_age_h:.1f}h ago — fundamentals move "
                    "quarterly, the list shouldn't churn. Gated for 6h."
                )

    _col_btn, _col_override = st.columns([3, 2])
    with _col_override:
        _override = st.checkbox("Override 6h gate (genuine need only)", key="scanner_override_gate")
    _disabled = _gate_active and not _override
    with _col_btn:
        _scan_clicked = st.button(
            "🔄 Scan the market now (~5–8 min)", disabled=_disabled, key="scan_now_btn"
        )
        if _disabled:
            st.caption(_gate_reason)

    if _scan_clicked:
        _progress_bar = st.progress(0)
        _status_box = st.status("Starting scan…", expanded=True)

        def _progress_cb(done, total, phase):
            pct = min(1.0, done / total) if total else 0.0
            try:
                _progress_bar.progress(pct)
                _status_box.update(label=f"{phase} ({done}/{total})")
            except Exception:
                pass  # progress widgets are best-effort, never fail the scan

        # v1.1 "what changed": read the previous scanner state BEFORE we
        # overwrite it, so scan_engine can diff old vs new symbol lists.
        _prev_scanner_for_diff = db.get_app_state("scanner")
        _result = scan_engine.run_scan(
            progress_cb=_progress_cb, prev_scanner=_prev_scanner_for_diff
        )

        if _result.get("status") == "ok":
            _status_box.update(label="Scan complete.", state="complete")
            _to_save = {
                k: _result[k]
                for k in ("generated", "spec", "core", "smallcap", "stats", "changes", "source")
            }
            db.set_app_state("scanner", _to_save)
            db.set_app_state("scanner_last_scan_at", {"ts": _result["generated"]})
            st.rerun()
        elif _result.get("status") == "rate_limited":
            _status_box.update(label="Rate-limited — aborted.", state="error")
            st.warning(
                f"⚠ Yahoo throttled the scan at {_result.get('scanned_n', '?')} of "
                f"{_result.get('total_n', '?')} symbols — partial results NOT saved; "
                "the Mac's weekly scan remains canonical; try again later or ask "
                "Claude to run it locally."
            )
        else:
            _status_box.update(label="Scan failed.", state="error")
            st.error(
                f"Scan error: {_result.get('error', 'unknown error')} — "
                "nothing was saved; the existing scan (if any) is unchanged."
            )

    # v1.1 display helpers — PE traffic light + extension gauge. DISPLAY
    # GUIDANCE ONLY: these bands are not gates and never affect what passes
    # the screen or how it's scored; they just help the judgment pass.
    def _pe_light(pe):
        if pe is None:
            return "—"
        if pe < 40:
            return f"🟢 {pe:.1f}"
        if pe <= 70:
            return f"🟠 {pe:.1f}"
        return f"🔴 {pe:.1f}"

    def _ext_gauge(ext):
        if ext is None:
            return "—"
        s = f"{'+' if ext >= 0 else ''}{ext:.1f}%"
        if ext <= 15:
            return s
        if ext <= 35:
            return f"🟠 {s}"
        return f"🔴 {s}"

    def _changes_banner(changes, universe_label, new_key, dropped_key):
        if not changes:
            return None
        new_syms = changes.get(new_key) or []
        dropped_syms = changes.get(dropped_key) or []
        prev_gen = changes.get("prev_generated")
        if not prev_gen:
            return None  # first v1.1 run — nothing to compare against yet
        if not new_syms and not dropped_syms:
            return f"no changes since {prev_gen} — stability is the norm; a change IS the signal"
        parts = []
        if new_syms:
            parts.append(f"➕ NEW: {', '.join(new_syms)}")
        if dropped_syms:
            parts.append(f"➖ DROPPED: {', '.join(dropped_syms)}")
        return f"since last scan ({prev_gen}): " + " · ".join(parts)

    _scanner = db.get_app_state("scanner")
    _core = _scanner.get("core") or []
    _small = _scanner.get("smallcap") or []
    if not _core and not _small:
        st.info(
            "No scan on file yet — the Sentinel dashboard pushes this at each "
            "regeneration (`dt_system/dashboard_update.py`), or use the button above."
        )
    else:
        _gen = _scanner.get("generated") or _scanner.get("_updated") or "?"
        _spec = _scanner.get("spec")
        _source_label = "in-app scan" if _scanner.get("source") == "app" else "Mac weekly scan"
        st.caption(
            f"Scanned **{_gen}** · source: **{_source_label}**"
            + (f" · spec: {_spec}" if _spec else "")
        )
        _changes = _scanner.get("changes") or {}
        _core_banner = _changes_banner(_changes, "CORE", "core_new", "core_dropped")
        _small_banner = _changes_banner(_changes, "SMALLCAP", "small_new", "small_dropped")
        if _core_banner or _small_banner:
            _lines = [
                line
                for line in (
                    (f"CORE — {_core_banner}" if _core_banner else None),
                    (f"SMALLCAP — {_small_banner}" if _small_banner else None),
                )
                if line
            ]
            st.caption("🔀 " + "  ·  ".join(_lines))
        st.caption(
            "PE traffic light (🟢<40 · 🟠40–70 · 🔴>70) is display guidance only, "
            "not a gate — 🔴 expensive: demand exceptional growth; price matters "
            'even for great companies. "vs 200d" extension (🟠15–35% · 🔴>35%) is '
            "also display-only — 🔴 very extended: patient money waits for a pullback."
        )
        _stats = _scanner.get("stats") or {}
        if _core:
            st.markdown(
                f"**CORE** · Nifty 500 · "
                f"{_stats.get('core_passed', '?')}/{_stats.get('core_universe', 500)} "
                f"passed all quality gates — top 15 shown"
            )
            _core_rows = [
                {
                    "Sym": r.get("sym"),
                    "Name": r.get("name"),
                    "Sector": r.get("sector"),
                    "Price": f"₹{float(r.get('price') or 0):,.2f}",
                    "ROE %": r.get("roe_pct"),
                    "Rev gr %": r.get("rev_g_pct"),
                    "Earn gr %": r.get("earn_g_pct"),
                    "D/E": r.get("de"),
                    "RS 6m %": r.get("rs6m_pct"),
                    "PE": _pe_light(r.get("pe")),
                    "PB": (r.get("pb") if r.get("pb") is not None else "—"),
                    "vs 200d": _ext_gauge(r.get("ext_pct")),
                    "Score": r.get("score"),
                }
                for r in _core[:15]
            ]
            st.dataframe(pd.DataFrame(_core_rows), use_container_width=True, hide_index=True)
        st.markdown(
            f"🧪 **SMALLCAP SATELLITE** · Smallcap 250 · "
            f"{_stats.get('small_passed', '?')}/{_stats.get('small_universe', 250)} "
            f"passed · EXPERIMENT: low prior, ₹25k total cap, ₹5–10k/name, "
            f"kill line −30%/name, graded at N=10"
        )
        if _small:
            _small_rows = [
                {
                    "Sym": r.get("sym"),
                    "Name": r.get("name"),
                    "Sector": r.get("sector"),
                    "Price": f"₹{float(r.get('price') or 0):,.2f}",
                    "ROE %": r.get("roe_pct"),
                    "Rev gr %": r.get("rev_g_pct"),
                    "RS 6m %": r.get("rs6m_pct"),
                    "PE": _pe_light(r.get("pe")),
                    "PB": (r.get("pb") if r.get("pb") is not None else "—"),
                    "vs 200d": _ext_gauge(r.get("ext_pct")),
                    "Score": r.get("score"),
                }
                for r in _small
            ]
            st.dataframe(pd.DataFrame(_small_rows), use_container_width=True, hide_index=True)
        else:
            st.caption(
                "Nothing passed the smallcap gates this scan — correct behaviour, "
                "not a bug. The gates stay put."
            )
        st.warning(
            "⚠ **Two-stage discipline**: these are quantitative candidates, NOT "
            "recommendations. Every name needs the judgment pass — news, "
            "governance, thesis — via Claude before any order goes in."
        )


def _has_table(name):
    return bool(
        db.query_one("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (name,))
    )


def _submitted(label):
    st.session_state["saved_message"] = label
    st.rerun()


def add_records(records):
    """Add a missing holding or liability for reconciliation without inventing cash flows."""
    with st.expander("Add a missing asset or liability"):
        kind = st.radio("New record type", ["Asset", "Liability"], horizontal=True)
        with st.form("new_household_record", clear_on_submit=True):
            name = st.text_input("Record name")
            if kind == "Asset":
                category = st.selectbox(
                    "Asset type",
                    (
                        "mf",
                        "stock",
                        "us_stock",
                        "etf",
                        "epf",
                        "forex",
                        "fd",
                        "post_office",
                        "manual",
                    ),
                )
                sleeve = st.selectbox(
                    "Portfolio sleeve",
                    [
                        "Other",
                        *db.SLEEVES,
                        "Debt / Safety",
                        "Family (Parents)",
                        "Family (Father)",
                        "Emergency (liquid)",
                        "Transit (redeploying)",
                    ],
                )
                ticker = st.text_input("Ticker or AMFI scheme code (when applicable)")
                qty = st.number_input("Units or quantity", min_value=0.0, value=1.0, format="%.6f")
                price = st.number_input("Purchase cost per unit (₹)", min_value=0.0, value=None)
                mark = st.number_input("Statement value per unit (₹)", min_value=0.0, value=None)
                start = st.date_input("Purchase date", value=None, max_value=date.today())
                maturity = st.date_input("Maturity date", value=None)
                if category == "epf":
                    st.caption(
                        "Use quantity 1 and the full account balance as the statement value."
                    )
            else:
                principal = st.number_input("Original principal (₹)", min_value=0.0, value=None)
                outstanding = st.number_input("Outstanding balance (₹)", min_value=0.0, value=None)
                lender = st.text_input("Lender")
                emi = st.number_input("EMI (₹/month)", min_value=0.0, value=None)
                rate = st.number_input("Annual interest (%)", min_value=0.0, value=None)
                tenure = st.number_input("Remaining months", min_value=1, value=None, step=1)
                start = st.date_input("Loan start date", value=None, max_value=date.today())
            confirmed = st.checkbox("I checked the statements and confirmed this is a new record.")
            if not st.form_submit_button("Add record for reconciliation"):
                return
            if not (confirmed and name.strip()):
                st.error("Enter a record name and confirm the statement review.")
                return
            ledger_kind = "holding" if kind == "Asset" else "liability"
            if any(
                r["kind"] == ledger_kind
                and r["life"] == "Active"
                and r["name"].casefold().strip() == name.casefold().strip()
                for r in records
            ):
                st.error("An active record already has that name. Reconcile it in the ledger.")
                return
            try:
                if kind == "Asset":
                    if qty <= 0 or price is None or (category == "epf" and qty != 1):
                        st.error(
                            "Enter a positive quantity, known purchase cost and one unit for EPF accounts."
                        )
                        return
                    if not _has_table("holdings"):
                        db.init_db()
                    db.add_holding(
                        name.strip(),
                        sleeve,
                        category,
                        ticker.strip(),
                        qty,
                        price,
                        start.isoformat() if start else None,
                        mark,
                        maturity.isoformat() if maturity else None,
                    )
                else:
                    if principal is None or outstanding is None or outstanding <= 0:
                        st.error("Enter the original principal and positive remaining balance.")
                        return
                    db.add_liability(
                        name.strip(),
                        outstanding,
                        principal,
                        lender.strip() or None,
                        start.isoformat() if start else None,
                        emi,
                        rate,
                        tenure,
                        provenance="User Reported",
                    )
            except Exception:
                st.error("Could not add the record. Reload the ledger before retrying.")
                return
            _submitted("New record added for reconciliation.")


def transaction_entry(records, transactions):
    # A combined fund valuation or passbook is not a tradable unit position.
    eligible = [
        r
        for r in records
        if r["kind"] == "holding"
        and r["life"] == "Active"
        and r["role"] != "Separate trading"
        and not r["meta"].get("positions")
        and r["category"] in ("mf", "mutual_fund", "stock", "us_stock", "global", "etf")
        and r["row"].get("ticker")
    ]
    with st.expander("Record a confirmed investment transaction"):
        if not eligible:
            st.caption("Add or reconcile a holding with a ticker or scheme code first.")
            return
        by_id = {r["id"]: r for r in eligible}
        note = st.text_input("Quick entry (optional)", placeholder="e.g. SIP 5k in a fund")
        if st.button("Parse transaction"):
            parsed = parse_entry(note, [r["row"] for r in eligible], db.SLEEVES)
            match = parsed.get("asset_match")
            if (
                parsed["intent"] == "RECORD"
                and match
                and parsed["kind"] in ("BUY", "SIP", "SELL", "DIVIDEND")
                and parsed["amount"]
            ):
                st.session_state["transaction_holding"] = match["id"]
                st.session_state["transaction_kind"] = parsed["kind"]
                st.session_state["transaction_amount"] = float(parsed["amount"])
                st.caption("Review the parsed transaction against your statement before saving.")
            elif parsed["intent"] == "DEPLOY_QUERY":
                st.caption(
                    "Use Investment Playground and Portfolio Analytics for allocations from the household plan."
                )
            else:
                st.warning("Choose the holding and enter the verified transaction details below.")
        selected_id = st.selectbox(
            "Transaction holding",
            list(by_id),
            format_func=lambda i: f"{by_id[i]['name']} · {i}",
            key="transaction_holding",
        )
        item = by_id[selected_id]
        raw = item["row"]
        mode = st.radio(
            "Transaction type",
            ["BUY", "SIP", "SELL", "DIVIDEND"],
            horizontal=True,
            key="transaction_kind",
        )
        with st.form("household_transaction", clear_on_submit=True):
            day = st.date_input("Transaction date", max_value=date.today())
            amount = st.number_input(
                "Transaction amount (₹)", min_value=0.0, key="transaction_amount"
            )
            units = st.number_input("Units", min_value=0.0, value=None, format="%.6f")
            st.caption(
                "Purchases and SIPs record the cash flow. Confirm updated units in the record reconciliation when your statement arrives."
            )
            if mode == "SELL":
                st.caption("A sale reduces the saved units and records the proceeds atomically.")
            confirm = st.checkbox("I confirmed these transaction details against my statement.")
            if not st.form_submit_button("Save confirmed transaction"):
                return
            if not confirm or amount <= 0 or (mode == "SELL" and not units):
                st.error(
                    "Confirm the transaction and enter a positive amount and sale units if applicable."
                )
                return
            if any(
                t["holding_id"] == item["id"]
                and t["kind"] == mode
                and t["date"] == day.isoformat()
                and t["amount"] == amount
                and t.get("units") == units
                for t in transactions
            ):
                st.error("The same transaction is already in the ledger.")
                return
            try:
                if mode == "SELL":
                    db.record_sell(
                        item["id"],
                        units,
                        amount,
                        day.isoformat(),
                        price=amount / units,
                        provenance="user-confirmed",
                    )
                else:
                    db.add_transaction(
                        day.isoformat(),
                        raw["asset_name"],
                        mode,
                        amount,
                        holding_id=item["id"],
                        sleeve=raw["sleeve"],
                        units=units,
                        price=amount / units if units else None,
                        provenance="user-confirmed",
                    )
            except ValueError:
                st.error("Check the transaction date, amount and available units.")
                return
            except Exception:
                st.error("Could not save. Reload and check the ledger before retrying.")
                return
            _submitted("Confirmed transaction saved.")


def cashflow_history():
    """Recorded monthly summaries remain independent of the projection draft."""
    with st.expander("Recorded monthly cash flow"):
        current = db.get_cashflow() if _has_table("cashflow") else []
        if current:
            st.dataframe(
                pd.DataFrame(current).drop(columns="id"), hide_index=True, use_container_width=True
            )
        else:
            st.caption("No historical monthly summaries recorded.")
        months = {r["month"]: r for r in current}
        chosen = st.selectbox(
            "Month to record or correct", ["New month", *months], key="cashflow_month"
        )
        row = months.get(chosen, {})
        with st.form("record_month"):
            month = st.text_input(
                "Month (YYYY-MM)", row.get("month", date.today().strftime("%Y-%m"))
            )
            investable = st.number_input(
                "Actual investable amount (₹)", min_value=0.0, value=float(row.get("investable", 0))
            )
            expenses = st.number_input(
                "Actual household expenses (₹)", min_value=0.0, value=float(row.get("expenses", 0))
            )
            epf = st.number_input(
                "Actual EPF contribution (₹)", min_value=0.0, value=float(row.get("pf", 0))
            )
            nps = st.number_input(
                "Actual NPS contribution (₹)", min_value=0.0, value=float(row.get("nps", 0))
            )
            confirm = st.checkbox("I confirm these actual monthly figures.")
            if not st.form_submit_button("Save actual month"):
                return
            try:
                if datetime.strptime(month, "%Y-%m").strftime(
                    "%Y-%m"
                ) != month or month > date.today().strftime("%Y-%m"):
                    raise ValueError
            except ValueError:
                st.error("Use a valid current or past month in YYYY-MM format.")
                return
            if not confirm or (month in months and month != chosen):
                st.error("Confirm the figures and select an existing month before correcting it.")
                return
            try:
                if not _has_table("cashflow"):
                    db.init_db()
                db.upsert_cashflow(month, investable, expenses, epf, nps)
            except Exception:
                st.error("Could not save the monthly summary. Reload before retrying.")
                return
            _submitted("Actual monthly summary saved.")


def portfolio_targets(records, planned_amount):
    """Compare the actual market sleeve to stored targets; size only the diversified investment portion."""
    with st.expander("Portfolio targets and rebalancing"):
        if not _has_table("target_allocation"):
            st.caption("No stored allocation targets are available.")
            return
        targets = dict(db.get_target_allocation())
        values = {s: 0.0 for s in targets}
        for r in records:
            if r["kind"] == "holding" and r["life"] == "Active" and r["role"] != "Separate trading":
                sleeve = r["row"]["sleeve"]
                if sleeve in values:
                    values[sleeve] += r["value"]
        total = sum(values.values())
        target_sum = sum(targets.values())
        st.caption(
            "Market sleeve targets apply to the diversified portion of the household plan. The home, emergency, EPF and restricted allocations use the main projection."
        )
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Sleeve": s,
                        "Recorded (₹)": values[s],
                        "Current %": round(values[s] / total * 100, 2) if total else 0,
                        "Target %": targets[s],
                        "Gap (pp)": round(targets[s] - values[s] / total * 100, 2)
                        if total
                        else targets[s],
                    }
                    for s in targets
                ]
            ),
            hide_index=True,
            use_container_width=True,
        )
        amount = max(0.0, planned_amount)
        if amount and target_sum > 0:
            gaps = {
                s: max(0.0, targets[s] / target_sum * (total + amount) - values[s]) for s in targets
            }
            gap_sum = sum(gaps.values())
            if gap_sum:
                st.caption(
                    "Illustrative next diversified contribution, allocated toward sleeve gaps."
                )
                st.dataframe(
                    pd.DataFrame(
                        [
                            {"Sleeve": s, "Planned (₹)": round(amount * gaps[s] / gap_sum, 2)}
                            for s in targets
                        ]
                    ),
                    hide_index=True,
                    use_container_width=True,
                )
        with st.form("portfolio_target_edit"):
            proposed = {
                s: st.number_input(
                    s, min_value=0.0, max_value=100.0, value=float(v), key=f"portfolio_target_{s}"
                )
                for s, v in targets.items()
            }
            confirmation = st.text_input("Type CONFIRM to save portfolio targets")
            if st.form_submit_button("Save portfolio targets"):
                if confirmation != "CONFIRM" or not math.isclose(
                    sum(proposed.values()), 100, abs_tol=0.5
                ):
                    st.error("Targets must total 100%. Type CONFIRM to save.")
                    return
                try:
                    history = db.get_app_state("targets_history", strict=True)
                    if not history:
                        history = []
                    if not isinstance(history, list):
                        raise ValueError
                    history = [
                        *history,
                        {
                            "ts": datetime.now().isoformat(timespec="seconds"),
                            "old": targets,
                            "new": proposed,
                        },
                    ]
                    db._atomic_batch(
                        [
                            (
                                "INSERT INTO app_state (key,value,updated) VALUES ('targets_history',?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated",
                                (json.dumps(history), datetime.now().isoformat(timespec="seconds")),
                            ),
                            *[
                                (
                                    "INSERT INTO target_allocation(sleeve,target_pct) VALUES (?,?) ON CONFLICT(sleeve) DO UPDATE SET target_pct=excluded.target_pct",
                                    (s, v),
                                )
                                for s, v in proposed.items()
                            ],
                        ]
                    )
                except Exception:
                    st.error("Could not save portfolio targets. Reload before retrying.")
                    return
                _submitted("Portfolio targets saved.")
        history = db.get_app_state("targets_history")
        if isinstance(history, list) and history:
            st.caption("Allocation target revision history")
            st.dataframe(pd.DataFrame(history), hide_index=True, use_container_width=True)


def net_worth_goals(total):
    """The existing net worth milestones are tracked from the same current ledger."""
    goals = db.get_goals() if _has_table("goals") else []
    milestones = [goal for goal in goals if goal["kind"] == "milestone"]
    for goal in milestones:
        target = goal["target_amount"]
        st.caption(f"{goal['name']} · ₹{total:,.0f} / ₹{target:,.0f}")
        st.progress(max(0.0, min(total / target, 1.0)) if target else 0.0)
    with st.expander("Manage net worth milestones"):
        by_id = {goal["id"]: goal for goal in milestones}
        selected = st.selectbox(
            "Milestone to edit",
            [0, *by_id],
            format_func=lambda i: by_id[i]["name"] if i else "New milestone",
        )
        goal = by_id.get(selected, {})
        with st.form("net_worth_milestone"):
            name = st.text_input("Milestone name", goal.get("name", ""))
            amount = st.number_input(
                "Net worth goal (₹)", min_value=0.0, value=float(goal.get("target_amount", 0))
            )
            confirmed = st.checkbox("I confirm this milestone and target.")
            save = st.form_submit_button("Save milestone")
            if save:
                if not confirmed or not name.strip() or amount <= 0:
                    st.error("Enter a positive target and confirm the milestone.")
                    return
                if any(
                    g["name"].casefold() == name.strip().casefold() and g["id"] != selected
                    for g in goals
                ):
                    st.error("A goal already has that name.")
                    return
                try:
                    if not _has_table("goals"):
                        db.init_db()
                    db.upsert_goal(name.strip(), amount, "milestone", goal_id=selected or None)
                except Exception:
                    st.error("Could not save the goal. Reload before retrying.")
                    return
                _submitted("Milestone saved.")
