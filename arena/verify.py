"""Verifieer de openbare hashketen, reken alle fills na en vergelijk de API-bestanden."""

import json
import sys
from pathlib import Path
from .ledger import read_events, snapshot


def verify_book(folder):
    rows = read_events(folder)
    if not rows:
        raise ValueError("Het archief is leeg.")
    status, trades = snapshot(rows)
    for name, result in (("status", status), ("trades", {"trades": trades})):
        if result != json.loads((folder / (name + ".json")).read_text(encoding="utf-8")):
            raise ValueError(f"{name}.json wijkt af van het herberekende archief.")
    return {"events": len(rows), "trades": len(trades), "cash_cents": status["cash_cents"],
            "head": rows[-1]["hash"]}


if __name__ == "__main__":
    print(json.dumps(verify_book(Path(sys.argv[1])), indent=2))
