"""Telegram pairing and an opt-in reminder worker for MAVI Vault.

A dedicated bot is paired with a one-time code in a private chat. Its token
is encrypted in private storage. Plain Telegram messages never modify the holdings
or the saved plan; an explicit /confirm records only a check-in observation.
"""

from base64 import urlsafe_b64encode
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import os
import re
import secrets
import time

import requests

import db
import vault_agent as agent

CONFIG = "vault_agent_telegram"
STATE = "vault_agent_worker"
CLOUD_STATE = "vault_agent_cloud_worker"
LEASE = "vault_agent_worker_lease"
APP_URL = (os.environ.get("MAVI_VAULT_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "https://wealth-dashboard-vaygxsykpvsiub33tnsysq.streamlit.app/").rstrip("/") + "/"
TOKEN_PATTERN = re.compile(r"[0-9]{5,20}:[A-Za-z0-9_-]{20,100}\Z")


def utc_stamp():
    return datetime.now(timezone.utc).isoformat()


def cipher():
    from cryptography.fernet import Fernet

    derived = os.environ.get("MAVI_VAULT_AGENT_DERIVED_KEY")
    if derived:
        return Fernet(derived.encode())
    material = os.environ.get("MAVI_VAULT_AGENT_KEY") or db._turso_creds()[1]
    if not material:
        raise ValueError(
            "A private encryption secret is required for Telegram pairing."
        )
    key = hmac.new(
        material.encode(), b"MAVI Vault telegram encryption v1", hashlib.sha256
    ).digest()
    return Fernet(urlsafe_b64encode(key))


class Bot:
    def __init__(self, token):
        if not TOKEN_PATTERN.fullmatch(token):
            raise ValueError(
                "Enter the dedicated BotFather token in the private pairing form."
            )
        self._token = token

    def call(self, method, payload=None, timeout=15):
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{self._token}/{method}",
                json=payload or {},
                timeout=(5, timeout),
            )
            body = response.json()
            if (
                response.status_code != 200
                or not isinstance(body, dict)
                or not body.get("ok")
            ):
                raise ValueError(
                    "Telegram rejected the request. Review the bot configuration."
                )
            return body["result"]
        except (requests.RequestException, KeyError, TypeError, ValueError):
            # Provider failures can contain URLs with secret tokens. Return only safe errors.
            raise ValueError("Telegram could not complete the request.") from None

    def send(self, chat_id, text):
        return self.call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": text[:3900],
                "protect_content": True,
                "link_preview_options": {"is_disabled": True},
            },
        )

    def updates(self, offset=None):
        payload = {"timeout": 0, "allowed_updates": ["message"], "limit": 100}
        if offset is not None:
            payload["offset"] = offset
        return self.call("getUpdates", payload)


def status():
    cfg = db.get_app_state(CONFIG)
    state = db.get_app_state(STATE)
    if not isinstance(cfg, dict) or not isinstance(state, dict):
        return dict(paired=False)
    return dict(
        paired=bool(cfg.get("sealed_token") and cfg.get("chat_id")),
        username=cfg.get("username"),
        paired_at=cfg.get("paired_at"),
        review_day=cfg.get("review_day", 28),
        share_details=cfg.get("share_details", False),
        last_run=state.get("last_run"),
        last_reminder=state.get("last_reminder"),
        last_error=state.get("last_error"),
        last_alert_test=state.get("last_alert_test"),
        last_confirmation_test=state.get("last_confirmation_test"),
        last_adviser_reply=state.get("last_adviser_reply"),
    )


def cloud_worker_status():
    state = db.get_app_state(CLOUD_STATE)
    if not state.get("last_run"):
        return {"available": False, "last_run": None}
    try:
        age = datetime.now(timezone.utc) - datetime.fromisoformat(state["last_run"])
        available = timedelta(0) <= age < timedelta(minutes=20) and state.get("result") in ("idle", "busy", "checked")
    except (TypeError, ValueError):
        available = False
    return {"available": available, "last_run": state["last_run"]}


