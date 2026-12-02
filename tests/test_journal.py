import json
import subprocess
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from arena import ledger
from arena import round as runner
from engine.execution import execute
from engine.market import SOURCE


ORIGIN = datetime(2026, 12, 2, 12, tzinfo=timezone.utc)
ANCHOR = "a" * 40


def stamp(seconds):
    return (ORIGIN + timedelta(seconds=seconds)).isoformat()


def quote(symbol, seconds, bid="999", ask="1000"):
    return dict(symbol=symbol, source=SOURCE, currency="EUR", market_status="online",
                bid=bid, ask=ask, bid_size="5", ask_size="5", observed_at=stamp(seconds),
                bid_at=stamp(seconds), ask_at=stamp(seconds))


class JournalTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.remote = []
        self.remote_head = None
        self.pushes = []
        self.attempts = []
        market = {s: {"candles": [{"close": "999"}], "quote": quote(s, 0)} for s in ("BTC", "ETH")}
        decision = {"action": "buy", "symbol": "BTC", "quantity": "2", "limit_price": "1000",
                    "reason": "Berekening gecontroleerd."}
        self.enterContext(patch.object(runner, "BOOK", self.folder))
        self.enterContext(patch.object(runner, "observation", return_value=(market, {}, {})))
        self.enterContext(patch.object(runner, "decide", return_value=decision))
        self.enterContext(patch.dict("os.environ", {"MODEL_DECISION": ""}))
        self.enterContext(patch.object(ledger, "now", side_effect=[stamp(i) for i in (0, 1, 2, 6, 7, 8)]))
        self.enterContext(patch.object(runner, "git", side_effect=self.git))
        self.enterContext(patch.object(runner.time, "sleep", return_value=None))
        self.enterContext(patch.object(runner, "get_quote", side_effect=self.execution_quote))
        self.enterContext(patch.object(runner, "execute", side_effect=lambda *args: execute(*args, now=stamp(5))))

    def git(self, *args):
        if args[0] == "push":
            self.pushes.append(args)
            self.remote = ledger.read_events(self.folder)
            self.remote_head = ANCHOR
        if args[0] == "rev-parse":
            self.assertIsNotNone(self.remote_head)
            return self.remote_head
        return ""

    def execution_quote(self, symbol):
        self.assertEqual(self.remote[-1]["type"], "INTENT")
        self.attempts.append(self.remote[-1]["hash"])
        return quote(symbol, 4)

    def test_publication_then_fill_and_replay(self):
        runner.run()
        self.assertEqual([e["type"] for e in self.remote], ["START", "INTENT", "FILL"])
        intent, fill = self.remote[-2:]
        self.assertEqual(self.attempts, [intent["hash"]])
        self.assertEqual(self.pushes[0], ("push", "--atomic", "origin", "HEAD:refs/heads/ledger",
                                          "HEAD:refs/tags/competition-genesis"))
        self.assertTrue(all("HEAD:refs/tags/competition-genesis" not in p for p in self.pushes[1:]))
        self.assertEqual(fill["data"]["intent_commit"], ANCHOR)
        self.assertEqual(fill["data"]["published_at"], stamp(2))
        cash, fees, positions, trades = ledger.balances(ledger.read_events(self.folder))
        self.assertEqual((cash, fees, positions), (1_799_000, 1000, {"BTC": "2"}))
        self.assertEqual(trades[0]["hash"], fill["hash"])
        status = json.loads((self.folder / "status.json").read_text(encoding="utf-8"))
        self.assertEqual(status["equity_cents"], 1_998_800)
        self.assertEqual(status["trade_count"], 1)

    def test_failed_intent_push_makes_no_orderbook_request(self):
        def fail_intent(*args):
            if args[0] == "push" and self.remote:
                raise subprocess.CalledProcessError(1, args)
            return self.git(*args)

        with patch.object(runner, "git", side_effect=fail_intent), self.assertRaises(subprocess.CalledProcessError):
            runner.run()
        self.assertEqual(self.attempts, [])
        self.assertEqual(self.remote[-1]["type"], "START")

    def test_interrupted_intent_is_retired_without_retry(self):
        with patch.object(runner, "finish", side_effect=RuntimeError("Gestopt")), self.assertRaises(RuntimeError):
            runner.run()
        with patch.object(runner, "observation", side_effect=AssertionError("Geen nieuwe strategie aanroepen")):
            runner.run()
        self.assertEqual([e["type"] for e in self.remote], ["START", "INTENT", "SKIP"])
        self.assertEqual(self.remote[-1]["data"]["intent_hash"], self.remote[-2]["hash"])
        self.assertEqual(self.attempts, [])
        self.assertEqual(ledger.balances(self.remote), (2_000_000, 0, {}, []))

    def test_failed_match_is_visible_and_book_is_untouched(self):
        with patch.object(runner, "get_quote", return_value=quote("BTC", 4, ask="1000.01")):
            runner.run()
        self.assertEqual([e["type"] for e in self.remote], ["START", "INTENT", "SKIP"])
        self.assertEqual(self.remote[-1]["data"]["attempted_quote"]["ask"], "1000.01")
        self.assertEqual(ledger.balances(self.remote), (2_000_000, 0, {}, []))

    def test_chain_and_fill_calculations_are_verified_independently(self):
        runner.run()
        for field in ("gross_cents", "fee_cents", "cash_after_cents"):
            events = deepcopy(self.remote)
            fill = events[-1]
            fill["data"][field] += 1
            with self.subTest(field=field), self.assertRaises(ValueError):
                ledger.verify(events)
            fill["hash"] = ledger.digest({k: v for k, v in fill.items() if k != "hash"})
            ledger.verify(events)
            with self.subTest(field=field), self.assertRaises(ValueError):
                ledger.balances(events)
        with self.assertRaises(ValueError):
            ledger.balances(self.remote + [self.remote[-1]])

    def test_receipt_must_be_between_intent_and_fill_publication(self):
        runner.run()
        for field, time in (("published_at", 0), ("at", 7)):
            events = deepcopy(self.remote)
            events[-1]["data"][field] = stamp(time)
            with self.subTest(field=field), self.assertRaises(ValueError):
                ledger.balances(events)

    def test_genesis_amount_and_chronology(self):
        runner.run()
        for changes in ({"equity_cents": 2_500_000}, {"currency": "USD"}):
            genesis = deepcopy(self.remote[0])
            genesis["data"].update(changes)
            genesis["hash"] = ledger.digest({k: v for k, v in genesis.items() if k != "hash"})
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                ledger.verify([genesis])
        events = deepcopy(self.remote)
        fill = events[-1]
        fill["at"] = stamp(0)
        fill["hash"] = ledger.digest({k: v for k, v in fill.items() if k != "hash"})
        with self.assertRaises(ValueError):
            ledger.verify(events)
