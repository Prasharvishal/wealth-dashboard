"""Offline tests. No network access, no writes to the user's ledger."""

import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import db
import vault_engine as e
import vault_records as rec

HERE = Path(__file__).resolve().parent
PRIVATE = HERE / ".streamlit"
BENCH = PRIVATE / "benchmarks.private.json"


@unittest.skipUnless(BENCH.exists(), "Private acceptance fixture unavailable")
class HouseholdBenchmarks(unittest.TestCase):
    def setUp(self):
        self.p = json.loads((PRIVATE / "vault-plan.json").read_text())
        self.v = json.loads(BENCH.read_text())

    def check(self, name, value, tolerance=0.005):
        # Keep actual data out of failure messages.
        self.assertTrue(abs(value - self.v[name]) < tolerance, name)

    def test_salary_periods(self):
        r = e.project(self.p)
        for key, first, last in (
            ("first", 0, 6),
            ("middle", 6, 30),
            ("last", 30, 36),
            ("total", 0, 36),
        ):
            self.check(key, sum(t["salary_surplus"] for t in r[first:last]))
        self.assertTrue(round(sum(t["personal"] for t in r), 2) == self.p["personal"])
        self.assertTrue(r[5]["commitment_left"] < 0.005 and r[6]["personal"] == 0)

    def test_allocations(self):
        rows = e.project(self.p)[:36]
        for field, target in (
            ("contribution_a", "a"),
            ("contribution_b", "b"),
            ("input_sip", "sip"),
        ):
            self.check(target, sum(r[field] for r in rows))

    def test_side(self):
        rows = e.project({**self.p, "side": self.v["side"]})[:36]
        self.check("extra", sum(r["net_side"] for r in rows))
        self.check("all_a", sum(r["contribution_a"] for r in rows))

    def test_illustrations_before_tax(self):
        for k in e.A + e.B:
            self.p["mix"][k]["rate"] = 6 if k in e.A else 12
        t = e.project({**self.p, "mid_rate": 18})[35]
        self.check("growth_a", t["home"] + t["reserve"], 500)
        self.check("growth_b", t["diversified"], 500)
        self.check("growth_c", t["mid"], 500)


