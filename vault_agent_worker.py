"""Run one Vault reminder check from a scheduler independent of Streamlit."""

from pathlib import Path
import os
import sys
import tomllib

import db
import vault_telegram


def main():
    # The scheduler reads the existing, private local configuration without echoing it.
    config = Path(__file__).parent / ".streamlit" / "secrets.toml"
    if config.is_file():
        data = tomllib.loads(config.read_text())
        for name in ("TURSO_DATABASE_URL", "TURSO_AUTH_TOKEN", "MAVI_VAULT_AGENT_KEY"):
            if data.get(name):
                os.environ.setdefault(name, str(data[name]))
    if db.backend_name() != "turso" or db.turso_error():
        print("Vault reminder worker: shared storage unavailable.")
        return 1
    try:
        result = vault_telegram.cycle()
        if os.environ.get("MAVI_VAULT_WORKER_MODE") == "cloud":
            db.set_app_state(vault_telegram.CLOUD_STATE, {"last_run": vault_telegram.utc_stamp(), "result": result})
    finally:
        if db._TURSO_CLIENT is not None:
            db._TURSO_CLIENT.close()
    if result == "error":
        print("Vault reminder worker: check failed. Review the private app.")
        return 1
    # Idle, busy and successful checks do not need a recurring log message.
    return 0


if __name__ == "__main__":
    sys.exit(main())
