"""Regression checks for the integrated four-horizon projection view."""

from copy import deepcopy
from unittest import TestCase

import vault_engine as engine
import vault_ui


class HorizonSummary(TestCase):
    def test_four_horizons_derive_from_the_same_model(self):
        p = engine.defaults()
        p.update(years=1, salary_a=100.0)
        original = deepcopy(p)
        results = vault_ui.horizon_projections(p, {"Other": 200.0})
        self.assertEqual(p, original)
        self.assertEqual(len(results["Base"]), 240)
        self.assertEqual(results["Base"], engine.project({**p, "years": 20}, {"Other": 200.0}))
        self.assertEqual(
            [results["Base"][year * 12 - 1]["month"] for year in vault_ui.HORIZONS],
            ["2027-12", "2036-12", "2041-12", "2046-12"],
        )
        self.assertEqual(results["Base"][11]["net"], 1400.0)
        self.assertEqual(results["Base"][-1]["net"], 24200.0)

    def test_recalculates_given_updated_saved_inputs_and_ledger(self):
        p = engine.defaults()
        p.update(years=2, salary_a=100.0)
        initial = vault_ui.horizon_projections(p, {"Other": 200.0})
        changed_opening = vault_ui.horizon_projections(p, {"Other": 250.0})
        revised = vault_ui.horizon_projections({**p, "salary_a": 120.0}, {"Other": 250.0})
        for year in vault_ui.HORIZONS:
            i = year * 12 - 1
            self.assertAlmostEqual(
                changed_opening["Base"][i]["net"] - initial["Base"][i]["net"], 50.0
            )
            self.assertAlmostEqual(
                revised["Base"][i]["net"] - changed_opening["Base"][i]["net"], year * 12 * 20.0
            )
        data = {year: revised["Base"][year * 12 - 1] for year in vault_ui.HORIZONS}
        table = vault_ui.horizon_table([("Projected wealth", "net")], data)
        self.assertEqual(list(table[0]), ["Component", "1 yr", "10 yr", "15 yr", "20 yr"])
        self.assertEqual(table[0]["20 yr"], round(revised["Base"][-1]["net"] / 1e5, 2))
