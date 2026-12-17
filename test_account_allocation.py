"""Regression checks for pooled joint investments after household commitments."""

from unittest import TestCase

import vault_engine as engine
import vault_ui


def plan():
    p = engine.defaults()
    p.update(years=1, salary_a=100.0, salary_b=80.0, expenses=20.0, household=10.0)
    p["member_budget"] = dict(
        transfer=10.0,
        second_chit=0.0,
        mf_sip=0.0,
        gold_sip=0.0,
        earmarked=15.0,
        earmarked_start=p["start"],
        gold_rate=0.0,
    )
    return p


class AccountAllocation(TestCase):
    def test_joint_target_then_full_surplus(self):
        p = plan()
        p.update(investment_target=120.0, investment_target_end="2027-01")
        rows = engine.project(p)
        first, second = rows[:2]
        self.assertEqual(first["partner_a_before_investment"], 90.0)
        self.assertEqual(first["new_investments"], 120.0)
        self.assertEqual(first["cash_retained"], 15.0)
        self.assertEqual(second["new_investments"], 135.0)
        self.assertEqual(second["cash_retained"], 0.0)
        self.assertEqual(second["earmarked_contribution"], 15.0)
        self.assertNotIn("partner_a_new_investments", second)
        self.assertNotIn("partner_b_new_investments", second)
        year = vault_ui.annual(rows)[0]
        self.assertEqual(year["new_investments"], sum(r["new_investments"] for r in rows))
        self.assertNotIn("partner_a_new_investments", year)
        self.assertNotIn("partner_b_new_investments", year)

    def test_arrears_covered_before_joint_investment(self):
        p = plan()
        p["overrides"]["2027-01"] = {"salary_a": 0.0, "salary_b": 0.0}
        first, second = engine.project(p)[:2]
        self.assertEqual(first["unfunded"], 30.0)
        self.assertEqual(first["new_investments"], 0.0)
        self.assertEqual(second["unfunded"], 0.0)
        self.assertEqual(second["new_investments"], 105.0)
        self.assertEqual(second["earmarked_contribution"], 15.0)
        self.assertEqual(second["cash_retained"], 0.0)

    def test_fixed_emergency_target_uses_joint_surplus(self):
        p = plan()
        p["overrides"]["2027-01"] = {"salary_b": 15.0}
        p["overrides"]["2027-02"] = {"salary_a": 25.0, "salary_b": 10.0}
        first, second = engine.project(p)[:2]
        self.assertEqual(first["partner_b_before_earmarked"], -5.0)
        self.assertEqual(first["earmarked_contribution"], 15.0)
        self.assertEqual(first["new_investments"], 70.0)
        self.assertEqual(first["earmarked_shortfall"], 0.0)
        self.assertEqual(second["earmarked_contribution"], 5.0)
        self.assertEqual(second["new_investments"], 0.0)
        self.assertEqual(second["earmarked_shortfall"], 10.0)
        self.assertEqual(vault_ui.annual(engine.project(p))[0]["earmarked_shortfall"], 10.0)