def begin_pair(token):
    token = token.strip()
    info = Bot(token).call("getMe")
    username = info.get("username", "")
    if not info.get("is_bot") or not re.fullmatch(r"[A-Za-z0-9_]{5,64}", username):
        raise ValueError("Telegram did not return a valid bot profile.")
    return dict(
        token=token,
        username=username,
        nonce=secrets.token_urlsafe(12),
        started=int(time.time()),
        expires=int(time.time()) + 600,
    )


def _private_message(update, chat_id=None):
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    if (
        chat.get("type") != "private"
        or sender.get("is_bot")
        or sender.get("id") != chat.get("id")
    ):
        return None
    if chat_id is not None and chat.get("id") != chat_id:
        return None
    if not isinstance(message.get("text"), str):
        return None
    return message


def complete_pair(pending, review_day, share_details):
    if time.time() > pending["expires"]:
        raise ValueError("Pairing expired. Start a new pairing code.")
    if not 1 <= int(review_day) <= 28:
        raise ValueError("Choose a monthly review day from 1 to 28.")
    bot = Bot(pending["token"])
    match = None
    for update in bot.updates():
        message = _private_message(update)
        if (
            message
            and message.get("text") == "/start " + pending["nonce"]
            and message.get("date", 0) >= pending["started"]
        ):
            match = update, message
            break
    if not match:
        return False
    update, message = match
    config = dict(
        sealed_token=cipher().encrypt(pending["token"].encode()).decode(),
        chat_id=message["chat"]["id"],
        username=pending["username"],
        review_day=int(review_day),
        share_details=bool(share_details),
        paired_at=utc_stamp(),
    )
    worker = dict(offset=int(update["update_id"]) + 1, last_reminder="", last_run="")
    db._ensure_app_state_table()
    stamp = utc_stamp()
    db._atomic_batch(
        [
            (
                "INSERT INTO app_state(key,value,updated) VALUES(?,?,?)",
                (CONFIG, json.dumps(config), stamp),
            ),
            (
                "INSERT INTO app_state(key,value,updated) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated",
                (STATE, json.dumps(worker), stamp),
            ),
        ]
    )
    try:
        bot.send(
            config["chat_id"],
            "MAVI Vault is connected. Send /help for commands. Check-in evidence is recorded only with your explicit confirmation.",
        )
    except ValueError:
        pass  # Pairing was committed; the test notification can be retried in Vault.
    return True


def disconnect():
    db._atomic_batch(
        [
            ("DELETE FROM app_state WHERE key=?", (CONFIG,)),
            ("DELETE FROM app_state WHERE key=?", (STATE,)),
        ]
    )


def _configured():
    cfg = db.get_app_state(CONFIG, strict=True)
    if not cfg:
        return None, None
    try:
        token = cipher().decrypt(cfg["sealed_token"].encode()).decode()
        return cfg, Bot(token)
    except Exception:
        raise ValueError(
            "The stored Telegram connection is unavailable. Pair the dedicated bot again."
        ) from None


def send_test():
    cfg, bot = _configured()
    if not cfg:
        raise ValueError("Pair a dedicated Telegram bot first.")
    bot.send(
        cfg["chat_id"], "MAVI Vault test: the private notification channel is working."
    )


def _lease():
    db._ensure_app_state_table()
    nonce = json.dumps({"nonce": secrets.token_hex(12)})
    now = utc_stamp()
    expires = (datetime.now(timezone.utc) + timedelta(minutes=3)).isoformat()
    db.execute(
        """INSERT INTO app_state(key,value,updated) VALUES(?,?,?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value,updated=excluded.updated
        WHERE app_state.updated < ?""",
        (LEASE, nonce, expires, now),
    )
    row = db.query_one("SELECT value FROM app_state WHERE key=?", (LEASE,))
    return nonce if row and row["value"] == nonce else None


def _release(nonce):
    db.execute("DELETE FROM app_state WHERE key=? AND value=?", (LEASE, nonce))


