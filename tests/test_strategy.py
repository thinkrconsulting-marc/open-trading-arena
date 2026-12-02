import json
import os
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from strategy import decide
from strategy.model import MODEL, extract, model_decision
from strategy.news import FEEDS, collect_news, parse_feed
from strategy.rules import apply_rules


NOW = datetime(2026, 12, 2, 12, 3, tzinfo=timezone.utc)
STAMP = NOW.isoformat()


def news():
    return {"as_of": STAMP, "sources": [], "articles": [
        {"id": f"id-{i}", "title": title, "category": kind, "published_at": STAMP, "source": "test", "url": ""}
        for i, (title, kind) in enumerate([("Market update", "beurs"), ("World news", "wereld")])
    ]}


def tape(direction=1):
    candles = []
    for i in range(73):
        price = Decimal(1000 + direction * i * 2)
        tick = NOW.replace(minute=0) - timedelta(hours=73 - i)
        candles.append({"open_at": tick.isoformat(), "close": str(price), "high": str(price + 1), "low": str(price - 1)})
    bid = Decimal(candles[-1]["close"])
    quote = {"symbol": "BTC", "currency": "EUR", "market_status": "online", "source": "Kraken Spot L2",
             "observed_at": STAMP, "bid_at": STAMP, "ask_at": STAMP, "bid": str(bid),
             "ask": str(bid + 1), "bid_size": "42", "ask_size": "42"}
    return {"BTC": {"candles": candles, "quote": quote}}


def sample_decision():
    return {"action": "buy", "symbol": "BTC", "quantity": "1.1", "limit_price": "1000.20",
            "reason": "Modelbeslissing in de test.", "evidence_ids": ["id-0"]}


def response(data):
    return {"id": "resp_test", "model": MODEL, "status": "completed", "output": [
        {"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": json.dumps(data)}]}
    ]}


class NewsTests(unittest.TestCase):
    def test_bad_future_stale_and_offsite_items_excluded(self):
        def item(date, domain):
            return f"<item><title>A &amp; B</title><link>https://{domain}/news</link><pubDate>{date}</pubDate></item>"
        valid = item(STAMP, "www.bbc.com")
        others = [item(stamp, "www.bbc.com") for stamp in ("bad", "2024-01-01T00:00:00Z", "2026-12-03T00:00:00Z")]
        raw = ("<rss><channel>" + "".join([valid, valid, *others, item(STAMP, "bbc.com.example")]) + "</channel></rss>").encode()
        articles = parse_feed(raw, FEEDS[0], NOW)
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["title"], "A & B")

    def test_invalid_xml_doctype(self):
        with self.assertRaises(ValueError):
            parse_feed(b"<!DOCTYPE rss><rss/>", FEEDS[0], NOW)

    def test_each_outage_reported(self):
        with patch("strategy.news.urlopen", side_effect=TimeoutError):
            snapshot = collect_news()
        self.assertFalse(snapshot["articles"])
        self.assertEqual(len(snapshot["sources"]), len(FEEDS))
        self.assertTrue(all("onbereikbaar" in s["status"] for s in snapshot["sources"]))


