"""Pure monthly household model. Money is INR, rates are annual percentages."""

from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from math import isclose, isfinite


EPF_REFERENCE_RATE = 8.25  # Latest approved rate for FY 2025–26.
EPF_CONSERVATIVE_RATE = 7.5


def month(s):
    if not isinstance(s, str) or len(s) != 7:
        raise ValueError("Use YYYY-MM for every schedule month.")
    d = date.fromisoformat(s + "-01")
    return d.year * 12 + d.month - 1


def label(m):
    return f"{m // 12:04}-{m % 12 + 1:02}"


def monthly(rate):
    if not isfinite(rate) or rate <= -100:
        raise ValueError("Annual return must exceed −100%.")
    return (1 + rate / 100) ** (1 / 12) - 1


def nsc_accrued(principal, issue, maturity, asof, rate_pct):
    """Indicative value: annual compounding, simple accrued interest within the current year."""
    if (
        not isfinite(principal)
        or principal <= 0
        or not isfinite(rate_pct)
        or rate_pct < 0
        or maturity <= issue
        or asof < issue
    ):
        raise ValueError("Check the dated NSC terms.")
    asof = min(asof, maturity)

    def anniversary(years):
        try:
            return issue.replace(year=issue.year + years)
        except ValueError:
            return issue.replace(year=issue.year + years, day=28)

    years = asof.year - issue.year
    if anniversary(years) > asof:
        years -= 1
    last, following = anniversary(years), anniversary(years + 1)
    fraction = Decimal((asof - last).days) / Decimal((following - last).days)
    rate = Decimal(str(rate_pct)) / 100
    value = Decimal(str(principal)) * (1 + rate) ** years * (1 + rate * fraction)
    return float(value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def instalments(amount, count):
    if count < 1 or amount < 0:
        raise ValueError("Check commitment amount and months.")
    cents = int((Decimal(str(amount)) * 100).quantize(1, rounding=ROUND_HALF_UP))
    each = int((Decimal(cents) / count).quantize(1, rounding=ROUND_HALF_UP))
    last = cents - each * (count - 1)
    if last < 0:
        each = cents // count
        last = cents - each * (count - 1)
    return [each / 100] * (count - 1) + [last / 100]


def personal_payments(plan):
    """Optional fixed instalment, with any unpaid balance carried forward."""
    regular = plan.get("personal_payment")
    if regular is None:
        return instalments(plan["personal"], plan["personal_months"])
    remaining = plan["personal"]
    payments = []
    for i in range(plan["personal_months"]):
        last = i == plan["personal_months"] - 1
        payment = min(remaining, regular)
        if last and plan.get("personal_clear_final"):
            payment = remaining
        payments.append(round(payment, 2))
        remaining = round(remaining - payments[-1], 2)
    return payments


def payment(balance, rate, months):
    if months < 1 or rate < 0 or balance < 0:
        raise ValueError("Invalid principal, rate or term.")
    i = rate / 1200
    return balance * i / (1 - (1 + i) ** -months) if i else balance / months


def amortize(
    balance,
    rate,
    emi,
    term,
    extra=0,
    fee=0,
    lock=0,
    allow_close=True,
    start="2027-01",
    changes=None,
):
    """Monthly reducing balance. Fees apply only to principal paid over the EMI."""
    if min(balance, rate, emi, extra, fee, lock) < 0 or term < 1:
        raise ValueError("Check loan terms.")
    rows = []
    for t in range(1200):
        if balance < 0.005:
            break
        d = label(month(start) + t)
        opts = (changes or {}).get(d, {})
        regular = opts.get("emi", emi)
        interest = balance * rate / 1200
        due = balance + interest
        prepay = min(max(0, due - regular), opts.get("extra", extra)) if t >= lock else 0
        if not allow_close and regular + prepay >= due and regular < due:
            prepay = 0
        principal = min(balance, regular + prepay - interest)
        if principal <= 0:
            raise ValueError("Payment does not cover interest. Check rate and EMI.")
        balance -= principal
        charge = prepay * fee / 100
        rows.append(
            dict(
                month=d,
                interest=interest,
                principal=principal,
                fee=charge,
                payment=principal + interest + charge,
                balance=balance,
                beyond_term=t >= term,
            )
        )
    if balance >= 0.005:
        raise ValueError("Loan will not close within 100 years.")
    return rows


def loan_table(plan, fast=True):
    result = []
    for loan in plan["loans"]:
        if not loan["include"]:
            continue
        result.append(
            amortize(
                loan["balance"],
                loan["rate"],
                loan["emi"],
                loan["term"],
                loan["extra"] if fast else 0,
                loan["fee"],
                loan["lock"],
                loan["allow_close"],
                plan["start"],
                loan.get("changes") if fast else None,
            )
        )
    return result


A = (
    "Treasury bills",
    "Government securities",
    "Liquid funds",
    "Money market",
    "Short duration",
    "Bank deposits",
    "Accessible cash",
)
B = (
    "Indian index",
    "Flexi-cap",
    "International",
    "Gold ETF",
    "Direct equity",
    "Bonds",
    "REITs",
    "Commodities",
    "Other",
)
EQUITY = B[:3] + (B[4],)
FLOWS = (
    "salary_a",
    "salary_b",
    "bonus",
    "overtime",
    "expenses",
    "household",
    "chit",
    "emi",
    "extra",
    "sip",
    "side",
    "operations",
    "charges",
)


def defaults():
    start = "2027-01"
    p = {k: 0.0 for k in FLOWS}
    p.update(
        start=start,
        years=30,
        salary_growth=0.0,
        expense_growth=0.0,
        starts={k: start for k in FLOWS},
        ends={},
        overrides={},
        salary_status=["Estimated", "Estimated"],
        side_tax=0.0,
        side_share=100.0,
        setup=0.0,
        chit_payout=0.0,
        payout_date="",
        chit_status="Pending Verification",
        personal=0.0,
        personal_start=start,
        personal_months=6,
        target_close="2029-06",
        release=False,
        loans=[],
        detailed=False,
        share=80.0,
        reserve=0.0,
        reserve_low=0.0,
        inflation=0.0,
        timing="End",
        invest_start=start,
        invest_end="2056-12",
        mid=0.0,
        mid_cost=0.0,
        mid_date="",
        direct=0.0,
        regular=0.0,
        mid_rate=0.0,
        fixed=0.0,
        fixed_rate=0.0,
        maturity="",
        proceeds=0.0,
        renewal=None,
        cycle=5,
        fixed_tax=0.0,
        tax=0.0,
        reported=True,
        side_target=0.0,
        purchase="2030-01",
        price=0.0,
        down=0.0,
        home_rate=8.5,
        term=15,
        registration=0.0,
        stamp=0.0,
        interiors=0.0,
        other=0.0,
        buy=False,
        book=False,
        booking="2028-01",
        deposit=0.0,
        milestones={},
        apply="2029-07",
        disburse="2030-01",
        delay=0,
        cancel="",
        refund=0.0,
        refund_delay=0,
        agreements=[False] * 3,
        shock=0.0,
        shock_date="2028-01",
        shock_cost=0.0,
        lost="",
        unemployment=0,
        fire_spend=0.0,
        withdrawal=4.0,
        mix={},
    )
    p["starts"]["side"] = p["starts"]["operations"] = "2027-07"
    for name, weight in zip(A + B, (20, 10, 20, 15, 10, 10, 15, 40, 25, 20, 15, 0, 0, 0, 0, 0)):
        p["mix"][name] = dict(
            weight=float(weight),
            rate=0.0,
            tax=0.0,
            maturity="",
            immediate=name == A[-1],
            credit="Review",
            duration="Review",
        )
    return p


def validate(p):
    if p["start"] != "2027-01":
        raise ValueError("The household projection starts in January 2027.")
    for k in FLOWS:
        if p["ends"].get(k) and month(p["ends"][k]) < month(p["starts"][k]):
            raise ValueError("A monthly commitment ends before it starts.")
    links = p.get("mid_nav_ids", [])
    if (
        not isinstance(links, list)
        or any(type(i) is not int or i < 1 for i in links)
        or len(set(links)) != len(links)
    ):
        raise ValueError("Check the confirmed Mid-Cap NAV links.")
    equity_links = p.get("equity_ids", [])
    if (
        not isinstance(equity_links, list)
        or any(type(i) is not int or i < 1 for i in equity_links)
        or len(set(equity_links)) != len(equity_links)
    ):
        raise ValueError("Check the confirmed equity projection links.")
    investment_target = p.get("investment_target")
    if investment_target is not None and (not isfinite(investment_target) or investment_target < 0):
        raise ValueError("Use a non-negative monthly investment target, or leave it blank.")
    if investment_target is not None and p.get("investment_target_end"):
        if month(p["investment_target_end"]) < month(p["invest_start"]):
            raise ValueError("The fixed investment target ends before investment starts.")
    if month(p["personal_start"]) < month(p["start"]):
        raise ValueError("Enter the commitment remaining at the start of the plan.")
    if not 1 <= p["personal_months"] <= 360 or not 0 < p["withdrawal"] <= 100:
        raise ValueError("Check instalment count and withdrawal rate.")
    regular = p.get("personal_payment")
    if regular is not None and (not isfinite(regular) or regular < 0):
        raise ValueError("Check personal loan instalment amount.")
    renewal_limit = p.get("renewal_limit")
    if renewal_limit is not None and (
        type(renewal_limit) is not int or not 0 <= renewal_limit <= 30
    ):
        raise ValueError("Check the number of reinvestment cycles.")
    if p["renewal"] is not None:
        monthly(p["renewal"])
    member = p.get("member_budget")
    if member:
        for k in ("transfer", "second_chit", "mf_sip", "gold_sip", "earmarked"):
            if not isfinite(member[k]) or member[k] < 0:
                raise ValueError("Review the monthly household allocations.")
        split = member.get("mf_sip_breakdown", [])
        if split:
            ids = [item["holding_id"] for item in split]
            if (
                len(ids) != len(set(ids))
                or any(not isfinite(item["monthly"]) or item["monthly"] < 0 for item in split)
                or not isclose(
                    sum(item["monthly"] for item in split), member["mf_sip"], abs_tol=0.005
                )
            ):
                raise ValueError(
                    "The individual fund SIP amounts must match the combined commitment."
                )
        monthly(member["gold_rate"])
        ids = member.get("mf_opening_ids", [])
        if (
            not isinstance(ids, list)
            or any(type(i) is not int or i < 1 for i in ids)
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("Check the opening fund links.")
        for k in ("second_chit", "mf_sip", "gold_sip", "earmarked"):
            start = member.get(k + "_start") or p["start"]
            end = member.get(k + "_end")
            if end and month(end) < month(start):
                raise ValueError("A separate monthly allocation ends before it starts.")
    for loan in p["loans"]:
        if loan["include"] and (loan["balance"] <= 0 or loan["emi"] <= 0):
            raise ValueError("Complete the included loan balance and EMI.")
        for d, override in loan.get("changes", {}).items():
            month(d)
            if any(v < 0 or not isfinite(v) for v in override.values()):
                raise ValueError("Invalid loan override.")
    for names in (A, B):
        weights = [p["mix"][k]["weight"] for k in names]
        if min(weights) < 0 or not isclose(sum(weights), 100, abs_tol=1e-7):
            raise ValueError(f"Allocation including {names[0]} must total 100%.")
    for n in A + B:
        a = p["mix"][n]
        monthly(a["rate"])
        if not 0 <= a["tax"] <= 100:
            raise ValueError("Check estimated tax percentages.")
        if a["maturity"]:
            month(a["maturity"])
    for k in ("share", "side_share", "tax", "side_tax", "fixed_tax", "refund", "shock"):
        if not 0 <= p[k] <= 100:
            raise ValueError("Percentages must be between 0 and 100.")
    for k in (
        *FLOWS,
        "personal",
        "setup",
        "chit_payout",
        "reserve",
        "mid",
        "fixed",
        "proceeds",
        "registration",
        "stamp",
        "interiors",
        "other",
        "price",
        "down",
        "deposit",
        "home_rate",
    ):
        if p[k] < 0 or not isfinite(p[k]):
            raise ValueError("Use non-negative amounts and borrowing rates.")
    for d, changes in p["overrides"].items():
        month(d)
        if any(k not in FLOWS or v < 0 or not isfinite(v) for k, v in changes.items()):
            raise ValueError("Invalid monthly override.")
    if not 1 <= p["years"] <= 30 or p["cycle"] < 1 or p["term"] < 1:
        raise ValueError("Check projection and loan terms.")
    if month(p["invest_start"]) > month(p["invest_end"]):
        raise ValueError("Investment end precedes start.")
    travel_target = p.get("travel_target")
    if travel_target is not None and (not isfinite(travel_target) or travel_target < 0):
        raise ValueError("Use a non-negative travel milestone, or leave it blank.")
    if p["reserve_low"] > p["reserve"]:
        raise ValueError("Emergency minimum exceeds target.")
    if p["down"] > p["price"] or (p["buy"] and not p["price"]):
        raise ValueError("Check property price and down payment.")
    if p["payout_date"]:
        month(p["payout_date"])
    if p["chit_payout"] and not p["payout_date"]:
        raise ValueError("Choose a month for the planned chit payout.")
    if p["detailed"] and not any(loan["include"] for loan in p["loans"]):
        raise ValueError("Select at least one complete loan before switching to schedules.")
    if p["book"]:
        if p["cancel"] and month(p["cancel"]) == month(p["booking"]):
            raise ValueError("Cancellation must be after the booking month.")
        if p["deposit"] <= 0 or p["price"] <= 0:
            raise ValueError("Enter a booking amount and price.")
        if not month(p["start"]) <= month(p["booking"]) < month(p["purchase"]) + p["delay"]:
            raise ValueError("Book inside the projection before possession.")
        if not month(p["apply"]) <= month(p["disburse"]) or month(p["disburse"]) < month(
            p["booking"]
        ):
            raise ValueError("Check application and disbursement dates.")
        if p["cancel"] and not month(p["booking"]) <= month(p["cancel"]) < min(
            month(p["disburse"]), month(p["purchase"]) + p["delay"]
        ):
            raise ValueError("Cancellation must precede disbursement and possession.")
        if p["deposit"] + sum(p["milestones"].values()) > p["down"]:
            raise ValueError("Early buyer payments exceed the down payment. Increase buyer equity.")
        for d, v in p["milestones"].items():
            if not month(p["booking"]) <= month(d) < month(p["purchase"]) + p["delay"] or v < 0:
                raise ValueError("Check construction payments before possession.")
    if "fixed_ids" not in p and p["maturity"] and month(p["maturity"]) < month(p["start"]):
        raise ValueError("Review past fixed-income maturity.")
    for k in ("mid_rate", "fixed_rate", "inflation", "salary_growth", "expense_growth"):
        monthly(p[k])


def mortgage(p, term=None, price=None):
    price = p["price"] if price is None else price
    n = (term or p["term"]) * 12
    balance = max(0.0, price - p["down"])
    emi = payment(balance, p["home_rate"], n)
    return dict(
        principal=balance,
        emi=emi,
        interest=emi * n - balance,
        repayment=emi * n,
        ltv=100 * balance / price if price else 0.0,
    )


def budget(p, m):
    d = label(m)
    result = {}
    for k in FLOWS:
        start = month(p["starts"][k])
        n = (m - start) // 12
        value = p[k] if m >= start and (not p["ends"].get(k) or m <= month(p["ends"][k])) else 0.0
        if k in ("salary_a", "salary_b"):
            value *= (1 + p["salary_growth"] / 100) ** max(n, 0)
        if k in ("expenses", "household"):
            value *= (1 + p["expense_growth"] / 100) ** max(n, 0)
        if k in ("emi", "extra") and p["release"] and m > month(p["target_close"]):
            value = 0.0
        result[k] = p["overrides"].get(d, {}).get(k, value)
    if 0 <= m - month(p["shock_date"]) < p["unemployment"] and p["lost"]:
        result[p["lost"]] = 0.0
    member = p.get("member_budget") or {}
    for k in ("second_chit", "mf_sip", "gold_sip", "earmarked"):
        start = member.get(k + "_start") or p["start"]
        end = member.get(k + "_end")
        result[k] = (
            member.get(k, 0.0) if m >= month(start) and (not end or m <= month(end)) else 0.0
        )
    result["first_chit"] = result["chit"]
    result["chit"] += result["second_chit"]
    return result


def combined_loan_gap(p, recorded_principal):
    """Minimum unpaid principal by the assumed closure, before any interest."""
    if p["detailed"] or not p["release"] or recorded_principal <= 0:
        return None
    payment_months = range(month(p["start"]), month(p["target_close"]) + 1)
    payments = sum(
        flows["emi"] + flows["extra"] for flows in (budget(p, m) for m in payment_months)
    )
    return dict(payments=payments, shortfall=max(0.0, recorded_principal - payments))


def fixed_schedule(p, opening):
    """Make fresh per-deposit state. One legacy aggregate OR the linked holdings."""
    if "fixed_ids" not in p:
        value = p["fixed"] if p["reported"] else opening.get("Fixed", 0.0)
        return (
            [
                dict(
                    value=value,
                    basis=value,
                    rate=p["fixed_rate"],
                    due=month(p["maturity"]) if p["maturity"] else None,
                    amount=p["proceeds"],
                    pledged=False,
                )
            ]
            if value
            else []
        )

    ids = p["fixed_ids"]
    if (
        not isinstance(ids, list)
        or not ids
        or not all(type(i) is int and i > 0 for i in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("Check the certificate links for missing or duplicate holdings.")
    sources = opening.get("fixed_sources", {})
    schedule = []
    for ref in ids:
        item = sources.get(ref)
        if item is None:
            raise ValueError("A linked certificate is missing. Check the original holding.")
        if item["life"] != "Active":
            continue
        if item["role"] != "Fixed" or item["changed"]:
            raise ValueError("Review the changed certificate in Current Assets before projecting.")
        if not p["reported"] and not item["verified"]:
            continue
        amount = item["amount"]
        due = month((item["date"] or "")[:7])
        if due < month(p["start"]) or not amount or not isfinite(amount) or amount <= 0:
            raise ValueError("Check each linked maturity date and amount in Current Assets.")
        # A dated NSC accrual starts from the current estimate. Other
        # certificates retain the saved mark until their own maturity.
        schedule.append(
            dict(
                value=item["value"],
                basis=item["value"],
                rate=0.0,
                due=due,
                amount=amount,
                pledged=item["pledged"],
                accrual=item.get("accrual"),
            )
        )
    return schedule


def advance_fixed(schedule, p, m):
    """Replace each maturing balance once. No proceeds go to spendable cash."""
    matured = tax = gain = 0.0
    for asset in schedule:
        if asset["due"] is None:
            continue
        before = asset["value"]
        value = before * (1 + monthly(asset["rate"]))
        accrual = asset.get("accrual")
        if accrual:
            close = date.fromisoformat(label(m + 1) + "-01") - timedelta(days=1)
            if close >= date.fromisoformat(accrual["asof"]):
                value = nsc_accrued(
                    accrual["principal"],
                    date.fromisoformat(accrual["issue"]),
                    date.fromisoformat(accrual["maturity"]),
                    close,
                    accrual["rate"],
                )
        if m == asset["due"]:
            asset["accrual"] = None
            value = asset["amount"] or value
            asset["amount"] = 0.0
            drag = max(0.0, value - asset["basis"]) * p["fixed_tax"] / 100
            tax += drag
            gain += drag
            value -= drag
            matured += value
            asset["basis"] = value
            asset["due"] = None
            limit = p.get("renewal_limit")
            count = asset.get("renewals", 0)
            if (
                not asset["pledged"]
                and p["renewal"] is not None
                and (limit is None or count < limit)
            ):
                asset["rate"] = p["renewal"]
                asset["due"] = m + 12 * p["cycle"]
                asset["renewals"] = count + 1
        asset["value"] = value
        gain += value - before
    return sum(x["value"] for x in schedule), matured, tax, gain


def epf_path(plan, opening, months):
    """Project the two passbooks independently using monthly running balances.

    The opening amount earns interest this month. New credits start earning
    next month. Accrued interest enters the balance once at the March close.
    Pension allocations are informational. No ledger writes or salary debits.
    """
    cfg = plan.get("epf")
    if not cfg:
        return []
    ids = cfg["ids"]
    if (
        not isinstance(ids, list)
        or len(ids) != 2
        or any(type(i) is not int or i < 1 for i in ids)
        or ids[0] == ids[1]
    ):
        raise ValueError("Review the two distinct EPF account links.")
    rate, step = cfg["rate"], cfg["step"]
    amounts = cfg["monthly"]
    pension = cfg["pension"]
    if (
        not 0 <= rate <= 30
        or not 0 <= step <= 30
        or len(amounts) != 2
        or any(not isfinite(x) or x < 0 for x in [*amounts, pension])
    ):
        raise ValueError("Check the EPF rates and contribution amounts.")
    first = month(plan["start"])
    start = month(cfg["start"])
    end = month(cfg["end"]) if cfg.get("end") else None
    if start < first or (end is not None and end < start):
        raise ValueError("Check the first and last EPF contribution months.")
    accounts = opening.get("epf_sources", {})
    balances = []
    anchors = []
    for ref in ids:
        src = accounts.get(ref)
        if not src or src["changed"] or not src["active"]:
            raise ValueError("Review both EPF accounts in Current Assets before projecting.")
        balances.append(src["value"] if plan["reported"] or src["verified"] else 0.0)
        anchors.append(month(src["asof"][:7]) if src.get("asof") else first - 1)
    accrued = [0.0, 0.0]
    path = []
    for m in range(first, first + months):
        paid = interest = 0.0
        funding = m >= start and (end is None or m <= end)
        step_factor = (1 + step / 100) ** ((m - start) // 12) if funding else 0.0
        for j in range(2):
            if m <= anchors[j]:
                continue
            accrued[j] += balances[j] * rate / 1200
            contribution = round(amounts[j] * step_factor, 2)
            balances[j] += contribution
            paid += contribution
            if m % 12 == 2:
                credit = float(
                    Decimal(str(round(accrued[j], 8))).quantize(
                        Decimal("1"), rounding=ROUND_HALF_UP
                    )
                )
                interest += credit
                balances[j] += credit
                accrued[j] = 0.0
        path.append(
            dict(
                month=label(m),
                epf=sum(balances),
                epf_a=balances[0],
                epf_b=balances[1],
                epf_contribution=paid,
                epf_interest=interest,
                epf_accrued=round(sum(accrued), 2),
                eps=pension if funding and m > anchors[1] else 0.0,
            )
        )
    return path


def midcap_opening(plan, opening):
    """Use the one dated NAV mark per linked holding in reported mode."""
    if not plan["reported"]:
        return opening.get("Mid-Cap", 0.0)
    ids = plan.get("mid_nav_ids", [])
    if not ids:
        return plan["mid"]
    sources = opening.get("mid_nav_sources", {})
    total = 0.0
    for ref in ids:
        item = sources.get(ref)
        if item is None:
            raise ValueError("Review a missing linked Mid-Cap holding in Current Assets.")
        if not item["active"]:
            continue
        if not item["valid"] or item["changed"] or not isfinite(item["value"]) or item["value"] < 0:
            raise ValueError(
                "Review the linked Mid-Cap units and dated valuation in Current Assets."
            )
        total += item["value"]
    return total


def equity_opening(plan, opening):
    """Resolve linked equity assets and their original ledger inclusion exactly once."""
    value = stored = 0.0
    for ref in plan.get("equity_ids", []):
        item = opening.get("equity_sources", {}).get(ref)
        if item is None:
            raise ValueError("Review a missing linked equity holding in Current Assets.")
        if not item["included"]:
            continue
        if (
            not item["valid"]
            or item["changed"]
            or not all(isfinite(item[k]) and item[k] >= 0 for k in ("value", "stored_value"))
        ):
            raise ValueError(
                "Review the linked equity units and dated valuation in Current Assets."
            )
        value += item["value"]
        stored += item["stored_value"]
    return value, stored


def project(p, opening=None):
    """Opening values are mutually exclusive buckets of reconciled holdings only."""
    validate(p)
    o = opening or {}
    start = month(p["start"])
    investment_target = p.get("investment_target")
    target_end = month(p["investment_target_end"]) if p.get("investment_target_end") else None
    target = month(p["purchase"]) + p["delay"]
    pay = personal_payments(p)
    member = p.get("member_budget") or {}
    owed = p["personal"]
    schedules = loan_table(p) if p["detailed"] else []
    bank_debt = sum(loan["balance"] for loan in p["loans"] if loan["include"]) if schedules else 0.0
    receivable = o.get("Chit receivable", 0.0)
    pf_rows = epf_path(p, o, 12 * p["years"])
    pf_balance = o.get("EPF", 0.0)
    if pf_rows:
        pf_balance = pf_rows[0]["epf"] - pf_rows[0]["epf_contribution"] - pf_rows[0]["epf_interest"]
    deposits = fixed_schedule(p, o)
    fixed = sum(asset["value"] for asset in deposits)
    mid = midcap_opening(p, o)
    reserve, cash, other = (o.get(k, 0.0) for k in ("Emergency", "Cash", "Other"))
    linked_funds = o.get("fund_sources", {})
    mf_balance = sum(
        linked_funds[ref]["value"]
        for ref in member.get("mf_opening_ids", [])
        if ref in linked_funds and linked_funds[ref]["included"]
    )
    equity_balance, stored_equities = equity_opening(p, o)
    if mf_balance + stored_equities > other + 1e-6:
        raise ValueError("Linked opening holdings exceed reconciled other assets.")
    other = max(0.0, other - mf_balance - stored_equities)
    gold_balance = travel_balance = 0.0
    balances = dict.fromkeys(A + B, 0.0)
    balances[A[-1]] = o.get("Home", 0.0)
    rates = {k: monthly(p["mix"][k]["rate"]) for k in balances}
    mf_rate = monthly(sum(p["mix"][k]["rate"] * p["mix"][k]["weight"] / 100 for k in B))
    gold_rate = monthly(member.get("gold_rate", 0.0))
    house = mortgage(p)
    costs = sum(p[k] for k in ("registration", "stamp", "interiors", "other"))
    booked = prop = loan = arrears = opportunity = refund_due = 0.0
    cancelled = failed = purchased = False
    loan_start = month(p["disburse"]) if p["book"] else target
    rows = []

    def available(k):
        a = p["mix"][k]
        return a["immediate"] or (a["maturity"] and month(a["maturity"]) <= m)

    def spend(amount):
        for k in reversed(A):
            if available(k):
                take = min(balances[k], amount)
                balances[k] -= take
                amount -= take
        return amount

    def net():
        return (
            sum(balances.values())
            + cash
            + reserve
            + other
            + mf_balance
            + equity_balance
            + gold_balance
            + travel_balance
            + receivable
            + mid
            + fixed
            + pf_balance
            + booked
            + prop
            + refund_due
            - loan
            - owed
            - bank_debt
            - arrears
        )

    for i in range(12 * p["years"]):
        m = start + i
        d = label(m)
        opening_net = net()
        pf = (
            pf_rows[i]
            if pf_rows
            else dict(
                epf=pf_balance, epf_contribution=0.0, epf_interest=0.0, epf_accrued=0.0, eps=0.0
            )
        )
        pf_balance = pf["epf"]
        f = budget(p, m)
        investing = month(p["invest_start"]) <= m <= month(p["invest_end"])
        if not investing:
            for k in ("sip", "mf_sip", "gold_sip", "earmarked"):
                f[k] = 0.0
        salary = sum(f[k] for k in ("salary_a", "salary_b", "bonus", "overtime"))
        setup = p["setup"] if m == month(p["starts"]["side"]) else 0.0
        business = f["side"] - f["operations"] - setup
        side_tax = max(0.0, business) * p["side_tax"] / 100
        side = business - side_tax
        payout = p["chit_payout"] if p["payout_date"] == d else 0.0
        converted = min(receivable, payout)
        receivable -= converted
        j = m - month(p["personal_start"])
        personal = pay[j] if 0 <= j < len(pay) else 0.0
        owed = max(0.0, owed - personal)
        debt_cost = f["emi"] + f["extra"]
        interest = reduction = fees = 0.0
        if schedules:
            lines = [s[i] for s in schedules if i < len(s)]
            debt_cost, interest, reduction, fees = (
                sum(r[k] for r in lines) for k in ("payment", "interest", "principal", "fee")
            )
            bank_debt = sum(r["balance"] for r in lines)
        shock = m == month(p["shock_date"])
        surprise = p["shock_cost"] if shock else 0.0
        out = sum(
            f[k] for k in ("expenses", "household", "chit", "charges", "sip", "mf_sip", "gold_sip")
        )
        out += surprise + debt_cost + personal
        # Property events happen before this month's salary is received.
        early = closing = pre_emi = home_emi = home_interest = refund = loss = 0.0
        if p["book"] and not (cancelled or failed or purchased):
            if p["cancel"] == d:
                cancelled = True
                refund_due = booked * p["refund"] / 100
                loss = booked - refund_due
                booked = 0.0
            else:
                due = (p["deposit"] if p["booking"] == d else 0.0) + p["milestones"].get(d, 0.0)
                if due > 0:
                    if due > sum(balances[k] for k in A if available(k)) + 1e-6:
                        failed = True
                    else:
                        spend(due)
                        booked += due
                        early = due
                if m == loan_start and m < target and not failed:
                    loan = house["principal"]
                    booked += loan
        if cancelled and m == month(p["cancel"]) + p["refund_delay"]:
            refund, refund_due = refund_due, 0.0
            balances[A[-1]] += refund
        if loan and not purchased:
            pre_emi = loan * p["home_rate"] / 1200
        available_now = sum(balances[k] for k in A if available(k))
        remaining = max(0.0, p["price"] - booked)
        need = max(0.0, remaining - (0 if loan else house["principal"])) + costs
        gap = max(0.0, need - available_now) + max(0.0, p["reserve"] - reserve) + arrears
        if purchased:
            gap = need = 0.0
        ready = gap < 0.005 and not (failed or cancelled) and loan_start <= target
        if m == target and (p["buy"] or p["book"]) and ready:
            spend(need)
            closing, prop, booked = need, p["price"], 0.0
            purchased = True
            loan = house["principal"]
            pre_emi = 0.0
        if purchased and loan > 0.005:
            home_interest = loan * p["home_rate"] / 1200
            home_emi = min(loan + home_interest, house["emi"])
            loan = max(0.0, loan + home_interest - home_emi)
        out += home_emi + pre_emi
        surplus = salary - out
        free = surplus + side + payout
        # The transfer is internal. Assign the reported bills to each account.
        transfer = member.get("transfer", 0.0)
        partner_b_cash = (
            f["salary_b"]
            - transfer
            - f["household"]
            - f["chit"]
            - f["mf_sip"]
            - f["gold_sip"]
            - personal
        )
        partner_a_cash = free - partner_b_cash
        shortfall = max(0.0, -free)
        draw = min(reserve, shortfall)
        reserve -= draw
        missing = shortfall - draw
        use_cash = min(cash, missing)
        cash -= use_cash
        travel_draw = min(travel_balance, missing - use_cash)
        travel_balance -= travel_draw
        missing = spend(missing - use_cash - travel_draw)
        arrears += missing
        invest = max(0.0, free)
        cover = min(arrears, invest)
        arrears -= cover
        invest -= cover
        # The second account funds its earmarked liquid savings first, subject to
        # both that account's surplus and the remaining pooled household cash.
        earmarked = min(invest, f["earmarked"], max(0.0, partner_b_cash))
        invest -= earmarked
        direct_reserve = min(earmarked, max(0.0, p["reserve"] - reserve))
        travel_contribution = earmarked - direct_reserve
        # Allocate new contributions after expenses, SIP, debt and any arrears.
        # The remaining surplus is liquid unallocated cash.
        # Positive net side income increases the fixed salary investment target.
        # After its selected end month, the standard surplus allocation resumes.
        effective_target = None
        if investment_target is not None and (target_end is None or m <= target_end):
            effective_target = investment_target + max(0.0, side)
            if not investing:
                effective_target = 0.0
        allowed = invest if effective_target is None else min(invest, effective_target)
        if member and effective_target is not None:
            allowed = min(allowed, max(0.0, partner_a_cash))
        if not investing:
            allowed = 0.0
        cash_retained = invest - allowed
        cash += cash_retained
        invest = allowed
        # Attribute the pooled repayments and investments to the actual account surpluses.
        # The first account retains priority under the agreed monthly target.
        if member:
            cover_a = min(cover, max(0.0, partner_a_cash))
            cover_b = cover - cover_a
            invest_a = min(invest, max(0.0, partner_a_cash - cover_a))
            invest_b = invest - invest_a
            after_a = partner_a_cash - cover_a - invest_a
            after_b = partner_b_cash - cover_b - earmarked - invest_b
        else:
            cover_a = cover_b = invest_a = invest_b = after_a = after_b = None
        side_alloc = min(invest, max(0.0, side))
        a = (invest - side_alloc) * p["share"] / 100 + side_alloc * p["side_share"] / 100
        b = invest - a
        top_up = min(a, max(0.0, p["reserve"] - reserve - direct_reserve))
        contrib = {k: (a - top_up if k in A else b) * p["mix"][k]["weight"] / 100 for k in balances}
        gains = taxes = 0.0
        beginning = p["timing"] == "Beginning"

        def grow(value, amount, rate, tax, crash=False):
            nonlocal gains, taxes
            base = value + (amount if beginning else 0.0)
            gain = base * ((1 + rate) * (1 - p["shock"] / 100 if shock and crash else 1) - 1)
            drag = max(0.0, gain) * tax / 100
            gains += gain
            taxes += drag
            return value + amount + gain - drag

        for k in balances:
            balances[k] = grow(balances[k], contrib[k], rates[k], p["mix"][k]["tax"], k in EQUITY)
        reserve = grow(reserve, top_up + direct_reserve, rates[A[-1]], p["mix"][A[-1]]["tax"])
        travel_balance = grow(
            travel_balance, travel_contribution, rates[A[2]], p["mix"][A[2]]["tax"]
        )
        mf_balance = grow(mf_balance, f["mf_sip"], mf_rate, p["tax"], True)
        equity_balance = grow(
            equity_balance, 0.0, rates["Direct equity"], p["mix"]["Direct equity"]["tax"], True
        )
        gold_balance = grow(gold_balance, f["gold_sip"], gold_rate, 0.0)
        mid = grow(mid, f["sip"], monthly(p["mid_rate"]), p["tax"], True)
        fixed, matured, fixed_tax, fixed_gain = advance_fixed(deposits, p, m)
        taxes += fixed_tax
        gains += fixed_gain
        if not purchased and not cancelled and m < target:
            opportunity += (opportunity + max(0.0, booked - loan)) * sum(
                rates[k] * p["mix"][k]["weight"] / 100 for k in A
            )
        accessible = sum(balances[k] for k in A if available(k))
        home = sum(balances[k] for k in A)
        debt = bank_debt + loan + owed + arrears
        wealth = net()
        disposable = free + home_emi + pre_emi - payout - house["emi"]
        if purchased and not home_emi:
            disposable = free - payout
        income = salary + side
        rows.append(
            dict(
                month=d,
                opening=opening_net,
                salary=salary,
                net_side=side,
                scope="Selected schedules" if schedules else "Partial · excludes bank principal",
                as_of="Projected",
                side_tax=side_tax,
                setup=setup,
                payout=payout,
                converted_receivable=converted,
                chit_receivable=receivable,
                debt_payment=debt_cost,
                debt_interest=interest,
                debt_principal=reduction,
                debt_fees=fees,
                personal=personal,
                surprise=surprise,
                commitments=out,
                salary_surplus=surplus,
                free=free,
                deficit=shortfall,
                unfunded=arrears,
                investment_target=effective_target,
                new_investments=invest,
                cash_retained=cash_retained,
                transfer=transfer,
                partner_a_before_investment=partner_a_cash,
                partner_b_before_earmarked=partner_b_cash,
                partner_a_new_investments=invest_a,
                partner_b_new_investments=invest_b,
                partner_a_arrears_covered=cover_a,
                partner_b_arrears_covered=cover_b,
                partner_a_after_investment=after_a,
                partner_b_after_earmarked=partner_b_cash - earmarked if member else None,
                partner_b_after_investment=after_b,
                earmarked_contribution=earmarked,
                travel_contribution=travel_contribution,
                direct_reserve_contribution=direct_reserve,
                travel=travel_balance,
                travel_draw=travel_draw,
                additional_mf=mf_balance,
                existing_equity=equity_balance,
                additional_gold=gold_balance,
                contribution_a=a,
                contribution_b=b,
                contributions=a
                + b
                + f["sip"]
                + f["mf_sip"]
                + f["gold_sip"]
                + earmarked
                + pf["epf_contribution"],
                gains=gains + pf["epf_interest"],
                **{k: v for k, v in pf.items() if k != "month"},
                investment_tax=taxes,
                withdrawals=shortfall - missing + early + closing,
                reserve_draw=draw,
                reserve=reserve,
                home=home,
                home_available=accessible,
                diversified=sum(balances[k] for k in B),
                mid=mid,
                fixed=fixed,
                maturity=matured,
                cash=cash,
                other=other,
                liquid=cash + reserve + accessible + travel_balance,
                restricted=fixed
                + pf_balance
                + home
                - accessible
                + booked
                + refund_due
                + receivable,
                available_at_open=available_now,
                reserve_at_open=rows[-1]["reserve"] if rows else o.get("Emergency", 0.0),
                fees_and_taxes=taxes + side_tax + fees + f["charges"] + (costs if closing else 0.0),
                net=wealth,
                real=wealth / (1 + p["inflation"] / 100) ** ((i + 1) / 12),
                debt=debt,
                existing_debt=bank_debt if schedules else None,
                commitment_left=owed,
                mortgage=loan,
                property=prop,
                home_emi=home_emi,
                home_interest=home_interest,
                pre_emi=pre_emi,
                booking_payment=early,
                closing=closing,
                builder_credit=booked,
                refund=refund,
                cancellation_loss=loss,
                opportunity=opportunity,
                remaining=0 if purchased or cancelled else remaining,
                buyer_cash_due=need if not (purchased or cancelled) else 0.0,
                readiness_gap=gap,
                ready=ready,
                purchased=purchased,
                booking_failed=failed,
                cancelled=cancelled,
                disposable=disposable,
                dti=100 * (house["emi"] + debt_cost + personal) / income if income > 0 else None,
                **{f"input_{k}": v for k, v in f.items()},
                **balances,
            )
        )
    return rows


def scenarios(p):
    variants = {}
    for name, delta in (("Conservative", -3), ("Base", 0), ("Optimistic", 3), ("Market crash", 0)):
        q = deepcopy(p)
        for k in A + B:
            q["mix"][k]["rate"] = max(-99.0, q["mix"][k]["rate"] + delta)
        q["mid_rate"] = max(-99.0, q["mid_rate"] + delta)
        if name == "Conservative" and q.get("epf"):
            q["epf"]["rate"] = EPF_CONSERVATIVE_RATE
        if name == "Market crash":
            q["shock"] = 35.0
        variants[name] = q
    return variants


def stresses(p):
    shocks = {
        "No side income": dict(side=0.0),
        "Rate +2 pp": dict(home_rate=p["home_rate"] + 2),
        "Possession +12 months": dict(delay=p["delay"] + 12),
        "Unexpected expense": dict(shock_cost=p["salary_a"] + p["salary_b"]),
        "Chit +6 months": dict(
            payout_date=label(month(p["payout_date"]) + 6) if p["payout_date"] else ""
        ),
        "Existing loans +12 months": dict(target_close=label(month(p["target_close"]) + 12)),
    }
    if p["detailed"]:
        shocks["Regular payments only"] = shocks.pop("Existing loans +12 months")
    elif not p["release"]:
        shocks["Payments continue"] = shocks.pop("Existing loans +12 months")
    for person, display in zip(
        ("salary_a", "salary_b"), p.get("members", ["Partner A", "Partner B"])
    ):
        for n in (6, 12):
            shocks[f"{display} income lost · {n}m"] = dict(lost=person, unemployment=n)
    for pct in (20, 30, 40):
        shocks[f"Equity −{pct}%"] = dict(shock=pct)
    for name, changes in shocks.items():
        q = deepcopy(p)
        q.update(changes)
        if name == "No side income":
            for v in q["overrides"].values():
                v.pop("side", None)
        if name == "Regular payments only":
            for loan in q["loans"]:
                loan.update(extra=0.0, lock=1200)
                loan["changes"] = {}
        yield name, q
