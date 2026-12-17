"""Offline regression coverage for linked equity valuations and compounding."""

from copy import deepcopy
from io import BytesIO
from zipfile import ZipFile
from datetime import date
from unittest import TestCase
from unittest.mock import patch

import vault_engine as engine
import vault_market as market
import vault_records as records


def holding(ref, category, ticker, units, value):
    return dict(
        id=ref,
        kind="holding",
        name=f"Sample {ref}",
        life="Active",
        role="Other",
        status="Verified",
        review="",
        asof="2024-02-01",
        value=value,
        category=category,
        meta={},
        row=dict(
            asset_name=f"Sample {ref}",
            asset_type=category,
            ticker=ticker,
            quantity=units,
            manual_price=value / units,
        ),
    )


class EquityProjection(TestCase):
    def setUp(self):
        self.records = [
            holding(1, "stock", "SAMPLE", 4.0, 120.0),
            holding(2, "us_stock", "EXAMPLE", 2.0, 200.0),
            holding(3, "manual", "", 1.0, 20.0),
        ]
        self.opening = records.projection_inputs(self.records)
        self.plan = dict(engine.defaults(), equity_ids=[1, 2], years=1)
        self.plan["mix"]["Direct equity"]["rate"] = 12.0

    def market_opening(self):
        quotes = {
            "SAMPLE.NS": {"2024-02-02": 35.0},
            "EXAMPLE": {"2024-02-02": 11.0, "2024-02-03": 50.0},
            market.FX: {"2024-02-02": 10.0},
        }
        sources = {code: "Sample public price" for code in quotes}
        with (
            patch.object(market, "today", return_value=date(2024, 2, 3)),
            patch.object(market, "load_quotes", return_value=(quotes, sources, "now")),
        ):
            marks = market.projection_market_sources(
                self.records, self.opening["equity_sources"], [1, 2]
            )
        return {**self.opening, "equity_sources": marks}

    def test_latest_marks_replace_saved_assets_and_compound_once(self):
        opening = self.market_opening()
        rows = engine.project(self.plan, opening)
        self.assertEqual(opening["equity_sources"][2]["asof"], "2024-02-02")
        self.assertAlmostEqual(rows[0]["opening"], 380.0)
        self.assertAlmostEqual(rows[-1]["existing_equity"], 403.2)
        self.assertAlmostEqual(rows[-1]["other"], 20.0)
        self.assertAlmostEqual(rows[-1]["net"], 423.2)
        self.assertAlmostEqual(rows[-1]["net"] - rows[0]["opening"], sum(r["gains"] for r in rows))
        self.assertEqual(self.opening["equity_sources"][2]["value"], 200.0)
        old_plan = {**self.plan, "equity_ids": []}
        self.assertAlmostEqual(engine.project(old_plan, opening)[-1]["net"], 340.0)

    def test_fallback_closed_record_and_stress(self):
        with patch.object(market, "load_quotes", return_value=({}, {}, "now")):
            marks = market.projection_market_sources(
                self.records, self.opening["equity_sources"], [1, 2]
            )
        self.assertEqual(marks[2]["value"], 200.0)
        self.assertIn("stored valuation", marks[2]["status"])
        opening = self.market_opening()
        conservative = engine.scenarios(self.plan)["Conservative"]
        self.assertAlmostEqual(engine.project(conservative, opening)[-1]["existing_equity"], 392.4)
        crash = {**self.plan, "shock": 35.0, "shock_date": self.plan["start"]}
        self.assertAlmostEqual(engine.project(crash, opening)[-1]["existing_equity"], 262.08)
        changed_records = deepcopy(self.records)
        changed_records[0]["life"] = "Closed"
        closed_opening = records.projection_inputs(changed_records)
        self.assertAlmostEqual(engine.project(self.plan, closed_opening)[-1]["net"], 244.0)

    def test_nse_daily_close_fallback(self):
        day = date(2024, 2, 2)
        data = (
            "TradDt,TckrSymb,SctySrs,ClsPric\n"
            "2024-02-02,SAMPLE,EQ,35.0\n"
            "2024-02-02,SAMPLE,BE,99.0\n"
            "2024-02-01,OLDER,EQ,10.0\n"
        )
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("BhavCopy_NSE_CM_0_0_0_20240202_F_0000.csv", data)
        market.load_quotes.clear()
        self.addCleanup(market.load_quotes.clear)
        with (
            patch.object(market, "today", return_value=day),
            patch.object(market, "expected_nse_day", return_value=day),
            patch.object(market, "public_history", return_value={}),
        ):
            parsed = market.parse_nse_close(buffer.getvalue(), day)
            self.assertEqual(parsed, {"SAMPLE": 35.0})
            with patch.object(market, "nse_daily_close", return_value=(day.isoformat(), parsed)):
                quotes, sources, _ = market.load_quotes(("SAMPLE.NS",), day)
            self.assertEqual(quotes["SAMPLE.NS"], {day.isoformat(): 35.0})
            self.assertEqual(sources["SAMPLE.NS"], "NSE published close")
