"""Offline checks with synthetic prices and balances."""

from copy import deepcopy
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import prices
import vault_market as m


def asset(category="mutual_fund", ticker=None, quantity=1):
    return dict(
        id=1,
        kind="holding",
        name="Sample",
        life="Active",
        role="Other",
        value=120,
        category=category,
        meta={},
        row=dict(
            asset_name="Sample",
            asset_type=category,
            ticker=ticker,
            quantity=quantity,
            manual_price=120 / quantity,
        ),
    )


class Market(TestCase):
    def setUp(self):
        day = patch.object(m, "today", return_value=date(2024, 2, 3))
        day.start()
        self.addCleanup(day.stop)
        self.addCleanup(m.clear_quotes)
        self.fund = asset()
        self.fund["meta"] = dict(
            positions=[
                dict(code="101", units=1.25, label="Direct Growth"),
                dict(code="102", units=2.5, label="Regular Growth"),
            ],
            units_asof="2024-01-31",
            sip_code="101",
            current_sip=300.0,
        )
        self.data = {"101": {"2024-02-01": 10.5, "2024-02-02": 12}, "102": {"2024-02-01": 20}}
        self.src = {"101": "AMFI", "102": "AMFI"}

    def test_old_and_split_amfi_layout(self):
        data = prices.parse_amfi("""Scheme Code;ISIN;ISIN;name;price;date
101;A;B;Sample Direct Growth;17.1234;01-Feb-2024
102;X;Y;Sample;Regular;Growth;9.6;02-Feb-2024
103;X;Y;Example;-1;02-Feb-2024
104;X;Y;Example;NaN;02-Feb-2024
105;A;B;Example;3;bad""")
        self.assertEqual(set(data), {"101", "102"})
        self.assertEqual(data["101"][:2], ("2024-02-01", 17.1234))
        self.assertEqual(data["102"][:2], ("2024-02-02", 9.6))

    def test_aggregate_uses_latest_common_day_once_without_sip(self):
        old = deepcopy(self.fund)
        marks, legs = m.valuation([self.fund], self.data, self.src)
        self.assertEqual(self.fund, old)
        self.assertEqual(len(marks), 1)
        self.assertEqual(marks[0]["Used (₹)"], 63.13)
        self.assertEqual(marks[0]["Price date"], "2024-02-01")
        self.assertEqual([leg["Monthly SIP (₹)"] for leg in legs], [300.0, 0])
        self.assertEqual(m.symbols([self.fund]), ("101", "102"))

    def test_dated_nsc_uses_accrual_without_public_quote(self):
        import vault_records as rec

        fund = asset("post_office")
        fund.update(role="Fixed", status="Estimated", asof="2024-01-01", review="")
        fund["row"].update(buy_date="2023-01-01", maturity_date="2028-01-01", buy_price=100.0)
        fund["meta"].update(product="NSC", accrual_rate_pct=7.7, maturity_amount=144.9)
        quote = rec.nsc_mark(fund, date(2024, 2, 3))
        marks, _ = m.valuation([fund], {}, {})
        self.assertEqual(marks[0]["Used (₹)"], quote["value"])
        self.assertEqual(marks[0]["Price date"], "2024-02-03")
        self.assertEqual(marks[0]["Source"], "NSC estimated accrual")
        self.assertEqual(m.symbols([fund]), ())
        self.assertEqual(fund["value"], 120)
        fund["review"] = "Source changed"
        self.assertEqual(m.valuation([fund], {}, {})[0][0]["Used (₹)"], 120)

    def test_linked_nav_projection_uses_complete_current_mark_and_safe_fallback(self):
        import vault_records as rec
        import vault_engine as e

        fund = dict(self.fund, role="Mid-Cap", asof="2024-01-31", status="Estimated", review="")
        opening = rec.projection_inputs([fund])
        base = deepcopy(opening["mid_nav_sources"])
        plan = dict(e.defaults(), years=1, mid=100.0, mid_nav_ids=[1])
        self.assertEqual(e.project(plan, opening)[0]["mid"], 120.0)
        with patch.object(m, "load_quotes", return_value=(self.data, self.src, "now")) as fetch:
            result = m.projection_nav_sources([fund], base, [1])
            fetch.assert_called_once_with(("101", "102"), m.today())
        self.assertEqual(result[1]["value"], 63.13)
        self.assertEqual(result[1]["asof"], "2024-02-01")
        ready = {**opening, "mid_nav_sources": result}
        self.assertEqual(e.project(plan, ready)[0]["mid"], 63.13)
        self.assertEqual(e.project(plan, ready)[0]["opening"], 63.13)
        self.assertEqual(e.project(dict(plan, reported=False), ready)[0]["mid"], 0.0)
        self.assertEqual(opening["mid_nav_sources"], base)
        with patch.object(m, "load_quotes", return_value=({}, {}, "now")):
            fallback = m.projection_nav_sources([fund], base, [1])
        self.assertEqual(fallback[1]["value"], 120.0)
        self.assertEqual(fallback[1]["status"], "Feed unavailable · stored valuation")
        base[1]["changed"] = True
        with self.assertRaises(ValueError):
            e.project(plan, {**opening, "mid_nav_sources": base})
        with self.assertRaises(ValueError):
            e.project(dict(plan, mid_nav_ids=[1, 1]), ready)

    def test_missing_plan_and_offline(self):
        self.data["102"] = {}
        rows, legs = m.valuation([self.fund], self.data, self.src)
        self.assertFalse(legs)
        self.assertEqual(rows[0]["Used (₹)"], 120)
        self.fund["meta"].update(nav_date="2024-02-01", saved_navs={"101": 16, "102": 40})
        rows, legs = m.valuation([self.fund], {}, {})
        self.assertEqual(rows[0]["Source"], "Saved NAVs")
        self.assertEqual(rows[0]["Used (₹)"], 120)
        self.assertEqual(len(legs), 2)
        self.fund["review"] = "Source changed"
        self.assertFalse(m.valuation([self.fund], self.data, self.src)[1])

    def test_dates_units_and_duplicates(self):
        pos = self.fund["meta"]["positions"]
        self.assertIsNone(m.total_at(pos, self.data, "2024-02-02"))
        self.assertIsNone(m.total_at(pos + pos, self.data))
        pos[0]["units"] = float("nan")
        self.assertIsNone(m.total_at(pos, self.data))
        self.assertFalse(m.usable("2024-02-04", 1))
        self.assertFalse(m.usable("2024-02-01", float("inf")))

    def test_monthly_history(self):
        self.assertEqual(
            m.closing_prices(
                {
                    "2024-02-01": 5,
                    "2024-01-31": 4,
                    "2024-01-30": 3,
                    "2024-02-02": -1,
                    "2024-02-15": 20,
                }
            ),
            [("2024-01-31", 4), ("2024-02-01", 5)],
        )

    def test_unconfirmed_aggregate_gets_nav_only(self):
        fund = asset()
        fund["row"]["asset_name"] = "Owner - Fictional Fund (Direct G)"
        with patch.object(
            m.prices,
            "amfi_quotes",
            return_value={"101": ("2024-02-02", 12, "Fictional Fund · Direct Plan · Growth")},
        ):
            marks, _ = m.valuation([fund], self.data, self.src)
            self.assertEqual(marks[0]["Price / NAV (₹)"], 12)
            self.assertEqual(marks[0]["Used (₹)"], 120)
            fund["row"]["asset_name"] = "Fictional Fund (Direct IDCW)"
            self.assertFalse(m.symbol_for(fund["row"]))

    def test_fx_uses_same_date_or_retains_stored_value(self):
        stock = asset("us_stock", "ABC", 3)
        data = {"ABC": {"2024-02-02": 6, "2024-02-01": 5}, m.FX: {"2024-02-01": 80}}
        self.assertEqual(m.symbols([stock]), ("ABC", m.FX))
        for expected in (1200, 120):
            rows, _ = m.valuation([stock], data, {"ABC": "Test"})
            self.assertEqual(rows[0]["Used (₹)"], expected)
            data[m.FX] = {}

    def test_ledger_boundaries_and_stale_price(self):
        rows, _ = m.valuation(
            [
                dict(self.fund, life="Closed"),
                dict(self.fund, role="Separate trading"),
                dict(self.fund, kind="liability"),
                asset("post_office"),
                asset("etf", "EX", 4),
            ],
            {"EX.NS": {"2024-01-01": 7}},
            {"EX.NS": "Test"},
        )
        self.assertEqual([row["Used (₹)"] for row in rows], [120, 28])
        self.assertIn("Stale", rows[1]["Status"])

    def test_history_preserves_only_valid_scheme_rows(self):
        data = dict(
            meta={"scheme_code": 101},
            data=[dict(date="01-02-2024", nav="12"), dict(date="02-02-2024", nav="-1"), {}],
        )
        self.assertEqual(m.parse_nav_history(data, "101"), {"2024-02-01": 12})
        self.assertEqual(m.parse_nav_history(data, "102"), {})

    def test_official_price_precedence(self):
        with (
            patch.object(m, "public_history", return_value={"2024-02-01": 40}),
            patch.object(prices, "amfi_quotes", return_value={"101": ("2024-02-01", 41, "Test")}),
        ):
            data, sources, _ = m.load_quotes(("101",), m.today())
            self.assertEqual(data["101"]["2024-02-01"], 41)
            self.assertEqual(sources["101"], "AMFI")
