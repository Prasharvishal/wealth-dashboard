"""Private, calculation-driven household intelligence.

The adviser uses the existing ledger and projection model. Check-ins are dated
evidence supplied by a household member, recorded apart from the investment ledger.
"""

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import math
import re

import db
import vault_engine as engine
import vault_records as records_model

IST = timezone(timedelta(hours=5, minutes=30))
HORIZONS = (1, 10, 15, 20)


def today():
    return datetime.now(IST).date()


def money(value):
    if value is None:
        return "Pending"
    sign = "-" if value < 0 else ""
    value = abs(value)
    if value >= 1e7:
        return f"{sign}₹{value / 1e7:.2f} Cr"
    if value >= 1e5:
        return f"{sign}₹{value / 1e5:.2f} L"
    return f"{sign}₹{value:,.2f}"


def monthly_row(ctx, month):
    return next((row for row in ctx["rows"] if row["month"] == month), None)


def current_month(ctx):
    start = ctx["plan"]["start"]
    return max(start, min(ctx["today"].strftime("%Y-%m"), ctx["rows"][-1]["month"]))


def checkin_items(plan, row):
    """List the actual planned amounts for this calendar month."""
    if row is None:
        return []
    first, second = plan.get("members", ["Partner A", "Partner B"])
    items = []

    def item(key, label, amount):
        if amount and amount > 0:
            items.append(dict(key=key, label=label, expected=round(amount, 2)))

    item("salary-a", f"{first} salary credited", row["input_salary_a"])
    item("salary-b", f"{second} salary credited", row["input_salary_b"])
    item("bank-emi", "Bank EMI total paid", row["debt_payment"])
    item(
        "personal-loan",
        f"{plan.get('recipient', 'Personal loan')} repayment",
        row["personal"],
    )
    item("midcap-sip", "Mid-Cap SIP", row["input_sip"])
    funds = (plan.get("member_budget") or {}).get("mf_sip_breakdown", [])
    if row["input_mf_sip"] and funds:
        for fund in funds:
            item(f"fund-{fund['holding_id']}", f"{fund['label']} SIP", fund["monthly"])
    else:
        item("fund-sip", "Additional mutual fund SIP", row["input_mf_sip"])
    item("first-chit", "First chit contribution", row["input_first_chit"])
    item("second-chit", "Second chit contribution", row["input_second_chit"])
    item("separate-gold", "Separate gold investment", row["input_gold_sip"])
    item(
        "emergency-travel",
        "Emergency and travel contribution",
        row["earmarked_contribution"],
    )
    item("joint-investment", "Joint investment deposit", row["new_investments"])
    item("household-expenses", "Household expenses", row["input_household"])
    item("personal-expenses", "Online and personal expenses", row["input_expenses"])
    item("epf", "Combined EPF credit", row["epf_contribution"])
    return items


def checkins(ctx, month):
    result = []
    for item in checkin_items(ctx["plan"], monthly_row(ctx, month)):
        ref = f"{month}:{item['key']}"
        evidence = ctx["revisions"].get(("checkin", ref))
        actual = evidence.get("actual") if evidence else None
        result.append(
            {
                **item,
                "month": month,
                "ref": ref,
                "actual": actual,
                "difference": round(actual - item["expected"], 2)
                if actual is not None
                else None,
                "status": (
                    "Review difference"
                    if abs(actual - item["expected"]) > 0.01
                    else "Confirmed"
                )
                if actual is not None
                else "Awaiting confirmation",
                "evidence": evidence,
            }
        )
    return result


