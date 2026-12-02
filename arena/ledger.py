"""Openbaar, chronologisch handelsjournaal. De dagbestanden zijn de bron van waarheid."""

import hashlib
import json
import os
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from engine.market import as_utc

START_CENTS = 2_000_000
ZERO_HASH = "0" * 64
REPO_URL = "https://github.com/thinkrconsulting-marc/open-trading-arena"


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(record):
    encoded = json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def read_events(folder):
    events = []
    for path in sorted((folder / "days").glob("*.json")):
        events.extend(json.loads(path.read_text(encoding="utf-8"))["events"])
    verify(events)
    return events


def verify(events):
    previous = ZERO_HASH
    previous_at = None
    for seq, row in enumerate(events, 1):
        body = {key: value for key, value in row.items() if key != "hash"}
        if row["seq"] != seq or row["prev_hash"] != previous or digest(body) != row["hash"]:
            raise ValueError(f"Ongeldige hashketen bij gebeurtenis {seq}.")
        if (row["type"] == "START") != (seq == 1):
            raise ValueError("Ongeldige start van het journaal.")
        if seq == 1:
            initial = row["data"].get("equity_cents")
            if type(initial) is not int or initial != START_CENTS or row["data"].get("currency") != "EUR":
                raise ValueError("Onjuist startkapitaal of valuta.")
        event_at = as_utc(row["at"])
        if previous_at is not None and event_at < previous_at:
            raise ValueError("Gebeurtenissen staan buiten tijdsvolgorde.")
        previous_at = event_at
        previous = row["hash"]


def append(events, kind, data):
    event = {"seq": len(events) + 1, "type": kind, "at": now(), "data": data,
             "prev_hash": events[-1]["hash"] if events else ZERO_HASH,
             "run_id": os.environ.get("GITHUB_RUN_ID"), "code_commit": os.environ.get("GITHUB_SHA")}
    event["hash"] = digest(event)
    events.append(event)
    return event


def balances(events):
    cash, fees, positions = START_CENTS, 0, {}
    trades = []
    for index, event in enumerate(events):
        if event["type"] != "FILL":
            continue
        fill = event["data"]
        intent = events[index - 1]
        if intent["type"] != "INTENT" or intent["hash"] != fill["intent_hash"]:
            raise ValueError("Uitvoering zonder direct voorafgaande intentie.")
        if not as_utc(intent["at"]) <= as_utc(fill["published_at"]) < as_utc(fill["at"]) <= as_utc(event["at"]):
            raise ValueError("Publicatie- of uitvoeringstijd komt niet overeen met het journaal.")
        from engine.execution import execute
        order = dict(intent["data"], published_at=fill["published_at"])
        checked = execute(order, fill["quote"], cash, positions, fill["at"])
        if any(fill[key] != value for key, value in checked.items()):
            raise ValueError("Uitvoering komt niet overeen met het orderboek of het kasboek.")
        cash += fill["cash_delta_cents"]
        fees += fill["fee_cents"]
        positions[fill["symbol"]] = fill["position_after"]
        trades.append(dict(fill, hash=event["hash"]))
    return cash, fees, positions, trades


def valuation(cash, positions, quotes):
    rows = []
    for symbol, quantity in positions.items():
        if not Decimal(quantity):
            continue
        quote = quotes.get(symbol, {})
        bid = quote.get("bid")
        value = None if bid is None else int((Decimal(quantity) * Decimal(bid) * 100).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP))
        rows.append(dict(symbol=symbol, quantity=quantity, bid=bid, value_cents=value,
                         quote_at=quote.get("bid_at")))
    equity = None if any(row["value_cents"] is None for row in rows) else cash + sum(
        row["value_cents"] for row in rows)
    return rows, equity


def snapshot(events):
    cash, fees, quantities, trades = balances(events)
    last = events[-1]
    latest = next((e for e in reversed(events) if "quotes" in e["data"]), None)
    quotes = dict(latest["data"]["quotes"]) if latest else {}
    if last["type"] == "FILL":
        quotes[last["data"]["symbol"]] = last["data"]["quote"]
    positions, equity = valuation(cash, quantities, quotes)
    history = [{"at": e["at"], "equity_cents": e["data"]["equity_cents"]} for e in events
               if e["data"].get("equity_cents") is not None]
    if equity is not None and (not history or history[-1]["at"] != last["at"]):
        history.append(dict(at=last["at"], equity_cents=equity))
    recent = history[-192:]
    daily = {point["at"][:10]: point for point in history[:-192]}
    state = {"START": "waiting", "SKIP": "blocked"}.get(last["type"], "active")
    return {"starting_cash_cents": START_CENTS, "cash_cents": cash, "equity_cents": equity,
            "fees_cents": fees, "positions": positions, "trade_count": len(trades), "as_of": last["at"],
            "history": list(daily.values()) + recent, "state": state, "message": last["data"]["reason"],
            "latest_hash": last["hash"], "repo_url": REPO_URL, "quotes": quotes,
            "valuation_at": latest["at"] if latest else None}, trades


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n",
                    encoding="utf-8")


def save(folder: Path, events):
    verify(events)
    status, trades = snapshot(events)
    day = events[-1]["at"][:10]
    write_json(folder / "days" / (day + ".json"), {"events": [e for e in events if e["at"].startswith(day)]})
    write_json(folder / "status.json", status)
    write_json(folder / "trades.json", {"trades": trades})
    write_json(folder / "events.json", {"events": events[-60:], "total": len(events),
               "days": sorted({e["at"][:10] for e in events}), "archive": "/api/events?day=YYYY-MM-DD"})