class Model(unittest.TestCase):
    def setUp(self):
        self.p = {**e.defaults(), "years": 4}

    def test_emi(self):
        self.assertAlmostEqual(e.payment(10000, 8, 10), 1037.03208936, 5)
        self.assertEqual(e.payment(1200, 0, 12), 100)
        terms = e.mortgage({**self.p, "price": 1000, "down": 200, "home_rate": 0, "term": 10})
        self.assertEqual((terms["ltv"], terms["interest"]), (80, 0))

    def test_principal_interest_fee_and_foreclosure(self):
        r = e.amortize(1000, 12, 100, 12)
        s = e.amortize(1000, 12, 100, 12, 50, 2, 1)
        self.assertEqual(r[0]["interest"], 10)
        self.assertEqual(s[0]["fee"], 0)
        self.assertEqual(s[1]["fee"], 1)
        self.assertAlmostEqual(sum(t["principal"] for t in s), 1000)
        self.assertLess(len(s), len(r))
        self.assertEqual(s[-1]["balance"], 0)
        self.assertEqual(len(e.amortize(120, 0, 100, 2, 20, 0, 0, False)), 2)
        with self.assertRaises(ValueError):
            e.amortize(1000, 12, 10, 100)

    def test_scheduled_debt_replaces_budget(self):
        loan = dict(
            balance=1000,
            rate=12,
            emi=110,
            term=12,
            extra=10,
            fee=0,
            lock=0,
            allow_close=True,
            include=True,
        )
        r = e.project({**self.p, "detailed": True, "loans": [loan], "emi": 999, "salary_a": 200})
        self.assertEqual(r[0]["salary_surplus"], 80)
        self.assertEqual(r[0]["debt"], 890)
        self.assertAlmostEqual(r[0]["net"], -810)
        self.assertEqual(r[12]["debt_payment"], 0)

    def test_months_overrides_and_growth(self):
        p = self.p
        p.update(salary_a=100, salary_growth=10, emi=10, overrides={"2027-03": {"emi": 1}})
        p["starts"]["salary_a"] = "2027-02"
        p["ends"]["emi"] = "2027-04"
        r = e.project(p)
        self.assertEqual(r[0]["salary"], 0)
        self.assertEqual(r[2]["salary_surplus"], 99)
        self.assertAlmostEqual(r[13]["salary_surplus"], 110)

    def test_separate_household_cashflow_and_investments(self):
        import vault_ui

        p = dict(
            self.p,
            salary_a=170.0,
            salary_b=160.0,
            emi=99.0,
            household=40.0,
            chit=15.0,
            personal=180.0,
            personal_payment=30.0,
            personal_months=6,
            investment_target=111.0,
            investment_target_end="2029-12",
            reserve=150.0,
        )
        p["ends"]["chit"] = "2027-06"
        p["member_budget"] = dict(
            transfer=50.0,
            second_chit=10.0,
            mf_sip=10.0,
            gold_sip=5.0,
            earmarked=45.0,
            earmarked_start="2027-07",
            gold_rate=0.0,
            mf_opening_ids=[1],
        )
        opening = {"Other": 100.0, "fund_sources": {1: dict(value=70.0, included=True)}}
        rows = e.project(p, opening)
        jan, jul = rows[0], rows[6]
        self.assertEqual(jan["salary"], 330.0)
        self.assertEqual(jan["net_side"], 0.0)
        self.assertEqual(jan["input_chit"], 25.0)
        self.assertEqual(jan["personal"], 30.0)
        self.assertEqual(jan["partner_a_before_investment"], 121.0)
        self.assertEqual(jan["partner_b_before_earmarked"], 0.0)
        self.assertEqual(jan["new_investments"], 111.0)
        self.assertEqual(jan["cash_retained"], 10.0)
        self.assertEqual(jan["opening"], -80.0)
        self.assertEqual(jan["additional_mf"], 80.0)
        self.assertEqual(jan["additional_gold"], 5.0)
        self.assertEqual(jan["other"], 30.0)
        self.assertEqual(jul["personal"], 0.0)
        self.assertEqual(jul["input_chit"], 10.0)
        self.assertEqual(jul["partner_b_before_earmarked"], 45.0)
        self.assertEqual(jul["earmarked_contribution"], 45.0)
        self.assertEqual(jul["new_investments"], 111.0)
        self.assertEqual(jul["cash_retained"], 10.0)
        self.assertEqual(jul["commitment_left"], 0.0)
        self.assertEqual(jul["direct_reserve_contribution"] + jul["travel_contribution"], 45.0)
        self.assertEqual(vault_ui.annual(rows)[0]["earmarked_contribution"], 270.0)
        p["member_budget"]["mf_sip_breakdown"] = [
            {"holding_id": 1, "label": "Fund A", "monthly": 5.0},
            {"holding_id": 2, "label": "Fund B", "monthly": 5.0},
        ]
        self.assertEqual(e.project(p, opening), rows)
        p["member_budget"]["mf_sip_breakdown"][1]["monthly"] = 6.0
        with self.assertRaises(ValueError):
            e.project(p, opening)

    def test_personal_payment_pending_balance(self):
        p = dict(self.p, personal=200.0, personal_months=6, personal_payment=30.0)
        self.assertEqual(e.personal_payments(p), [30.0] * 6)
        rows = e.project(p)
        self.assertEqual(rows[5]["commitment_left"], 20.0)
        self.assertEqual(rows[-1]["commitment_left"], 20.0)
        p["personal_clear_final"] = True
        self.assertEqual(e.personal_payments(p), [30.0] * 5 + [50.0])
        self.assertEqual(e.project(p)[5]["commitment_left"], 0.0)

    def test_single_fixed_rollover(self):
        p = dict(
            self.p,
            fixed=100.0,
            maturity="2027-01",
            proceeds=120.0,
            renewal=10.0,
            renewal_limit=1,
            cycle=1,
        )
        rows = e.project(p)
        self.assertAlmostEqual(rows[0]["fixed"], 120.0)
        self.assertAlmostEqual(rows[12]["fixed"], 132.0)
        self.assertAlmostEqual(rows[-1]["fixed"], 132.0)
        self.assertAlmostEqual(sum(r["maturity"] for r in rows), 252.0)

    def test_new_investment_target_excludes_sip_and_chit(self):
        import vault_ui

        plan = dict(
            self.p, salary_a=200.0, personal=240.0, sip=20.0, chit=10.0, investment_target=150.0
        )
        rows = e.project(plan)
        for row in rows[:6]:
            self.assertAlmostEqual(row["new_investments"], 130.0)
            self.assertEqual(row["cash_retained"], 0.0)
            self.assertAlmostEqual(row["contribution_a"] + row["contribution_b"], 130.0)
        july = rows[6]
        self.assertEqual(july["personal"], 0.0)
        self.assertEqual(july["new_investments"], 150.0)
        self.assertEqual(july["cash_retained"], 20.0)
        self.assertEqual(july["cash"], 20.0)
        self.assertEqual(july["input_sip"], 20.0)
        self.assertEqual(july["input_chit"], 10.0)
        uncapped = e.project(dict(plan, investment_target=None))
        self.assertAlmostEqual(july["net"], uncapped[6]["net"])
        year = vault_ui.annual(rows)[0]
        self.assertEqual(year["investment_target"], 1800.0)
        self.assertEqual(year["new_investments"], 1680.0)
        self.assertEqual(year["cash_retained"], 120.0)
        self.assertEqual(year["cash"], 120.0)

    def test_fixed_investment_target_window_and_side_income(self):
        p = dict(
            self.p,
            salary_a=200.0,
            investment_target=150.0,
            investment_target_end="2027-12",
            side=50.0,
            operations=10.0,
            side_tax=25.0,
        )
        rows = e.project(p)
        self.assertEqual(rows[0]["investment_target"], 150.0)
        self.assertEqual(rows[0]["new_investments"], 150.0)
        self.assertEqual(rows[6]["net_side"], 30.0)
        self.assertEqual(rows[6]["investment_target"], 180.0)
        self.assertEqual(rows[6]["new_investments"], 180.0)
        self.assertEqual(rows[6]["cash_retained"], 50.0)
        self.assertEqual(rows[12]["investment_target"], None)
        self.assertEqual(rows[12]["new_investments"], 230.0)
        self.assertEqual(rows[12]["cash_retained"], 0.0)
        with self.assertRaises(ValueError):
            e.project(dict(p, investment_target_end="2026-12"))

    def test_classic_flat_contribution_period(self):
        from fi_engine import FIInputs, project

        inp = FIInputs(
            monthly_contribution=100.0,
            current_corpus=0.0,
            pf_monthly=0.0,
            nps_monthly=0.0,
            return_pct=0.0,
            contribution_stepup_pct=8.0,
            contribution_flat_years=3,
        )
        rows = project(inp).rows
        self.assertEqual([row.growth_nominal for row in rows[1:4]], [1200.0, 2400.0, 3600.0])
        self.assertAlmostEqual(rows[4].growth_nominal, 4896.0)

    def test_new_investment_target_respects_arrears_and_dates(self):
        p = dict(
            self.p,
            salary_a=100.0,
            expenses=20.0,
            investment_target=50.0,
            invest_end="2027-02",
            overrides={"2027-01": {"salary_a": 10.0}},
        )
        jan, feb, mar = e.project(p)[:3]
        self.assertEqual(jan["unfunded"], 10.0)
        self.assertEqual(jan["new_investments"], 0.0)
        self.assertEqual(feb["unfunded"], 0.0)
        self.assertEqual(feb["new_investments"], 50.0)
        self.assertEqual(feb["cash_retained"], 20.0)
        self.assertEqual(mar["investment_target"], 0.0)
        self.assertEqual(mar["new_investments"], 0.0)
        self.assertEqual(mar["cash_retained"], 80.0)
        zero = e.project(dict(p, investment_target=0.0))
        self.assertTrue(all(r["new_investments"] == 0 for r in zero))
        with self.assertRaises(ValueError):
            e.project(dict(p, investment_target=-1.0))

    def test_deficit_never_invested(self):
        t = e.project({**self.p, "expenses": 8, "salary_a": 2}, {"Emergency": 4, "Cash": 1})[0]
        self.assertEqual(
            (t["reserve"], t["unfunded"], t["contribution_a"], t["net"]), (0, 1, 0, -1)
        )

    def test_side_tax_costs(self):
        p = {**self.p, "setup": 20, "operations": 10, "side_tax": 10, "side": 50}
        r = e.project(p)
        self.assertEqual((r[5]["net_side"], r[6]["net_side"], r[7]["net_side"]), (0, 18, 36))
        self.assertAlmostEqual(r[7]["contribution_a"], 36)

    def test_compound_timing_and_losses(self):
        p = {**self.p, "salary_a": 20, "sip": 20, "mid": 100, "mid_rate": -10}
        r = e.project(p)
        s = e.project({**p, "timing": "Beginning"})
        self.assertAlmostEqual(r[0]["mid"], 100 * 0.9 ** (1 / 12) + 20)
        self.assertAlmostEqual(s[0]["mid"], 120 * 0.9 ** (1 / 12))
        self.assertAlmostEqual(e.project({**p, "sip": 0})[11]["mid"], 90)
        self.assertEqual(r[0]["contribution_a"], 0)

    def test_allocation_guard(self):
        for k in e.A[0], e.B[0]:
            p = e.defaults()
            p["mix"][k]["weight"] += 1
            with self.assertRaises(ValueError):
                e.project(p)
        with self.assertRaises(ValueError):
            e.project({**self.p, "share": 101})

    def test_opening_replacement(self):
        o = {"Mid-Cap": 90, "Fixed": 70, "Other": 20}
        p = {**self.p, "mid": 100, "fixed": 100}
        self.assertEqual(e.project(p, o)[0]["net"], 220)
        self.assertEqual(e.project({**p, "reported": False}, o)[0]["net"], 180)
        self.assertEqual(e.project(p, o)[0]["liquid"], 0)

    def test_payout_replaces_receivable(self):
        p = {**self.p, "payout_date": "2027-03", "chit_payout": 100}
        rows = e.project(p, {"Chit receivable": 100})
        self.assertAlmostEqual(rows[2]["net"], 100)
        self.assertAlmostEqual(rows[2]["chit_receivable"], 0)
        self.assertAlmostEqual(sum(r["payout"] for r in rows), 100)

    def retirement(self):
        cfg = dict(
            ids=[1, 2],
            start="2027-01",
            end="",
            monthly=[100.0, 200.0],
            pension=25.0,
            rate=12.0,
            step=0.0,
        )
        rows = [
            dict(
                id=i,
                kind="holding",
                category="epf",
                life="Active",
                status="Verified",
                role="EPF",
                asof="2026-12-08",
                value=i * 1000,
                review="",
                row={},
                meta={},
            )
            for i in (1, 2)
        ]
        return dict(self.p, epf=cfg), rec.projection_inputs(rows)

    def test_epf_excludes_pension_and_liquid_funds(self):
        p, o = self.retirement()
        rows = e.project(p, o)
        self.assertEqual(o["EPF"], 3000)
        self.assertEqual(rows[0]["opening"], 3000)
        self.assertEqual(rows[0]["eps"], 25)
        self.assertEqual(rows[0]["contributions"], 300)
        self.assertEqual(rows[0]["epf"], 3300)
        for row in rows:
            self.assertEqual(row["net"], row["epf"])
            self.assertEqual(row["restricted"], row["epf"])
            self.assertTrue(row["liquid"] == row["free"] == row["available_at_open"] == 0)
        self.assertEqual(e.project(self.p, o)[-1]["net"], 3000)

    def test_epf_monthly_basis_annual_credit(self):
        import vault_ui

        p, o = self.retirement()
        r = e.project(p, o)
        self.assertEqual([x["epf_accrued"] for x in r[:3]], [30, 63, 0])
        self.assertEqual([x["epf_interest"] for x in r[:4]], [0, 0, 99, 0])
        self.assertEqual(r[2]["epf"], 3999)
        self.assertEqual(r[3]["epf_accrued"], 39.99)
        year = vault_ui.annual(r)[0]
        self.assertEqual(year["epf"], 6699)
        self.assertEqual(year["epf_contribution"], 3600)
        self.assertEqual(year["epf_interest"], 99)
        self.assertEqual(year["eps"], 300)

    def test_epf_anchor_and_stop(self):
        p, o = self.retirement()
        o["epf_sources"][1]["asof"] = "2027-02-16"
        p["epf"].update(step=10.0, rate=0.0, end="2028-01")
        rows = e.project(p, o)
        self.assertEqual([x["epf_contribution"] for x in rows[:3]], [200, 200, 300])
        self.assertEqual(rows[12]["epf_contribution"], 330)
        self.assertEqual(rows[13]["epf_contribution"], 0)
        self.assertEqual(rows[13]["eps"], 0)
        self.assertEqual(rows[-1]["epf"], 6730)

    def test_epf_reference_and_conservative_scenarios(self):
        import vault_ui

        p, opening = self.retirement()
        p["epf"]["rate"] = e.EPF_REFERENCE_RATE
        scenarios = e.scenarios(p)
        self.assertEqual(scenarios["Conservative"]["epf"]["rate"], 7.5)
        for name in ("Base", "Optimistic", "Market crash"):
            self.assertEqual(scenarios[name]["epf"]["rate"], 8.25)
        base = e.project(scenarios["Base"], opening)
        conservative = e.project(scenarios["Conservative"], opening)
        self.assertEqual(p["epf"]["rate"], 8.25)
        self.assertGreater(base[-1]["epf"], conservative[-1]["epf"])
        self.assertEqual([r["liquid"] for r in base], [r["liquid"] for r in conservative])
        self.assertEqual(
            [r["epf_contribution"] for r in base], [r["epf_contribution"] for r in conservative]
        )
        self.assertEqual([r["eps"] for r in base], [r["eps"] for r in conservative])
        summary = vault_ui.summary("Conservative", scenarios["Conservative"], opening)
        self.assertEqual(summary["EPF rate (%)"], 7.5)
        self.assertEqual(summary["End EPF"], conservative[-1]["epf"])

    def test_classic_pf_scenarios(self):
        from fi_engine import FIInputs, project, run_scenarios

        p = FIInputs(pf_current=10000.0, pf_monthly=200.0)
        self.assertEqual(p.pf_return_pct, 8.25)
        r = run_scenarios(p)
        self.assertEqual(
            r[8.0].rows[-1].pf_nominal,
            project(FIInputs(**{**p.__dict__, "pf_return_pct": 7.5})).rows[-1].pf_nominal,
        )
        self.assertGreater(r[10.0].rows[-1].pf_nominal, r[8.0].rows[-1].pf_nominal)
        self.assertEqual(r[10.0].rows[-1].pf_nominal, r[12.0].rows[-1].pf_nominal)

    def test_epf_link_safety(self):
        p, o = self.retirement()
        for invalid in (
            dict(ids=[1, 1]),
            dict(ids=[1, 3]),
            dict(rate=-1),
            dict(monthly=[-1, 2]),
            dict(end="2026-12"),
        ):
            with self.assertRaises(ValueError):
                e.project(dict(p, epf={**p["epf"], **invalid}), o)
        o["epf_sources"][1]["changed"] = True
        with self.assertRaises(ValueError):
            e.project(p, o)

    def linked(self):
        p = dict(self.p, fixed_ids=[1, 2, 3], fixed=999, proceeds=888, maturity="2027-01")
        rows = []
        for ref, due, mark, amount in [
            (1, "2027-03-05", 100, 125),
            (2, "2027-03-29", 200, 250),
            (3, "2027-05-01", 300, 375),
        ]:
            rows.append(
                dict(
                    kind="holding",
                    id=ref,
                    life="Active",
                    role="Fixed",
                    status="Verified" if ref == 2 else "Estimated",
                    review="",
                    value=mark,
                    row=dict(maturity_date=due),
                    meta=dict(maturity_amount=amount, pledged_to=7 if ref == 2 else None),
                )
            )
        return p, rows

    def test_individual_replacement_and_combined_month(self):
        p, rows = self.linked()
        inputs = rec.projection_inputs(rows)
        run = e.project(p, inputs)
        self.assertEqual(run, e.project(p, inputs))
        self.assertEqual([x["fixed"] for x in run[:5]], [600, 600, 675, 675, 750])
        self.assertEqual([x["maturity"] for x in run[:5]], [0, 0, 375, 0, 375])
        self.assertEqual(run[0]["opening"], 600)
        self.assertEqual(run[-1]["net"], 750)
        self.assertEqual(sum(x["maturity"] for x in run), 750)
        self.assertTrue(all(x["available_at_open"] == x["liquid"] == x["home"] == 0 for x in run))
        self.assertTrue(all(x["restricted"] == x["fixed"] for x in run))

    def test_individual_renewal_preserves_pledge(self):
        p, rows = self.linked()
        p.update(cycle=1, renewal=10, fixed_tax=10)
        run = e.project(p, rec.projection_inputs(rows))
        self.assertEqual(run[2]["maturity"], 367.5)
        # Only the first, unpledged holding renews in the following March.
        self.assertAlmostEqual(run[14]["maturity"], 122.5 * 1.09)
        self.assertAlmostEqual(run[14]["fixed"], 245 + 122.5 * 1.09 + 367.5 * (1.10 ** (10 / 12)))
        self.assertEqual(run[14]["liquid"], 0)

    def test_verified_archived_and_changed_certificates(self):
        p, rows = self.linked()
        run = e.project(dict(p, reported=False), rec.projection_inputs(rows))
        self.assertEqual((run[0]["fixed"], run[-1]["fixed"]), (200, 250))
        rows[1]["life"] = "Redeemed"
        run = e.project(p, rec.projection_inputs(rows))
        self.assertEqual((run[0]["fixed"], run[-1]["fixed"]), (400, 500))
        rows[0]["review"] = "Source changed"
        with self.assertRaises(ValueError):
            e.project(p, rec.projection_inputs(rows))

    def test_invalid_links_never_fall_back_to_aggregate(self):
        p, rows = self.linked()
        for ids in ([], [1, 1], [1, 4], ["1"], [True]):
            with self.assertRaises(ValueError):
                e.project(dict(p, fixed_ids=ids), rec.projection_inputs(rows))
        with self.assertRaises(ValueError):
            e.project(p)
        rows[0]["meta"]["maturity_amount"] = None
        with self.assertRaises(ValueError):
            e.project(p, rec.projection_inputs(rows))

    def test_maturity_replaces_accrual(self):
        p = {
            **self.p,
            "fixed": 100,
            "fixed_rate": 10,
            "maturity": "2027-12",
            "proceeds": 120,
            "fixed_tax": 10,
            "renewal": 5,
            "cycle": 1,
        }
        r = e.project(p)
        self.assertAlmostEqual(r[11]["fixed"], 118)
        self.assertAlmostEqual(r[23]["fixed"], 118 + 118 * 0.05 * 0.9)
        self.assertEqual(r[23]["liquid"], 0)

    def home(self, **kwargs):
        return {
            **self.p,
            "price": 1000,
            "down": 400,
            "home_rate": 0,
            "term": 10,
            "book": True,
            "deposit": 100,
            "milestones": {"2029-01": 100},
            "reserve": 50,
            **kwargs,
        }

    def test_booking_paid_once(self):
        p = self.home()
        r = e.project(p, {"Home": 400, "Emergency": 50})
        self.assertEqual(r[12]["home"], 300)
        self.assertEqual(r[12]["remaining"], 900)
        self.assertEqual(r[24]["remaining"], 800)
        self.assertTrue(r[36]["purchased"])
        self.assertEqual(r[36]["closing"], 200)
        self.assertEqual(r[36]["mortgage"], 595)
        self.assertAlmostEqual(r[36]["net"], 450)
        self.assertEqual(r[36]["reserve"], 45)  # no pay, EMI draws reserve after purchase

    def test_delayed_possession_and_pre_emi(self):
        p = self.home(delay=3, home_rate=12, salary_a=10, share=0)
        r = e.project(p, {"Home": 400, "Emergency": 50})
        self.assertAlmostEqual(sum(t["pre_emi"] for t in r), 18)
        self.assertEqual(r[36]["builder_credit"], 800)
        self.assertEqual(r[39]["closing"], 200)
        self.assertTrue(r[39]["purchased"])

    def test_insufficient_and_restricted(self):
        r = e.project(self.home(fixed=1000, mid=1000), {"Emergency": 200})
        self.assertTrue(r[12]["booking_failed"])
        self.assertFalse(r[36]["purchased"])
        self.assertEqual(r[36]["reserve"], 200)
        self.assertFalse(e.project(self.home(), {"Home": 400, "Emergency": 40})[36]["purchased"])

    def test_cancel_and_refund(self):
        r = e.project(self.home(cancel="2028-02", refund=80, refund_delay=2), {"Home": 400})
        self.assertEqual(r[13]["cancellation_loss"], 20)
        self.assertEqual(r[15]["home"], 380)
        self.assertEqual(r[-1]["property"], 0)
        self.assertEqual(r[-1]["net"], 380)

    def test_stress(self):
        p = {**self.p, "shock_date": "2027-01", "mid": 100, "salary_a": 9, "salary_b": 11}
        variants = dict(e.stresses(p))
        self.assertEqual(len(variants), 13)
        self.assertEqual(e.project(variants["Equity −40%"])[0]["mid"], 60)
        self.assertEqual(e.project(variants["Partner A income lost · 6m"])[5]["salary"], 11)
        self.assertEqual(e.project(variants["Partner A income lost · 6m"])[6]["salary"], 20)

    def test_historical_xirr(self):
        r, n = rec.historical_return([dict(date="2021-01-01", amount=-100)], "2022-01-01", 110)
        self.assertAlmostEqual(r, 0.1, 5)
        self.assertEqual(n, 1)
        with self.assertRaises(ValueError):
            rec.historical_return([], "2022-01-01", 110)