class StrategyTests(unittest.TestCase):
    def setUp(self):
        self.portfolio = {"cash_cents": 2_000_000, "positions": {}}

    def test_positive_trends_cover_roundtrip(self):
        decision = apply_rules(self.portfolio, tape(), news(), NOW)
        self.assertEqual(decision["action"], "buy")
        self.assertIsNone(decision["model"])
        self.assertEqual(decision["origin"], "Astra-regelstrategie")
        self.assertLess(float(decision["limit_price"]) * float(decision["quantity"]), 3600)

    def test_existing_exposure_leaves_only_total_portfolio_headroom(self):
        market = tape()
        market["ETH"] = {"candles": market["BTC"]["candles"],
                         "quote": dict(market["BTC"]["quote"], symbol="ETH")}
        self.portfolio = {"cash_cents": 1_800_000, "positions": {"ETH": "1.700000"}}
        decision = apply_rules(self.portfolio, market, news(), NOW)
        self.assertEqual((decision["action"], decision["symbol"]), ("buy", "BTC"))
        projected = (Decimal(decision["limit_price"]) * Decimal(decision["quantity"]) +
                     Decimal("1.7") * Decimal(market["ETH"]["quote"]["ask"])) * Decimal("1.003")
        equity = Decimal(18000) + Decimal("1.7") * Decimal(market["ETH"]["quote"]["bid"])
        self.assertLess(projected, equity * Decimal("0.20"))
        self.portfolio["positions"]["ETH"] = "8"
        self.assertEqual(apply_rules(self.portfolio, market, news(), NOW)["action"], "hold")

    def test_unpriced_existing_position_blocks_new_entry(self):
        self.portfolio["positions"] = {"ETH": "0.2"}
        self.assertEqual(apply_rules(self.portfolio, tape(), news(), NOW)["action"], "hold")

    def test_news_shock_pauses_entries_with_evidence(self):
        current = news()
        current["articles"][0]["title"] = "Cryptocurrency exchange hacked"
        decision = apply_rules(self.portfolio, tape(), current, NOW)
        self.assertEqual(decision["action"], "hold")
        self.assertIn("id-0", decision["evidence_ids"])

    def test_exit_on_reversal_even_with_news_outage(self):
        self.portfolio["positions"] = {"BTC": "0.255001"}
        decision = apply_rules(self.portfolio, tape(-1), {"as_of": STAMP, "articles": [], "sources": []}, NOW)
        self.assertEqual((decision["action"], decision["quantity"]), ("sell", "0.255001"))

    def test_gap_and_stale_books_block_entry(self):
        market = tape()
        market["BTC"]["candles"][-12]["open_at"] = STAMP
        self.assertEqual(apply_rules(self.portfolio, market, news(), NOW)["status"], "unavailable")
        market = tape()
        market["BTC"]["quote"]["ask_at"] = (NOW - timedelta(minutes=5)).isoformat()
        self.assertEqual(apply_rules(self.portfolio, market, news(), NOW)["action"], "hold")

    def test_rejects_lack_of_source_coverage_and_no_trade_edge(self):
        current = news()
        current["articles"].pop()
        self.assertEqual(apply_rules(self.portfolio, tape(), current, NOW)["action"], "hold")
        self.assertEqual(apply_rules(self.portfolio, tape(0), news(), NOW)["action"], "hold")

    def test_no_default_api_call(self):
        with patch.dict(os.environ, {}, clear=True), patch("strategy.model.api_call") as network:
            result = decide(self.portfolio, {}, news())
        network.assert_not_called()
        self.assertEqual(result["origin"], "Astra-regelstrategie")


class ModelTests(unittest.TestCase):
    def test_explicit_key_and_model_required(self):
        with patch.dict(os.environ, {"OPENAI_TRADING_ENABLED": "1"}, clear=True):
            result = decide({"cash_cents": 2_000_000, "positions": {}}, tape(), news())
        self.assertEqual(result["status"], "unavailable")
        self.assertIsNone(result["model"])

    def test_model_provenance(self):
        valid = response(sample_decision())
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-only", "OPENAI_MODEL": MODEL}, clear=True):
            with patch("strategy.model.api_call", side_effect=[{"id": MODEL}, valid]) as call:
                result = model_decision({"cash_cents": 2_000_000, "positions": {}}, tape(), news(), NOW)
        self.assertEqual(result["model"], MODEL)
        self.assertEqual(result["provider_response_id"], "resp_test")
        self.assertEqual(result["quantity"], "1.100000")
        self.assertEqual(call.call_args_list[1].args[2]["reasoning"], {"effort": "high"})

    def test_unknown_evidence_wrong_model_or_invalid_size_rejected(self):
        invalid = []
        for field, value in (("evidence_ids", ["fake"]), ("quantity", "1.0000001"), ("symbol", "XXX")):
            invalid.append(response(dict(sample_decision(), **{field: value})))
        invalid.append(dict(response(sample_decision()), model="other-model"))
        for bad in invalid:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                extract(bad, news(), tape(), NOW)
