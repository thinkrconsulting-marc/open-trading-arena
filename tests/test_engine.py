import io
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from engine import market
from engine.execution import execute, fee_cents


class ExecutionTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 2, 10, tzinfo=timezone.utc)
        stamp = self.now - timedelta(seconds=1)
        self.quote = {"symbol": "BTC", "currency": "EUR", "market_status": "online",
                      "source": market.SOURCE, "observed_at": self.now.isoformat(),
                      "bid_at": stamp.isoformat(), "ask_at": stamp.isoformat(), "bid": "999",
                      "ask": "1000", "bid_size": "2", "ask_size": "3"}
        self.intent = {"symbol": "BTC", "side": "BUY", "quantity": "2", "limit_price": "1000",
                       "published_at": (self.now - timedelta(seconds=3)).isoformat()}

    def test_roundtrip(self):
        bought = execute(self.intent, self.quote, 2_000_000, {}, self.now)
        self.assertEqual((bought["gross_cents"], bought["fee_cents"]), (200_000, 1000))
        self.intent.update(side="SELL", limit_price="999")
        sold = execute(self.intent, self.quote, bought["cash_after_cents"], {"BTC": "2"}, self.now)
        self.assertEqual(sold["position_after"], "0")
        # €2 spread + €10 commission + €9.99 commission.
        self.assertEqual(sold["cash_after_cents"], 2_000_000 - 2199)

    def test_fees(self):
        for gross, fee in ((1, 500), (99_999, 500), (100_000, 500), (100_100, 501), (1_000_000, 5000)):
            self.assertEqual(fee_cents(gross), fee)
        for invalid in (0, -1, 1.1, True):
            with self.assertRaises(ValueError):
                fee_cents(invalid)

    def test_order_rejections(self):
        for overrides in ({"symbol": "ETH"}, {"side": "SHORT"}, {"quantity": "3.000001"},
                          {"quantity": "0.0000001"}, {"quantity": "NaN"}, {"quantity": "-1"},
                          {"limit_price": "999"}, {"side": "SELL", "limit_price": "999"},
                          {"published_at": self.quote["ask_at"]}, {"published_at": "2026-01-01T10:00:00Z"},
                          {"published_at": "2026-12-02T09:59:57"}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                execute(self.intent | overrides, self.quote, 2_000_000, {}, self.now)
        for cash in (200_000, -1, True):
            with self.assertRaises(ValueError):
                execute(self.intent, self.quote, cash, {}, self.now)

    def test_bad_books(self):
        for overrides in ({"market_status": "maintenance"}, {"source": "historical"},
                          {"currency": "USD"}, {"bid": "1001"}, {"ask_size": "Infinity"},
                          {"bid_at": (self.now - timedelta(seconds=21)).isoformat()},
                          {"ask_at": (self.now + timedelta(seconds=1)).isoformat()},
                          {"observed_at": (self.now + timedelta(seconds=1)).isoformat()}):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                execute(self.intent, self.quote | overrides, 2_000_000, {}, self.now)


class PublicDataTest(unittest.TestCase):
    def test_raw_fetch(self):
        for body, success in (({"error": [], "result": {"status": "online"}}, True),
                              ({"error": ["temporarily unavailable"]}, False)):
            with patch.object(market, "urlopen", return_value=io.BytesIO(json.dumps(body).encode())):
                if success:
                    self.assertEqual(market._result("SystemStatus")["status"], "online")
                else:
                    with self.assertRaises(ValueError):
                        market._result("SystemStatus")

    @patch.object(market, "_result")
    def test_depth(self, fetch):
        timestamp = int(datetime.now(timezone.utc).timestamp())
        book = {"XXBTZEUR": {"bids": [["10.25", "1.5", timestamp]], "asks": [["10.26", "2", timestamp]]}}
        fetch.side_effect = [{"status": "online"}, book]
        self.assertEqual(market.get_quote("BTC")["bid"], "10.25")
        for responses in ([{"status": "post_only"}], [{"status": "online"}, {}],
                          [{"status": "online"}, {"XXBTZEUR": {"bids": [["1","2",True]]}}]):
            fetch.side_effect = responses
            with self.assertRaises(ValueError):
                market.get_quote("BTC")
        with self.assertRaises(ValueError):
            market.get_quote("SOL")

    @patch.object(market, "_result")
    def test_candles(self, fetch):
        current = int(datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0).timestamp())
        rows = [[current - hour * 3600, "101", "103", "100", "102", "101.5", "10", 2]
                for hour in reversed(range(75))]
        # Onvolledige laatste candle mag de beslissing niet beïnvloeden.
        rows[-1][4] = "999999"
        fetch.return_value = {"XETHZEUR": rows}
        candles = market.completed_candles("ETH")
        self.assertEqual((len(candles), candles[-1]["close"]), (74, "102"))
        for invalid in (rows[1:], rows[:5] + [rows[4]] + rows[6:],
                        [row[:] if i != 3 else row[:2] + ["95"] + row[3:] for i, row in enumerate(rows)]):
            fetch.return_value = {"XETHZEUR": invalid}
            with self.assertRaises(ValueError):
                market.completed_candles("ETH")