def confirm_checkins(ctx, month, entries, actor, source="Vault", source_id=None, *, dry_run=False):
    """Save explicitly selected observations in one atomic revision batch."""
    if not dry_run and month > today().strftime("%Y-%m"):
        raise ValueError("Confirm transactions only after their month begins.")
    items = {item["key"]: item for item in checkins(ctx, month)}
    statements = []
    count = 0
    for item_key, amount in entries.items():
        item = items.get(item_key)
        if item is None:
            raise ValueError("Select a planned check-in for this month.")
        if (
            not isinstance(amount, (int, float))
            or not math.isfinite(amount)
            or amount < 0
        ):
            raise ValueError(
                "Enter an actual non-negative amount for every selected item."
            )
        amount = round(float(amount), 2)
        previous = item["evidence"] or {}
        if (source_id and previous.get("source_id") == source_id) or (
            previous
            and previous.get("actual") == amount
            and previous.get("planned") == item["expected"]
        ):
            continue
        revision = records_model.revision_statements(
            "checkin",
            item["ref"],
            dict(
                month=month,
                key=item_key,
                label=item["label"],
                planned=item["expected"],
                actual=amount,
                confirmed_at=datetime.now(IST).isoformat(),
                source=source,
                source_id=source_id,
            ),
            actor,
            previous.get("revision", 0),
        )
        statements.extend(revision[1:] if statements else revision)
        count += 1
    if statements and not dry_run:
        db._atomic_batch(statements)
    return count


def confirm_checkin(
    ctx, month, item_key, amount, actor, source="Vault", source_id=None
):
    return bool(
        confirm_checkins(ctx, month, {item_key: amount}, actor, source, source_id)
    )


def make_context(plan, records, opening, revisions, revision=None, asof=None):
    """Recompute the adviser context from the same household plan and live marks."""
    rows = engine.project({**plan, "years": max(20, plan["years"])}, opening)
    total = records_model.totals(records, False)
    return dict(
        plan=plan,
        records=records,
        opening=opening,
        revisions=revisions,
        revision=revision,
        rows=rows,
        total=total,
        today=asof or today(),
    )


def load_context(live=False):
    """Read the saved Household plan. Used by the stand-alone reminder worker."""
    holdings, loans, tx, history, _ = records_model.snapshot()
    revisions = records_model.latest(history)
    saved = revisions.get(("scenario", "Household"))
    if not saved:
        raise ValueError("Save a Household plan before enabling reminders.")
    records = records_model.inventory(holdings, loans, tx, revisions)
    opening = records_model.projection_inputs(records)
    if live:
        import vault_market as market

        nav = opening["mid_nav_sources"]
        equities = opening["equity_sources"]
        marks = market.projection_market_sources(
            records,
            {**nav, **equities},
            set(saved["plan"].get("mid_nav_ids", []))
            | set(saved["plan"].get("equity_ids", [])),
        )
        opening["mid_nav_sources"] = {ref: marks[ref] for ref in nav}
        opening["equity_sources"] = {ref: marks[ref] for ref in equities}
    return make_context(saved["plan"], records, opening, revisions, saved["revision"])


