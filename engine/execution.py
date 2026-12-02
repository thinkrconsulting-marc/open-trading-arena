"""Reproduceerbare virtuele fills op het eerste geschikte, nieuwe orderboek."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from .market import FEE_SCHEDULE, as_utc, decimal_value, validate_quote

CENT_PER_EURO = 100
COST_FRACTION = Decimal("0.005")
MIN_COMMISSION_CENTS = 500
QUANTITY_STEP = Decimal("0.000001")
INTENT_TTL = timedelta(minutes=30)


def fee_cents(gross_cents):
    """Makelaarsloon aan elke zijde. Persoonlijke fiscaliteit valt buiten de score."""
    if type(gross_cents) is not int or gross_cents <= 0:
        raise ValueError("Brutowaarde moet positief zijn en in eurocent staan.")
    proportional = (gross_cents * COST_FRACTION).to_integral_value(rounding=ROUND_HALF_UP)
    return max(MIN_COMMISSION_CENTS, int(proportional))


def _quantity(value):
    quantity = decimal_value(value)
    if quantity.quantize(QUANTITY_STEP) != quantity:
        raise ValueError("Bolero ondersteunt tot zes decimalen per order.")
    return quantity


def _match(intent, quote, current):
    if intent["side"] not in ("BUY", "SELL") or intent["symbol"] != quote["symbol"]:
        raise ValueError("Orderzijde of handelspaar is ongeldig.")
    validate_quote(quote, current)
    published = as_utc(intent["published_at"])
    book_side = "ask" if intent["side"] == "BUY" else "bid"
    if not published < as_utc(quote[book_side + "_at"]) <= current <= published + INTENT_TTL:
        raise ValueError("Geen nieuwe koers binnen de looptijd van het gepubliceerde order.")
    price = decimal_value(quote[book_side])
    limit = decimal_value(intent["limit_price"])
    if (book_side == "ask" and price > limit) or (book_side == "bid" and price < limit):
        raise ValueError("De actuele koers ligt buiten de vooraf vastgelegde limiet.")
    quantity = _quantity(intent["quantity"])
    if quantity > decimal_value(quote[book_side + "_size"]):
        raise ValueError("Onvoldoende volume op de beste koers om het volledige order uit te voeren.")
    return quantity, price


def execute(intent, quote, cash_cents, positions, now=None):
    """Bereken één fill. De aanroeper publiceert en dedupliceert per intent-ID."""
    current = datetime.now(timezone.utc) if now is None else as_utc(now)
    quantity, price = _match(intent, quote, current)
    gross = int((price * quantity * CENT_PER_EURO).to_integral_value(rounding=ROUND_HALF_UP))
    fee = fee_cents(gross)
    held = decimal_value(positions.get(intent["symbol"], "0"), zero=True)
    if type(cash_cents) is not int or cash_cents < 0:
        raise ValueError("Ongeldig cashsaldo.")
    buy = intent["side"] == "BUY"
    delta = (-gross if buy else gross) - fee
    after = held + quantity if buy else held - quantity
    if cash_cents + delta < 0 or after < 0:
        raise ValueError("Onvoldoende cash inclusief kosten, of onvoldoende positie.")
    return {"symbol": intent["symbol"], "side": intent["side"], "quantity": format(quantity, "f"),
            "price": format(price, "f"), "at": current.isoformat(), "gross_cents": gross,
            "fee_cents": fee, "tax_cents": 0, "cash_delta_cents": delta,
            "cash_after_cents": cash_cents + delta, "position_after": format(after, "f"),
            "fee_source": FEE_SCHEDULE, "quote": dict(quote)}
