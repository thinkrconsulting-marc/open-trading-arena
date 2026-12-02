"""Eén geserialiseerde, publiek verankerde competitieronde op GitHub Actions."""

import json
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from engine.execution import execute
from engine.market import PAIRS, as_utc, completed_candles, get_quote
from strategy import collect_news, decide
from . import ledger

BOOK = Path(".journal")


def git(*args):
    return subprocess.check_output(["git", "-C", str(BOOK), *args], text=True).strip()


def publish(events, kind, data):
    event = ledger.append(events, kind, data)
    ledger.save(BOOK, events)
    git("add", "days", "status.json", "events.json", "trades.json")
    git("commit", "-m", f"data: {event['seq']} {kind} {event['hash'][:12]}")
    if kind == "START":
        git("push", "--atomic", "origin", "HEAD:refs/heads/ledger", "HEAD:refs/tags/competition-genesis")
    else:
        git("push", "origin", "HEAD:refs/heads/ledger")
    return event


def fetch_market(symbol):
    candles = completed_candles(symbol)
    return {"candles": candles, "quote": get_quote(symbol)}


def observation():
    market, failures = {}, {}
    with ThreadPoolExecutor(max_workers=3) as pool:
        headlines = pool.submit(collect_news)
        requests = {symbol: pool.submit(fetch_market, symbol) for symbol in PAIRS}
        for symbol, future in requests.items():
            try:
                market[symbol] = future.result()
            except (OSError, ValueError, KeyError) as error:
                failures[symbol] = str(error)[:220]
        news = headlines.result()
    return market, news, failures


def external_decision(raw, head):
    order = json.loads(raw)
    if order["base_head"] != head:
        raise ValueError("Het model baseerde zijn besluit op een intussen gewijzigd kasboek.")
    current = datetime.now(timezone.utc)
    if not current - timedelta(minutes=10) <= as_utc(order["decided_at"]) <= current:
        raise ValueError("Het ingezonden modelbesluit is verlopen of toekomstig.")
    if order["action"] not in ("hold", "buy", "sell") or not 1 <= len(order["reason"]) <= 900:
        raise ValueError("Ongeldige actie of motivatie.")
    if order["action"] != "hold" and order["symbol"] not in PAIRS:
        raise ValueError("Onbekend handelspaar.")
    return {key: order.get(key) for key in ("action", "symbol", "quantity", "limit_price", "reason",
            "decided_at", "sources")} | {"origin": "Codex-inzending", "actor": os.getenv("GITHUB_ACTOR"),
            "model_claim": order.get("model"), "base_head": head}


def finish(events, intent, cash, positions):
    # De push is hier al door GitHub bevestigd. De lokale klok is een conservatieve ondergrens.
    barrier = ledger.now()
    anchor = git("rev-parse", "HEAD")
    time.sleep(5)
    receipt = {"published_at": barrier, "intent_hash": intent["hash"], "intent_commit": anchor}
    quote = None
    try:
        quote = get_quote(intent["data"]["symbol"])
        order = dict(intent["data"], published_at=barrier)
        result = execute(order, quote, cash, positions)
    except (OSError, ValueError, KeyError, ArithmeticError, TypeError) as error:
        return publish(events, "SKIP", {**receipt, "reason": str(error)[:350], "attempted_quote": quote})
    return publish(events, "FILL", {**result, **receipt, "reason": order["reason"]})


def run():
    events = ledger.read_events(BOOK)
    if not events:
        publish(events, "START", {"reason": "Competitie geopend met €20.000 fictief startkapitaal.",
                                  "equity_cents": ledger.START_CENTS, "currency": "EUR"})
    head = events[-1]["hash"]
    if events[-1]["type"] == "INTENT":
        publish(events, "SKIP", {"reason": "De vorige runner stopte na publicatie. Het order is vervallen.",
                                "intent_hash": head})
        return
    cash, _, positions, _ = ledger.balances(events)
    market, news, failures = observation()
    quotes = {symbol: entry["quote"] for symbol, entry in market.items()}
    _, equity = ledger.valuation(cash, positions, quotes)
    context = {"quotes": quotes, "equity_cents": equity, "market_errors": failures,
               "news": news, "portfolio_cash_cents": cash,
               "latest_close": {s: m["candles"][-1] for s, m in market.items()}}
    if len(market) != len(PAIRS):
        publish(events, "SKIP", {**context, "reason": "Koerscontrole onvolledig. " +
                                " ".join(f"{s}: {message}" for s, message in failures.items())})
        return
    raw = os.getenv("MODEL_DECISION", "").strip()
    try:
        decision = external_decision(raw, head) if raw else decide(
            {"cash_cents": cash, "positions": positions}, market, news)
        data = dict(context, **{"decision": decision, "reason": decision["reason"]})
        if decision["action"] == "hold":
            publish(events, "HOLD", data)
            return
        symbol = decision["symbol"]
        qty = Decimal(decision["quantity"])
        if (not qty.is_finite() or qty <= 0 or symbol not in PAIRS
                or decision["action"] not in ("buy", "sell")):
            raise ValueError("Ongeldige orderparameters.")
        if decision["action"] == "buy" and equity is not None:
            # Deelnemer mag maximaal 20% totaal in crypto beleggen bij het openen.
            maximum = Decimal(equity) * Decimal("0.20")
            exposure = equity - cash
            if exposure + qty * Decimal(decision["limit_price"]) * 100 > maximum:
                raise ValueError("Aankoop overschrijdt 20% totale cryptoblootstelling.")
    except (ValueError, KeyError, ArithmeticError, TypeError) as error:
        publish(events, "SKIP", {**context, "reason": str(error)[:350]})
        return
    intent = publish(events, "INTENT", {**data, "symbol": symbol, "quantity": str(qty),
                     "side": decision["action"].upper(), "limit_price": decision["limit_price"]})
    finish(events, intent, cash, positions)


if __name__ == "__main__":
    run()