def insights(ctx):
    """Rank current, material issues instead of repeatedly asking about every assumption."""
    plan, total = ctx["plan"], ctx["total"]
    items = []

    def add(key, level, title, detail, page):
        items.append(dict(key=key, level=level, title=title, detail=detail, page=page))

    gap = engine.combined_loan_gap(plan, total["Loan"])
    if gap and gap["shortfall"] > 0.005:
        add(
            "loan-gap",
            "Priority",
            "Loan payoff gap",
            f"{money(gap['shortfall'])} minimum remaining principal before interest. Verify bank statements before relying on the assumed closure.",
            5,
        )
    month = current_month(ctx)
    row = monthly_row(ctx, month)
    missed = max(0, (row["investment_target"] or 0) - row["new_investments"])
    if missed > 0.005:
        add(
            "joint-target",
            "Review",
            "Joint investment target",
            f"{month} can fund {money(row['new_investments'])} against {money(row['investment_target'])}; gap {money(missed)}.",
            2,
        )
    if row["earmarked_shortfall"] > 0.005 or row["unfunded"] > 0.005:
        add(
            "cash-gap",
            "Priority",
            "Cash-flow funding gap",
            f"Emergency/travel shortfall {money(row['earmarked_shortfall'])}; unfunded balance {money(row['unfunded'])}.",
            2,
        )
    mismatches = [x for x in checkins(ctx, month) if x["status"] == "Review difference"]
    if mismatches:
        add(
            "actuals",
            "Priority",
            "Reported actual amounts differ from plan",
            " • ".join(
                f"{x['label']} {money(x['actual'])} vs {money(x['expected'])}"
                for x in mismatches[:3]
            ),
            14,
        )
    target = engine.label(engine.month(plan["purchase"]) + plan["delay"])
    home = monthly_row(ctx, target)
    if plan["price"] and home and home["readiness_gap"] > 0.005:
        add(
            "home-gap",
            "Review",
            "Home funding",
            f"At {target}, the modeled cash gap is {money(home['readiness_gap'])}.",
            6,
        )
    pending = [
        r
        for r in ctx["records"]
        if r["life"] == "Active"
        and r["status"] == "Pending Verification"
        and r["role"] != "Separate trading"
    ]
    if pending:
        add(
            "verification",
            "Review",
            "Statement evidence pending",
            f"{len(pending)} active entries need verification when the statements are available.",
            1,
        )
    return items


def _horizon_values(ctx, years=HORIZONS):
    return "\n".join(
        f"- {year} year{'s' if year != 1 else ''}: {money(ctx['rows'][12 * year - 1]['net'])}"
        f" ({money(ctx['rows'][12 * year - 1]['real'])} in today's rupees)"
        for year in years
        if year * 12 <= len(ctx["rows"])
    )


def _crossing(ctx, field, target):
    if not target:
        return "Target pending"
    return next(
        (r["month"] for r in ctx["rows"] if r[field] >= target - 0.005),
        "Outside the modeled horizon",
    )


def _budget_answer(ctx, month):
    row = monthly_row(ctx, month)
    if row is None:
        return "That month is outside the saved projection."
    return (
        f"**{month} household budget**\n\n"
        f"- Combined take-home: {money(row['salary'])}\n"
        f"- Household and personal expenses: {money(row['input_household'] + row['input_expenses'])}\n"
        f"- Bank and personal debt payments: {money(row['debt_payment'] + row['personal'])}\n"
        f"- Separate fund and Mid-Cap SIPs: {money(row['input_sip'] + row['input_mf_sip'])}\n"
        f"- Chit and separate gold: {money(row['input_chit'] + row['input_gold_sip'])}\n"
        f"- Emergency and travel: {money(row['earmarked_contribution'])}\n"
        f"- Joint investment: {money(row['new_investments'])}\n"
        f"- Unallocated cash: {money(row['cash_retained'])}\n\n"
        "These are saved-plan estimates. Record actual credits and deductions in Monthly Check-ins."
    )


def _salary_scenario(ctx, question):
    match = re.search(
        r"(?:salary|income).*?(?:drop|decreas|reduce|fall|cut|increase|rise|grow).*?(\d+(?:\.\d+)?)\s*%",
        question,
    )
    if not match:
        return None
    percent = float(match.group(1))
    decrease = bool(re.search(r"drop|decreas|reduce|fall|cut", question))
    if not (0 < percent <= 100):
        return "Choose a salary change between 0 and 100%."
    factor = 1 + (-percent if decrease else percent) / 100
    plan = deepcopy(ctx["plan"])
    for key, label in zip(
        ("salary_a", "salary_b"), plan.get("members", ["Partner A", "Partner B"])
    ):
        if (
            not any(name.lower() in question for name in plan.get("members", []))
            or label.lower() in question
        ):
            plan[key] *= factor
    scenario = make_context(
        plan,
        ctx["records"],
        ctx["opening"],
        ctx["revisions"],
        ctx["revision"],
        ctx["today"],
    )
    month = current_month(ctx)
    base, variant = monthly_row(ctx, month), monthly_row(scenario, month)
    return (
        f"**Illustrative salary scenario · {percent:g}% {'decrease' if decrease else 'increase'}**\n\n"
        f"- {month} joint investment: {money(base['new_investments'])} → {money(variant['new_investments'])}\n"
        f"- {month} emergency/travel funding: {money(base['earmarked_contribution'])} → {money(variant['earmarked_contribution'])}\n"
        f"- {month} cash-flow deficit: {money(variant['deficit'])}\n\n"
        + _horizon_values(scenario)
        + "\n\nThe saved household plan is unchanged by this scenario."
    )