class Storage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        mock = patch.multiple(
            db, DB_PATH=temp.name + "/test.db", _BACKEND="sqlite", _TURSO_ERROR=None
        )
        credentials = patch.object(db, "_turso_creds", return_value=(None, None))
        credentials.start()
        self.addCleanup(credentials.stop)
        mock.start()
        self.addCleanup(mock.stop)
        db.init_db()
        db.add_holding("Synthetic", "Other", "manual", "", 2, 10, "2024-01-01", 12)
        self.row = db.get_holdings()[0]
        db._ensure_transactions_table()
        db.execute(
            "INSERT INTO transactions(date,holding_id,asset_name,kind,units,amount) VALUES('2024-01-01',1,'Synthetic','BUY',2,20)"
        )
        self.data = dict(
            role="Other", life="Active", status="Verified", asof="2024-01-01", notes="Test"
        )

    def current(self):
        h, loans, t, rev, _ = rec.snapshot()
        return rec.inventory(h, loans, t, rec.latest(rev))

    def test_additive_and_scenario_isolation(self):
        before = db.get_holdings()
        rec.save("scenario", "Test", dict(plan=e.defaults()), "tester")
        rec.save("scenario", "Test", dict(plan={**e.defaults(), "years": 3}), "tester", 1)
        self.assertEqual(rec.latest(rec.snapshot()[3])[("scenario", "Test")]["plan"]["years"], 3)
        self.assertEqual(before, db.get_holdings())
        self.assertEqual(db.query_scalar("pragma integrity_check"), "ok")

    def test_reconciliation_and_stale_edit(self):
        rec.save("holding", 1, self.data, "tester", original=self.row, changes={"quantity": 3.0})
        self.assertEqual(rec.totals(self.current())["net"], 36)
        with self.assertRaises(sqlite3.IntegrityError):
            rec.save(
                "holding", 1, self.data, "tester", 1, original=self.row, changes={"quantity": 4.0}
            )
        self.assertEqual(len(rec.snapshot()[3]), 1)
        db.update_holding(1, manual_price=18.0)
        self.assertEqual(rec.totals(self.current())["net"], 0)

    def test_archive_excludes_and_preserves(self):
        for i, life in enumerate(["Archived", "Closed", "Redeemed"]):
            rec.save("holding", 1, {**self.data, "life": life}, "tester", i, original=self.row)
            self.assertEqual(rec.totals(self.current(), False)["net"], 0)
            self.assertFalse(db.get_holdings())
            self.assertEqual(len(db.get_transactions()), 1)
        rec.save("holding", 1, self.data, "tester", 3, original=self.row)
        self.assertEqual(len(db.get_holdings()), 1)

    def test_loan_edit_and_close(self):
        db.add_liability("Synthetic loan", 100, 120, emi=12, rate_pct=6, tenure_months=10)
        original = db.get_liabilities()[0]
        data = {**self.data, "role": "Loan"}
        rec.save(
            "liability",
            original["id"],
            data,
            "tester",
            original=original,
            changes={"outstanding": 80.0},
        )
        edited = db.get_liabilities()[0]
        self.assertEqual(edited["outstanding"], 80)
        self.assertEqual(rec.totals(self.current())["net"], -80)
        rec.save(
            "liability", edited["id"], {**data, "life": "Closed"}, "tester", 1, original=edited
        )
        self.assertEqual(rec.totals(self.current())["net"], 0)
        self.assertFalse(db.get_liabilities())
        self.assertEqual(len(rec.snapshot()[1]), 1)

    def test_sold_and_partial_sales(self):
        db.execute(
            "INSERT INTO transactions(date,holding_id,asset_name,kind,units,amount) VALUES('2025-01-01',1,'Synthetic','SELL',1,10)"
        )
        self.assertTrue(db.get_holdings())
        db.execute(
            "INSERT INTO transactions(date,holding_id,asset_name,kind,units,amount) VALUES('2025-01-02',1,'Synthetic','SELL',1,10)"
        )
        self.assertFalse(db.get_holdings())

    def test_shared_gate_fails_closed(self):
        import vault_login as login

        current, old = os.urandom(24).hex(), os.urandom(24).hex()
        db._atomic_batch(login.provision(current))
        with patch.object(db, "backend_name", return_value="turso"):
            self.assertEqual(login.check(old, old, True), "invalid")
            self.assertEqual(login.check(current, old, True), "ok")
            db._atomic_batch(login.provision(old))
            self.assertEqual(login.check(current, current, True), "invalid")
            self.assertEqual(login.check(old, current, True), "ok")
        self.assertEqual(login.check(old, old, True), "offline")

    def test_no_password_and_unavailable_cloud(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_file(str(HERE / "app.py"), default_timeout=30)
        app.secrets["app_password"] = ""
        with (
            patch.dict(os.environ, {"MAVI_VAULT_PASSWORD": ""}),
            patch.object(db, "query", side_effect=AssertionError("Read despite lock")),
        ):
            app.run()
            self.assertTrue(app.error)
            self.assertFalse(app.text_input or app.metric or app.exception)
            app.session_state["vault_v2_authed"] = True
            with patch.object(db, "_TURSO_ERROR", "offline"):
                app.run()
                self.assertTrue(app.error)
                self.assertFalse(app.metric or app.exception)

    def test_passbook_confirmation_preserves_transactions(self):
        from datetime import date
        from streamlit.testing.v1 import AppTest
        import vault_ui

        for label in ("One", "Two"):
            db.add_holding(label, "Other", "epf", "", 1, 85, "2024-01-01", 100)
        rows = [r for r in self.current() if r["category"] == "epf"]
        cfg = dict(
            ids=[r["id"] for r in rows],
            start="2027-01",
            end="",
            monthly=[80.0, 40.0],
            pension=4.0,
            rate=7.0,
            step=0.0,
        )
        app = AppTest.from_file(str(HERE / "app.py"), default_timeout=30)
        app.session_state["vault_v2_authed"] = True
        app.session_state["vault_page"] = vault_ui.PAGES[13]
        app.session_state["family_plan"] = dict(e.defaults(), epf=cfg, reported=True)
        app.run()
        self.assertFalse(app.exception or app.error)

        def submit():
            next(b for b in app.button if b.label == "Confirm passbook update").click().run()

        next(w for w in app.number_input if w.label.startswith("New full")).set_value(250.0)
        next(w for w in app.date_input if w.label == "Statement date").set_value(date(2025, 3, 1))
        submit()
        self.assertTrue(app.error)
        self.assertFalse(rec.snapshot()[3])
        next(w for w in app.checkbox if "passbook" in w.label).check()
        submit()
        self.assertFalse(app.error or app.exception)
        changed = [r for r in self.current() if r["category"] == "epf"]
        self.assertEqual([r["value"] for r in changed], [250, 100])
        self.assertEqual(changed[0]["row"]["buy_price"], 85)
        self.assertEqual(len(db.get_transactions()), 1)
        self.assertEqual(len(rec.snapshot()[3]), 1)

    def test_reconciliation_ui(self):
        from streamlit.testing.v1 import AppTest
        import vault_ui

        with patch.object(vault_ui, "PROFILE", Path(db.DB_PATH + ".absent")):
            app = AppTest.from_file(str(HERE / "app.py"), default_timeout=30)
            app.session_state["vault_v2_authed"] = True
            app.session_state["vault_page"] = vault_ui.PAGES[1]
            app.run()
            next(w for w in app.selectbox if w.label == "Lifecycle").select("Archived")
            app.checkbox[0].check()
            next(b for b in app.button if b.label == "Record reconciliation").click().run()
            self.assertFalse(app.error or app.exception)
            self.assertFalse(db.get_holdings())
            self.assertEqual(len(db.get_transactions()), 1)

    def test_gate_and_pages(self):
        import vault_ui
        from streamlit.testing.v1 import AppTest

        with patch.object(vault_ui, "PROFILE", Path(db.DB_PATH + ".absent")):
            app = AppTest.from_file(str(HERE / "app.py"), default_timeout=30)
            app.secrets["app_password"] = os.urandom(24).hex()
            with patch.object(db, "query", side_effect=AssertionError("Pre-login read")):
                app.run()
                self.assertFalse(app.exception or app.metric)
                app.text_input[0].set_value("invalid")
                app.button[0].click().run()
                self.assertTrue(app.error)
                self.assertFalse(app.metric or app.exception)
            app.text_input[0].set_value(app.secrets["app_password"])
            app.button[0].click().run()
            self.assertTrue(app.metric)
            for page in vault_ui.PAGES:
                app.selectbox(key="vault_page").select(page).run()
                self.assertFalse(app.error or app.exception, page)
            app.selectbox(key="vault_page").select(vault_ui.PAGES[11]).run()
            app.text_input[0].set_value("Test").run()
            next(b for b in app.button if b.label == "Save named scenario").click().run()
            self.assertIn(("scenario", "Test"), rec.latest(rec.snapshot()[3]))
            app.selectbox(key="vault_page").select(vault_ui.PAGES[2]).run()
            next(n for n in app.number_input if "Partner A" in n.label).set_value(800.0).run()
            self.assertEqual(app.session_state["family_plan"]["salary_a"], 800)
            app.selectbox(key="vault_page").select(vault_ui.PAGES[11]).run()
            next(b for b in app.button if b.label == "Load selected plan").click().run()
            self.assertEqual(app.session_state["family_plan"]["salary_a"], 0)
            next(b for b in app.button if b.label == "Lock Vault").click().run()
            self.assertFalse(app.metric or app.exception)


if __name__ == "__main__":
    unittest.main()