def _pending_text(ctx, month, share):
    pending = [x for x in agent.checkins(ctx, month) if not x["evidence"]]
    if not pending:
        return f"All planned check-ins for {month} are confirmed."
    lines = [
        f"MAVI Vault monthly check-in · {month}",
        "Please confirm actual received or paid amounts:",
    ]
    for item in pending:
        amount = f" · {agent.money(item['expected'])}" if share else ""
        lines.append(f"• {item['label']}{amount} [{item['key']}]")
    lines += [f"Reply /confirm {month} item-key actual-amount, or open Vault:", APP_URL]
    return "\n".join(lines)


def _bank_alert_suggestion(ctx, text, share):
    """Recognize only explicit amounts adjacent to banking credit/debit language."""
    match = re.search(
        r"(?:credited|debited)\s*(?:by|with|for|:)?\s*(?:INR|Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)"
        r"|(?:INR|Rs\.?|₹)\s*([\d,]+(?:\.\d+)?)\s*(?:was\s+|has been\s+)?(?:credited|debited)",
        text,
        flags=re.I,
    )
    if not match:
        return None
    amount = float((match.group(1) or match.group(2)).replace(",", ""))
    if not 0 <= amount <= 1e12:
        return None
    month = ctx["today"].strftime("%Y-%m")
    items = agent.checkins(ctx, month)
    q = text.lower()
    if "salary" in q:
        candidates = [x for x in items if x["key"].startswith("salary-")]
    elif "sip" in q or "mutual fund" in q:
        candidates = [
            x for x in items if "sip" in x["key"] or x["key"].startswith("fund-")
        ]
    elif "emi" in q or "loan" in q:
        candidates = [x for x in items if x["key"] in ("bank-emi", "personal-loan")]
    else:
        candidates = []
    matched = [x for x in candidates if abs(x["expected"] - amount) < 0.01]
    if len(matched) == 1 and share:
        candidate = matched[0]
        return (
            f"Possible {candidate['label']} of {agent.money(amount)} detected in your forwarded message. "
            f"Please verify it and reply /confirm {month} {candidate['key']} {amount:g}."
        )
    return "I detected an explicit bank credit or debit amount. Review /checkins and confirm the correct item. The forwarded text was not stored."


def reply(ctx, text, share, update_id=None):
    # Telegram mentions and HTML are treated as plain untrusted text.
    text = text.strip()
    month = ctx["today"].strftime("%Y-%m")
    if text == "/testalert":
        return "MAVI Vault cloud alert test received. The notification worker is responding."
    if text == "/testconfirm":
        # Exercise the same validation and revision preparation using a synthetic
        # plan with the engine’s actual start date. The dry run never writes actual household evidence.
        plan = agent.engine.defaults()
        plan.update(salary_a=100.0, salary_b=0.0)
        sample = agent.make_context(plan, [], {}, {}, asof=ctx["today"])
        accepted = agent.confirm_checkins(
            sample, plan["start"], {"salary-a": 90.0}, "Synthetic test",
            "Telegram test", dry_run=True,
        )
        if accepted == 1:
            return "Test confirmation accepted: sample salary ₹90 against ₹100 planned. No household records were updated."
        return "Test confirmation failed. Review the connection."
    if text.startswith("/confirm"):
        match = re.fullmatch(
            r"/confirm(?:@\w+)?\s+(20\d{2}-(?:0[1-9]|1[0-2]))\s+([a-z0-9-]{1,64})\s+([\d,]+(?:\.\d+)?)",
            text,
        )
        if not match:
            return "Use /confirm YYYY-MM item-key actual-amount. Send /checkins for the item keys."
        try:
            actual = float(match.group(3).replace(",", ""))
            saved = agent.confirm_checkin(
                ctx,
                match.group(1),
                match.group(2),
                actual,
                "Household (Telegram)",
                "Telegram",
                str(update_id) if update_id is not None else None,
            )
            return (
                "Confirmed check-in saved. Open Vault for any discrepancy."
                if saved
                else "That amount has already been confirmed."
            )
        except (ValueError, KeyError):
            return "The check-in could not be confirmed. Check the calendar month, item key and amount in Vault."
    if text.startswith("/checkins"):
        return _pending_text(ctx, month, share)
    if text.startswith(("/help", "/start")):
        return (
            "MAVI Vault: /checkins lists planned amounts; /confirm YYYY-MM item-key amount records your confirmation; "
            "/ask your question uses the household adviser; /status shows current review items. /testalert and /testconfirm validate your connection. "
            "Forward a bank credit/debit alert to request verification. " + APP_URL
        )
    if text.startswith("/status"):
        return (
            agent.answer(ctx, "review discrepancies").replace("**", "")
            if share
            else f"{len(agent.insights(ctx))} material review items in Vault. Open {APP_URL}"
        )
    suggestion = _bank_alert_suggestion(ctx, text, share)
    if suggestion:
        return suggestion
    if text.startswith("/ask"):
        text = text[4:].strip()
    if not share:
        return f"Open {APP_URL} to ask private financial questions, or enable financial amounts in your paired Telegram settings."
    return agent.answer(ctx, text).replace("**", "")


