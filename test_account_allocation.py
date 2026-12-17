"""Regression checks for allocating household investments by available account balances."""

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
    def test_fixed_target_then_full_surplus(self):
        p = plan()
        p.update(investment_target=60.0, investment_target_end="2027-01")
        rows = engine.project(p)
        first, second = rows[:2]
        self.assertEqual(first["new_investments"], 60.0)
        self.assertEqual(first["partner_a_new_investments"], 60.0)
        self.assertEqual(first["partner_b_new_investments"], 0.0)
        self.assertEqual(first["cash_retained"], 75.0)
        self.assertEqual(second["new_investments"], 135.0)
        self.assertEqual(second["partner_a_new_investments"], 90.0)
        self.assertEqual(second["partner_b_new_investments"], 45.0)
        self.assertEqual(second["partner_a_after_investment"], 0.0)
        self.assertEqual(second["partner_b_after_investment"], 0.0)
        year = vault_ui.annual(rows)[0]
        self.assertEqual(
            year["partner_a_new_investments"] + year["partner_b_new_investments"],
            year["new_investments"],
        )

    def test_arrears_draw_from_available_cash_before_investment(self):
        p = plan()
        p["overrides"]["2027-01"] = {"salary_a": 0.0, "salary_b": 0.0}
        first, second = engine.project(p)[:2]
        self.assertEqual(first["unfunded"], 30.0)
        self.assertEqual(first["new_investments"], 0.0)
        self.assertEqual(second["partner_a_arrears_covered"], 30.0)
        self.assertEqual(second["partner_b_arrears_covered"], 0.0)
        self.assertEqual(second["partner_a_new_investments"], 60.0)
        self.assertEqual(second["partner_b_new_investments"], 45.0)
        self.assertEqual(second["new_investments"], 105.0)
        self.assertEqual(second["partner_a_after_investment"], 0.0)
        self.assertEqual(second["partner_b_after_investment"], 0.0)