def answer(ctx, question):
    """Answer supported financial questions directly from the calculation engine."""
    q = question.strip().lower()
    p, total = ctx["plan"], ctx["total"]
    if not q:
        return "Ask a question about your household plan."
    scenario = _salary_scenario(ctx, q)
    if scenario:
        return scenario
    for name in ("Conservative", "Optimistic", "Market crash"):
        if name.lower() in q:
            variant = engine.scenarios(p)[name]
            projected = make_context(
                variant, ctx["records"], ctx["opening"], ctx["revisions"]
            )
            return f"**{name} scenario**\n\n" + _horizon_values(projected)
    month_match = re.search(r"\b20\d{2}-(?:0[1-9]|1[0-2])\b", q)
    month = month_match.group() if month_match else current_month(ctx)
    if any(
        x in q
        for x in (
            "projection",
            "future",
            "years",
            "year",
            "forecast",
            "crore",
        )
    ) and not any(
        x in q
        for x in (
            "epf",
            "pf ",
            "pension",
            "salary",
            "home",
            "house",
            "travel",
            "emergency",
            "nsc",
            "sip",
            "loan",
        )
    ):
        years = (
            tuple(
                dict.fromkeys(
                    int(v)
                    for v in re.findall(r"\b(\d+)\s*[- ]?(?:year|yr)", q)
                    if 1 <= int(v) <= len(ctx["rows"]) // 12
                )
            )
            or HORIZONS
        )
        return (
            "**Saved-plan projections**\n\n"
            + _horizon_values(ctx, years)
            + "\n\nProjected wealth follows the model's debt-coverage assumptions."
        )
    if any(
        x in q
        for x in (
            "net worth",
            "assets",
            "liabilities",
            "portfolio",
            "holdings",
            "networth",
            "balance sheet",
        )
    ):
        return f"**Current recorded household position**\n\n- Gross assets: {money(total['assets'])}\n- Liabilities: {money(total['Loan'] + total['Personal loan'])}\n- Recorded net worth: {money(total['net'])}\n\nSome records are still provisional. Portfolio Analytics shows the latest linked market marks."
    if any(x in q for x in ("loan", "emi", "debt", "deepak", "repayment")):
        gap = engine.combined_loan_gap(p, total["Loan"])
        result = f"**Loan plan**\n\n- Recorded bank debt: {money(total['Loan'])}\n- Personal debt: {money(total['Personal loan'])}\n- Combined planned monthly EMI: {money(p['emi'])}"
        if p["release"]:
            result += f"\n- Assumed closure: {p['target_close']}"
        if gap:
            result += (
                f"\n- Minimum repayment gap before interest: {money(gap['shortfall'])}"
            )
        return (
            result
            + "\n\nExact bank balances and repayment terms remain essential to calculate reconciled net worth."
        )
    if any(x in q for x in ("epf", "pf ", "pension", "retirement")) or q == "pf":
        cfg = p.get("epf")
        if not cfg:
            return "A linked EPF contribution plan has yet to be saved."
        result = f"**EPF projection**\n\n- Monthly EPF contribution: {money(sum(cfg['monthly']))}\n- Annual assumption: {cfg['rate']:g}%\n- Monthly EPS contribution: {money(cfg['pension'])}\n"
        result += "\n".join(
            f"- {n} years: {money(ctx['rows'][n * 12 - 1]['epf'])}" for n in HORIZONS
        )
        return result + "\n\nEPS benefits depend on confirmed pensionable service."
    if "emergency" in q or "travel" in q or "liquid fund" in q:
        member = p.get("member_budget") or {}
        return f"**Emergency and travel plan**\n\n- Emergency target: {money(p['reserve'])}\n- Projected target month: {_crossing(ctx, 'reserve', p['reserve'])}\n- Joint monthly contribution target: {money(member.get('earmarked', 0))}\n- Travel milestone: {money(p.get('travel_target'))}\n- Projected milestone month: {_crossing(ctx, 'travel', p.get('travel_target'))}"
    if any(x in q for x in ("house", "home", "down payment", "property")):
        target = engine.label(engine.month(p["purchase"]) + p["delay"])
        row = monthly_row(ctx, target)
        if not row or not p["price"]:
            return (
                "Save a proposed home target and price in Dream Home to assess funding."
            )
        return f"**Home funding at {target}**\n\n- Planned home price: {money(p['price'])}\n- Home funds at month open: {money(row['available_at_open'])}\n- Planned cash requirement: {money(row['buyer_cash_due'])}\n- Modeled funding gap: {money(row['readiness_gap'])}"
    if any(x in q for x in ("nsc", "post office", "fixed income", "certificate")):
        schedule = engine.fixed_schedule(p, ctx["opening"])
        return f"**Fixed-income schedule**\n\n- Current modeled fixed income: {money(sum(x['value'] for x in schedule))}\n- First expected maturity total: {money(sum(x['amount'] or 0 for x in schedule))}\n- Pledged maturity proceeds: {money(sum((x['amount'] or 0) for x in schedule if x['pledged']))}\n- Joint home funding excludes restricted certificate balances."
    if any(
        x in q
        for x in ("sip", "mutual fund", "midcap", "mid-cap", "gold", "commitment")
    ):
        row = monthly_row(ctx, month)
        if not row:
            return "That month is outside the saved investment plan."
        return f"**Investment commitments for {month}**\n\n- Joint account investment: {money(row['new_investments'])}\n- Mid-Cap SIP: {money(row['input_sip'])}\n- Other fund SIPs: {money(row['input_mf_sip'])}\n- Separate gold: {money(row['input_gold_sip'])}\n- Emergency and travel: {money(row['earmarked_contribution'])}"
    if any(
        x in q
        for x in ("budget", "salary", "cash flow", "income", "expense", "surplus")
    ):
        return _budget_answer(ctx, month)
    if any(
        x in q
        for x in (
            "check-in",
            "checkin",
            "pending",
            "confirmation",
            "deducted",
            "credited",
        )
    ):
        pending = [x for x in checkins(ctx, month) if not x["evidence"]]
        if not pending:
            return f"All planned check-ins for {month} are confirmed."
        return (
            f"**Awaiting confirmation · {month}**\n\n"
            + "\n".join(f"- {x['label']}: {money(x['expected'])}" for x in pending)
            + "\n\nConfirm actual amounts in Monthly Check-ins."
        )
    if any(
        x in q
        for x in (
            "advice",
            "review",
            "discrepanc",
            "risk",
            "what should",
            "alert",
            "status",
        )
    ):
        items = insights(ctx)
        return "**Current financial priorities**\n\n" + (
            "\n".join(f"- {x['title']}: {x['detail']}" for x in items)
            if items
            else "No material discrepancy was detected in the current saved plan."
        )
    return (
        "I can calculate your household budget, net worth, loan payoff gap, home funding, SIPs, EPF, "
        "NSCs, emergency reserve, projections and percentage-based salary scenarios. "
        'Try "What is my 20-year projection?" or "What if my salary drops 10%?".'
    )
