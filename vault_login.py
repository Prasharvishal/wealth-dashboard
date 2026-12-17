"""Password verification for the private household gate. No financial table reads."""

from collections import deque
import hashlib
import hmac
import secrets
import threading
import time

import db

DDL = """CREATE TABLE IF NOT EXISTS vault_access (
    id INTEGER PRIMARY KEY CHECK (id=1),
    salt TEXT NOT NULL, verifier TEXT NOT NULL
)"""
_attempts = deque()
_guard = threading.Lock()


def derive(password, salt):
    return hashlib.scrypt(
        password.encode(),
        salt=bytes.fromhex(salt),
        n=32768,
        r=8,
        p=3,
        dklen=32,
        maxmem=64 * 1024**2,
    ).hex()


def provision(password):
    """For a trusted database administrator only. Never called from the web UI."""
    if not password.strip():
        raise ValueError("A passcode is required.")
    salt = secrets.token_hex(16)
    return [
        (DDL, ()),
        (
            """INSERT INTO vault_access(id,salt,verifier) VALUES(1,?,?)
        ON CONFLICT(id) DO UPDATE SET salt=excluded.salt,verifier=excluded.verifier""",
            (salt, derive(password, salt)),
        ),
    ]


def check(password, local_password, shared):
    # Bound retries across Streamlit sessions in this worker, including new tabs.
    with _guard:
        now = time.monotonic()
        while _attempts and now - _attempts[0] >= 60:
            _attempts.popleft()
        if len(_attempts) >= 8:
            return "wait"
        _attempts.append(now)
    if shared:
        try:
            if db.backend_name() != "turso" or db.turso_error():
                return "offline"
            row = db.query_one("SELECT salt,verifier FROM vault_access WHERE id=1")
            if not row or not row["salt"] or not row["verifier"]:
                return "offline"
            valid = hmac.compare_digest(derive(password, row["salt"]), row["verifier"])
        except Exception:
            return "offline"
    else:
        valid = bool(local_password) and hmac.compare_digest(
            password.encode(), local_password.encode()
        )
    if valid:
        with _guard:
            _attempts.clear()
        return "ok"
    return "invalid"
