"""Published trading rules, v1. All prices are EUR, cash and fees are cents."""

import re
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_DOWN, ROUND_UP
from typing import TypedDict

from engine.market import as_utc, decimal_value, validate_quote
from engine.execution import fee_cents
from .news import News


VERSION = "astra-momentum-v1"
ORIGIN = "Astra-regelstrategie"
SYMBOLS = ("BTC", "ETH")
UNIT = Decimal("0.000001")
CENT = Decimal("0.01")
TARGET_CRYPTO_FRACTION = Decimal("0.18")
SLIPPAGE = Decimal("0.0015")
TREND_BUFFER = Decimal("0.0075")
MAX_6H_RANGE = Decimal("0.10")
MIN_BUDGET = 100_000
HOUR = timedelta(hours=1)
SHOCK = re.compile(
    r"\b(exchange hack|exchange hacked|withdrawals? halted|halts? withdrawals?|"
    r"capital controls|emergency rate hike|banking crisis|crypto ban|flash crash|"
    r"strait of hormuz closed|closes strait of hormuz)\b", re.I
)


class Portfolio(TypedDict):
    cash_cents: int
    positions: dict[str, str]


class Tape(TypedDict):
    quote: dict[str, str]
    candles: list[dict[str, str]]


class Decision(TypedDict):
    action: str
    symbol: str
    quantity: str
    limit_price: str
    reason: str
    evidence_ids: list[str]
    model: str | None
    provider_response_id: str | None
    origin: str
    status: str
    decided_at: str
    strategy_version: str


def hold(reason: str, now: datetime, status: str = "ok") -> Decision:
    return Decision(action="hold", symbol="", quantity="0.000000", limit_price="0.00", reason=reason,
                    evidence_ids=[], model=None, provider_response_id=None, origin=ORIGIN,
                    status=status, decided_at=now.isoformat(), strategy_version=VERSION)


def news_context(news: News, now: datetime) -> tuple[bool, list[str], list[str]]:
    if not now - timedelta(minutes=5) <= as_utc(news["as_of"]) <= now:
        return False, [], []
    articles = [a for a in news["articles"] if now - timedelta(hours=36) <= as_utc(a["published_at"]) <= now]
    categories = {a["category"] for a in articles}
    covered = bool(categories & {"beurs", "monetair"}) and bool(categories & {"wereld", "politiek"})
    hits = [a["id"] for a in articles if SHOCK.search(a["title"])]
    return covered, hits, [a["id"] for a in articles[:3]]


def trend(tape: Tape, now: datetime) -> tuple[Decimal, Decimal, Decimal]:
    validate_quote(tape["quote"], now)
    bars = tape["candles"][-73:]
    if len(bars) != 73:
        raise ValueError("73 volledige uurcandles nodig")
    starts = [as_utc(bar["open_at"]) for bar in bars]
    if starts[-1] != now.replace(minute=0, second=0, microsecond=0) - HOUR:
        raise ValueError("Laatste uurcandle ontbreekt")
    if any(b - a != HOUR for a, b in zip(starts, starts[1:])):
        raise ValueError("Onderbroken koersreeks")
    closes = [decimal_value(bar["close"]) for bar in bars]
    last_six = bars[-6:]
    band = max(decimal_value(b["high"]) for b in last_six) / min(decimal_value(b["low"]) for b in last_six) - 1
    return closes[-1] / closes[-25] - 1, closes[-1] / closes[0] - 1, band


def order(action: str, ticker: str, amount: Decimal, limit: Decimal, reason: str,
          evidence: list[str], now: datetime) -> Decision:
    result = hold(reason, now)
    result.update(action=action, symbol=ticker, quantity=format(amount, ".6f"),
                  limit_price=format(limit, ".2f"), evidence_ids=evidence)
    return result


def entry_budget(portfolio: Portfolio, market: dict[str, Tape], now: datetime) -> int:
    cash = portfolio["cash_cents"]
    exposure = Decimal(0)
    for symbol, amount in portfolio["positions"].items():
        owned = decimal_value(amount, zero=True)
        if not owned:
            continue
        if symbol not in market:
            return 0
        quote = market[symbol]["quote"]
        validate_quote(quote, now)
        # Value holdings at the ask for the exposure cap, including the permitted limit variation.
        exposure += owned * decimal_value(quote["ask"]) * 100 * Decimal("1.003")
    headroom = TARGET_CRYPTO_FRACTION * (cash + exposure) - exposure
    return max(0, min(cash, int(headroom)))


