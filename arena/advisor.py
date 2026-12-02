"""Lees actueel wedstrijdmateriaal en publiceer een onafhankelijk Codex-besluit."""

import base64
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import ledger
from .round import observation

REPO = "thinkrconsulting-marc/open-trading-arena"


def github(*args, payload=None):
    return subprocess.run(["gh", *args], input=payload, text=True, encoding="utf-8",
                          capture_output=True, check=True).stdout


def context():
    encoded = github("api", "repos/" + REPO + "/contents/status.json?ref=ledger", "--jq", ".content")
    status = json.loads(base64.b64decode(encoded))
    market, news, errors = observation()
    tape = {}
    for symbol, entry in market.items():
        tape[symbol] = {"quote": entry["quote"], "closed_hourly_bars": entry["candles"][-74:]}
    return {"base_head": status["latest_hash"], "cash_cents": status["cash_cents"],
            "positions": status["positions"], "quotes_and_candles": tape, "errors": errors,
            "articles": news["articles"], "sources": news["sources"], "as_of": ledger.now()}


def submit(order):
    if "decided_at" not in order:
        order["decided_at"] = ledger.now()
    payload = json.dumps({"ref": "main", "inputs": {"decision": json.dumps(order, ensure_ascii=False)}})
    return github("api", "--method", "POST", "repos/" + REPO + "/actions/workflows/arena.yml/dispatches",
                  "--input", "-", payload=payload)


def main():
    # Gebruik op Windows de meegeleverde publieke CA-bundel indien beschikbaar.
    bundle = Path(r"C:\Program Files\Git\mingw64\etc\ssl\certs\ca-bundle.crt")
    if os.name == "nt" and bundle.exists():
        os.environ.setdefault("SSL_CERT_FILE", str(bundle))
    if not shutil.which("gh"):
        raise SystemExit("GitHub CLI is vereist voor de geauthenticeerde inzending.")
    if sys.argv[1:] == ["context"]:
        print(json.dumps(context(), ensure_ascii=True))
    elif sys.argv[1:] == ["submit"]:
        print(submit(json.load(sys.stdin)))
    else:
        raise SystemExit("Gebruik python -m arena.advisor context of submit (JSON via stdin).")


if __name__ == "__main__":
    main()
