"""Synthetic offline regression for accrued certificates and one-time renewal."""

from datetime import date
from unittest import TestCase

import vault_engine as engine


class NSCAccrual(TestCase):
    def test_annual_interest_and_partial_year(self):
        start = date(2022, 1, 1)
        due = date(2027, 1, 1)
        rate = 5.0
        self.assertEqual(engine.nsc_accrued(100.0, start, due, start, rate), 100.0)
        self.assertEqual(engine.nsc_accrued(100.0, start, due, date(2023, 1, 1), rate), 105.0)
        self.assertEqual(engine.nsc_accrued(100.0, start, due, date(2023, 7, 1), rate), 107.60)
        self.assertEqual(engine.nsc_accrued(100.0, start, due, date(2030, 1, 1), rate), 127.63)

    def test_linked_estimate_and_release_condition(self):
        start = date(2023, 2, 1)
        due = date(2028, 2, 1)
        anchor = date(2026, 11, 12)
        rate = 5.5
        principal = 230.0
        mark = engine.nsc_accrued(principal, start, due, anchor, rate)
        expected = engine.nsc_accrued(principal, start, due, due, rate)
        certificate = {
            "value": mark,
            "life": "Active",
            "role": "Fixed",
            "changed": False,
            "verified": False,
            "date": due.isoformat(),
            "amount": expected,
            "pledged": False,
            "accrual": dict(
                principal=principal,
                issue=start.isoformat(),
                maturity=due.isoformat(),
                asof=anchor.isoformat(),
                rate=rate,
            ),
        }
        opening = {"fixed_sources": {1: certificate}}
        plan = dict(
            engine.defaults(), years=4, fixed_ids=[1], cycle=1, renewal=6.0, renewal_limit=1
        )
        rows = engine.project(plan, opening)
        self.assertEqual(rows[0]["opening"], mark)
        self.assertEqual(
            rows[0]["fixed"], engine.nsc_accrued(principal, start, due, date(2027, 1, 31), rate)
        )
        self.assertEqual(rows[13]["maturity"], expected)
        final = expected * 1.06
        self.assertAlmostEqual(rows[25]["maturity"], final)
        self.assertAlmostEqual(rows[-1]["fixed"], final)
        self.assertTrue(all(row["liquid"] == 0 for row in rows))
        certificate["pledged"] = True
        restricted = engine.project(plan, opening)
        self.assertEqual(restricted[-1]["fixed"], expected)
        self.assertEqual(sum(row["maturity"] for row in restricted), expected)