def candidate(ticker: str, tape: Tape, portfolio: Portfolio, news_signals: tuple, budget: int,
              now: datetime) -> tuple[Decimal, Decision]:
    day, three_days, band = trend(tape, now)
    quote = tape["quote"]
    bid, ask = decimal_value(quote["bid"]), decimal_value(quote["ask"])
    covered, shocks, articles = news_signals
    owned = decimal_value(portfolio["positions"].get(ticker, "0"), zero=True)
    summary = f"{ticker} over 24 uur {day:+.2%}, over 72 uur {three_days:+.2%}, bandbreedte 6 uur {band:.2%}."
    if owned and (day < -TREND_BUFFER or three_days < 0 or (shocks and day < 0)):
        amount = min(owned, decimal_value(quote["bid_size"])).quantize(UNIT, rounding=ROUND_DOWN)
        limit = (bid * (1 - SLIPPAGE)).quantize(CENT, rounding=ROUND_DOWN)
        if amount > 0 and amount * limit > 5:
            return Decimal(1000), order("sell", ticker, amount, limit, summary + " Uitstap bij trendomslag.",
                                        (shocks or articles)[:4], now)
    if owned or budget < MIN_BUDGET:
        return Decimal(-1), hold(summary + " Bestaande positie of onvoldoende ruimte onder de cryptolimiet van 18%.", now)
    if not covered or shocks:
        result = hold(summary + (" Nieuwsfilter signaleert verhoogd risico." if shocks else " Nieuwsdekking onvoldoende."), now)
        result["evidence_ids"] = (shocks or articles)[:4]
        return Decimal(-1), result
    limit = (ask * (1 + SLIPPAGE)).quantize(CENT, rounding=ROUND_UP)
    quantity = min((Decimal(budget - fee_cents(budget)) / 100) / limit,
                   decimal_value(quote["ask_size"])).quantize(UNIT, rounding=ROUND_DOWN)
    gross = int(quantity * limit * 100)
    if gross < MIN_BUDGET:
        return Decimal(-1), hold(summary + " Te weinig uitvoerbaar volume.", now)
    hurdle = Decimal(2 * fee_cents(gross)) / gross + (ask / bid - 1) + 2 * SLIPPAGE + TREND_BUFFER
    if day <= hurdle or three_days <= hurdle or band >= MAX_6H_RANGE:
        return Decimal(-1), hold(summary + f" Instap vereist beide trends boven {hurdle:.2%} en een band onder 10%.", now)
    return min(day, three_days), order("buy", ticker, quantity, limit,
                                       summary + f" Beide trends boven de kostendrempel van {hurdle:.2%}.", articles, now)


def apply_rules(portfolio: Portfolio, market: dict[str, Tape], news: News, now: datetime) -> Decision:
    signals = news_context(news, now)
    if type(portfolio["cash_cents"]) is not int or portfolio["cash_cents"] < 0:
        raise ValueError("Ongeldig kassaldo")
    try:
        budget = entry_budget(portfolio, market, now)
    except (ValueError, KeyError, TypeError, ArithmeticError):
        # A stale holding cannot be valued for a new buy. Other positions may still be sold.
        budget = 0
    candidates = []
    for symbol in SYMBOLS:
        if symbol not in market:
            continue
        try:
            candidates.append(candidate(symbol, market[symbol], portfolio, signals, budget, now))
        except (ValueError, KeyError, TypeError, ArithmeticError) as error:
            candidates.append((Decimal(-2), hold(f"{symbol} heeft onbruikbare marktdata ({error}).", now, "unavailable")))
    if not candidates:
        return hold("Geen gevalideerde koersgegevens beschikbaar.", now, "unavailable")
    best = max(candidates, key=lambda item: item[0])[1]
    if best["action"] == "hold":
        best["reason"] = " ".join(result["reason"] for _, result in candidates)
        best["evidence_ids"] = (signals[1] or signals[2])[:4]
    return best
