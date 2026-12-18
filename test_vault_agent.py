"""Synthetic household checks for the shared adviser and private Telegram channel."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json

import db
import vault_agent as agent
import vault_engine as engine
import vault_records as records
import vault_telegram as telegram


class Intelligence(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for mock in (
            patch.multiple(
                db,
                DB_PATH=str(Path(temp.name) / "vault.db"),
                _BACKEND="sqlite",
                _TURSO_ERROR=None,
            ),
            patch.object(db, "_turso_creds", return_value=(None, None)),
            patch.object(agent, "today", return_value=date(2027, 1, 28)),
            patch.dict(
                "os.environ", {"MAVI_VAULT_AGENT_KEY": "synthetic-encryption-test"}
            ),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        db.init_db()
        plan = engine.defaults()
        plan.update(start="2027-01", salary_a=25000.0, salary_b=15000.0)
        records.save("scenario", "Household", {"plan": plan}, "tester")

    def test_confirmations_are_atomic_and_do_not_modify_plan(self):
        ctx = agent.load_context()
        self.assertIn("40,000", agent.answer(ctx, "monthly budget"))
        with self.assertRaises(ValueError):
            agent.confirm_checkins(
                ctx, "2027-01", {"salary-a": 20000, "salary-b": float("nan")}, "tester"
            )
        self.assertEqual(len(records.snapshot()[3]), 1)
        self.assertEqual(
            agent.confirm_checkins(
                ctx, "2027-01", {"salary-a": 20000, "salary-b": 15000}, "tester"
            ),
            2,
        )
        updated = agent.load_context()
        self.assertEqual(ctx["plan"], updated["plan"])
        self.assertEqual(ctx["rows"], updated["rows"])
        salaries = agent.checkins(updated, "2027-01")[:2]
        self.assertEqual(salaries[0]["difference"], -5000)
        self.assertEqual(salaries[1]["status"], "Confirmed")
        self.assertIn("actuals", [item["key"] for item in agent.insights(updated)])
        self.assertFalse(
            agent.confirm_checkin(updated, "2027-01", "salary-a", 20000, "tester")
        )
        with self.assertRaises(ValueError):
            agent.confirm_checkin(updated, "2027-02", "salary-a", 20000, "tester")

    def test_adviser_scenarios_use_saved_inputs(self):
        ctx = agent.load_context()
        self.assertIn("20 years", agent.answer(ctx, "20-year projection"))
        self.assertIn(
            "salary scenario", agent.answer(ctx, "What if salary drops by 10%?")
        )
        self.assertIn("Gross assets", agent.answer(ctx, "how much is my net worth?"))
        self.assertEqual(ctx["plan"], agent.load_context()["plan"])

    def test_cloud_relay_uses_same_encryption_key(self):
        import base64
        import hashlib
        import hmac

        payload = telegram.cipher().encrypt(b"synthetic private token")
        derived = base64.urlsafe_b64encode(
            hmac.new(
                b"synthetic-encryption-test",
                b"MAVI Vault telegram encryption v1",
                hashlib.sha256,
            ).digest()
        ).decode()
        with patch.dict("os.environ", {"MAVI_VAULT_AGENT_DERIVED_KEY": derived}):
            self.assertEqual(
                telegram.cipher().decrypt(payload), b"synthetic private token"
            )
        self.assertFalse(telegram.cloud_worker_status()["available"])
        db.set_app_state(
            telegram.CLOUD_STATE, {"last_run": telegram.utc_stamp(), "result": "idle"}
        )
        self.assertTrue(telegram.cloud_worker_status()["available"])
        db.set_app_state(
            telegram.CLOUD_STATE,
            {"last_run": "2020-01-01T00:00:00+00:00", "result": "idle"},
        )
        self.assertFalse(telegram.cloud_worker_status()["available"])

    def test_confirmation_diagnostic_before_household_plan_start(self):
        before = records.snapshot()[3]
        with patch.object(agent, "today", return_value=date(2026, 12, 18)):
            answer = telegram.reply({"today": date(2026, 12, 18)}, "/testconfirm", True)
            self.assertIn("Test confirmation accepted", answer)
            self.assertFalse(agent.confirm_checkins(
                agent.load_context(), "2026-12", {}, "tester", dry_run=True,
            ))
            with self.assertRaises(ValueError):
                agent.confirm_checkin(agent.load_context(), "2027-01", "salary-a", 90, "tester")
        self.assertEqual(before, records.snapshot()[3])

    def test_pairing_and_private_worker(self):
        token = "123456:" + "x" * 35
        with patch.object(
            telegram.Bot,
            "call",
            return_value={"is_bot": True, "username": "synthetic_bot"},
        ):
            pending = telegram.begin_pair(token)

        def update(uid, chat, text, kind="private"):
            return {
                "update_id": uid,
                "message": {
                    "date": pending["started"],
                    "chat": {"id": chat, "type": kind},
                    "from": {"id": chat},
                    "text": text,
                },
            }

        code = "/start " + pending["nonce"]
        with (
            patch.object(
                telegram.Bot,
                "updates",
                return_value=[
                    update(1, 12, code, "group"),
                    update(2, 12, "/start invalid"),
                ],
            ),
            patch.object(telegram.Bot, "send") as send,
        ):
            self.assertFalse(telegram.complete_pair(pending, 28, True))
            send.assert_not_called()
        with (
            patch.object(telegram.Bot, "updates", return_value=[update(3, 42, code)]),
            patch.object(telegram.Bot, "send") as send,
        ):
            self.assertTrue(telegram.complete_pair(pending, 28, True))
            self.assertEqual(send.call_args.args[0], 42)
        self.assertNotIn(token, json.dumps(db.get_app_state(telegram.CONFIG)))
        self.assertTrue(telegram.status()["paired"])
        messages = [
            update(4, 12, "/confirm 2027-01 salary-a 1"),
            update(5, 42, "Salary of INR 25000 credited"),
            update(6, 42, "/confirm 2027-01 salary-a 20000"),
        ]
        with (
            patch.object(telegram.Bot, "updates", return_value=messages),
            patch.object(telegram.Bot, "send") as send,
        ):
            self.assertEqual(telegram.cycle(), "checked")
            self.assertTrue(all(call.args[0] == 42 for call in send.call_args_list))
            self.assertTrue(
                any("monthly check-in" in call.args[1] for call in send.call_args_list)
            )
        ctx = agent.load_context()
        self.assertEqual(agent.checkins(ctx, "2027-01")[0]["actual"], 20000)
        self.assertEqual(len(records.snapshot()[3]), 2)
        with (
            patch.object(telegram.Bot, "updates", return_value=[]),
            patch.object(telegram.Bot, "send") as send,
        ):
            self.assertEqual(telegram.cycle(), "checked")
            send.assert_not_called()
        before = records.snapshot()[3]
        diagnostic_messages = [
            update(7, 42, "/testalert"),
            update(8, 42, "/testconfirm"),
            update(9, 42, "/ask monthly budget"),
        ]
        with (
            patch.object(telegram.Bot, "updates", return_value=diagnostic_messages),
            patch.object(telegram.Bot, "send") as sent,
        ):
            self.assertEqual(telegram.cycle(), "checked")
            self.assertTrue(any("Test confirmation accepted" in call.args[1] for call in sent.call_args_list))
            self.assertTrue(any("cloud alert test" in call.args[1] for call in sent.call_args_list))
            self.assertTrue(telegram.status()["last_adviser_reply"])
            self.assertTrue(telegram.status()["last_confirmation_test"])
            self.assertTrue(telegram.status()["last_alert_test"])
        self.assertEqual(before, records.snapshot()[3])
        telegram.disconnect()
        self.assertFalse(telegram.status()["paired"])
        self.assertEqual(telegram.cycle(), "idle")