def cycle():
    """One idempotent scheduled check. No access to bank feeds and no ledger mutations."""
    if not status()["paired"]:
        return "idle"
    nonce = _lease()
    if nonce is None:
        return "busy"
    state = {}
    try:
        cfg, bot = _configured()
        if not cfg:
            return "idle"
        state = db.get_app_state(STATE, strict=True) or {}
        ctx = agent.load_context()
        for update in bot.updates(state.get("offset")):
            update_id = int(update["update_id"])
            message = _private_message(update, cfg["chat_id"])
            if message:
                try:
                    answer = reply(
                        ctx, message["text"], cfg["share_details"], update_id
                    )
                    bot.send(cfg["chat_id"], answer)
                    command = message["text"].strip()
                    if command == "/testalert":
                        state["last_alert_test"] = utc_stamp()
                    if command == "/testconfirm" and answer.startswith("Test confirmation accepted"):
                        state["last_confirmation_test"] = utc_stamp()
                    if command.startswith("/ask ") and cfg["share_details"]:
                        state["last_adviser_reply"] = utc_stamp()
                    if message["text"].startswith("/confirm"):
                        ctx = agent.load_context()
                except Exception:
                    bot.send(
                        cfg["chat_id"],
                        "Vault could not finish the request. Open the app to check your records.",
                    )
            state["offset"] = update_id + 1
            db.set_app_state(STATE, {k: v for k, v in state.items() if k != "_updated"})
        day = agent.today()
        month = day.strftime("%Y-%m")
        if (
            month >= ctx["plan"]["start"]
            and day.day >= int(cfg["review_day"])
            and state.get("last_reminder") != month
        ):
            pending = [x for x in agent.checkins(ctx, month) if not x["evidence"]]
            if pending:
                bot.send(
                    cfg["chat_id"], _pending_text(ctx, month, cfg["share_details"])
                )
            state["last_reminder"] = month
        priority = [x for x in agent.insights(ctx) if x["key"] == "actuals"]
        signature = records_fingerprint(priority)
        if priority and signature != state.get("last_discrepancy"):
            bot.send(
                cfg["chat_id"],
                (
                    priority[0]["detail"] + "\nReview in " + APP_URL
                    if cfg["share_details"]
                    else "A reported amount differs from your financial plan. Review in "
                    + APP_URL
                ),
            )
        state["last_discrepancy"] = signature
        state.update(last_run=utc_stamp(), last_error="")
        db.set_app_state(STATE, {k: v for k, v in state.items() if k != "_updated"})
        return "checked"
    except Exception:
        state.update(
            last_run=utc_stamp(),
            last_error="Notification check failed. Review the connection.",
        )
        db.set_app_state(STATE, {k: v for k, v in state.items() if k != "_updated"})
        return "error"
    finally:
        _release(nonce)


def records_fingerprint(items):
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()
