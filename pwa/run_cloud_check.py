"""Run a Vault notification check using short-lived GitHub OIDC identity."""

import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlencode

import requests

AUDIENCE = "mavi-vault-telegram-worker"
ROOT = Path(__file__).resolve().parents[1]


def main():
    relay = os.environ["MAVI_WORKER_RELAY"].rstrip("/")
    token_url = os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"]
    separator = "&" if "?" in token_url else "?"
    token = requests.get(
        token_url + separator + urlencode({"audience": AUDIENCE}),
        headers={
            "Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]
        },
        timeout=15,
    )
    token.raise_for_status()
    identity = token.json()["value"]
    # Mask before passing secrets to the child process. Never print bank data.
    print("::add-mask::" + identity, flush=True)
    response = requests.get(
        relay + "/derived-key",
        headers={"Authorization": "Bearer " + identity},
        timeout=15,
    )
    response.raise_for_status()
    key = response.json()["key"]
    print("::add-mask::" + key, flush=True)
    env = {
        **os.environ,
        "TURSO_DATABASE_URL": relay,
        "TURSO_AUTH_TOKEN": identity,
        "MAVI_VAULT_AGENT_DERIVED_KEY": key,
        "MAVI_VAULT_WORKER_MODE": "cloud",
    }
    result = subprocess.run(
        [sys.executable, "-B", str(ROOT / "vault_agent_worker.py")],
        env=env,
        cwd=ROOT,
        capture_output=True,
        timeout=90,
    )
    print(
        "Vault cloud notification check completed."
        if result.returncode == 0
        else "Vault cloud notification check failed."
    )
    return result.returncode


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        print(
            "Cloud notification check failed. Review the private connection.",
            file=sys.stderr,
        )
        sys.exit(1)
