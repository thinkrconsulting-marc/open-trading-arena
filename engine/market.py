"""Publieke referentiekoersen van Kraken Spot in euro."""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BASE = "https://api.kraken.com/0/public/"
PAIRS = {"BTC": ("XBTEUR", "XXBTZEUR"), "ETH": ("ETHEUR", "XETHZEUR")}
SOURCE = "Kraken Spot L2"
MAX_QUOTE_AGE = timedelta(seconds=20)
HOUR = timedelta(hours=1)
BAR_COUNT = 168
MIN_BARS = 74
FEE_SCHEDULE = "https://www.bolero.be/nl/markten-en-producten/producten/crypto"


def decimal_value(value, *, zero=False):
    """Valideer hoeveelheden en prijzen zonder binaire afronding."""
    try:
        number = Decimal(str(value))
    except (ValueError, InvalidOperation) as error:
        raise ValueError("Ongeldig decimaal getal.") from error
    if not number.is_finite() or number < 0 or (number == 0 and not zero):
        raise ValueError("De hoeveelheid of prijs valt buiten het toegestane bereik.")
    if number.adjusted() > 15 or number.as_tuple().exponent < -18:
        raise ValueError("Getal overschrijdt de toegestane precisie.")
    return number


def as_utc(value):
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value
    if not isinstance(timestamp, datetime) or timestamp.tzinfo is None:
        raise ValueError("Tijdstempel met tijdzone vereist.")
    return timestamp.astimezone(timezone.utc)


def _from_epoch(value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("Kraken gaf een ongeldige tijdstempel terug.")
    return datetime.fromtimestamp(value, timezone.utc)


def _result(endpoint, **params):
    url = BASE + endpoint + ("?" + urlencode(params) if params else "")
    request = Request(url, headers={"Accept": "application/json", "User-Agent": "OpenTrading/1.0", "Cache-Control": "no-cache"})
    with urlopen(request, timeout=12) as response:
        body = json.load(response)
    if not isinstance(body, dict) or body.get("error") != [] or not isinstance(body.get("result"), dict):
        raise ValueError(f"Kraken gaf geen bruikbare gegevens voor {endpoint}.")
    return body["result"]


def _pair(symbol):
    if symbol not in PAIRS:
        raise ValueError("Instrument valt buiten het geverifieerde handelsuniversum.")
    return PAIRS[symbol]


def validate_quote(quote, now):
    """Controleer beide boekzijden en de lokale ontvangsttijd voor gebruik."""
    _pair(quote["symbol"])
    if quote["source"] != SOURCE or quote["currency"] != "EUR" or quote["market_status"] != "online":
        raise ValueError("Geen online EUR-referentiemarkt.")
    if decimal_value(quote["bid"]) >= decimal_value(quote["ask"]):
        raise ValueError("Bied- en laatprijzen vormen geen geldig orderboek.")
    observed = as_utc(quote["observed_at"])
    current = as_utc(now)
    if not current - MAX_QUOTE_AGE <= observed <= current:
        raise ValueError("Ontvangsttijd van het orderboek is ongeldig of verouderd.")
    for side in ("bid", "ask"):
        decimal_value(quote[side + "_size"])
        if not current - MAX_QUOTE_AGE <= as_utc(quote[side + "_at"]) <= observed:
            raise ValueError("Orderboek bevat een verouderde of toekomstige koers.")


def get_quote(symbol):
    pair, result_key = _pair(symbol)
    status = _result("SystemStatus").get("status")
    if status != "online":
        raise ValueError(f"Kraken is niet open voor normale handel ({status}).")
    entries = _result("Depth", pair=pair, count=1).get(result_key, {})
    now = datetime.now(timezone.utc)
    quote = {"symbol": symbol, "currency": "EUR", "market_status": status, "source": SOURCE,
             "observed_at": now.isoformat(), "url": BASE + "Depth?" + urlencode({"pair": pair, "count": 1})}
    for side in ("bid", "ask"):
        levels = entries.get(side + "s")
        if not levels or len(levels[0]) != 3:
            raise ValueError("Kraken-orderboek is onvolledig.")
        price, size, updated = levels[0]
        quote.update({side: str(decimal_value(price)), side + "_size": str(decimal_value(size)),
                      side + "_at": _from_epoch(updated).isoformat()})
    validate_quote(quote, now)
    return quote


def completed_candles(symbol):
    pair, result_key = _pair(symbol)
    rows = _result("OHLC", pair=pair, interval=60).get(result_key, [])
    # Kraken documenteert de laatste rij als de lopende, nog onvolledige candle.
    closed = rows[:-1][-BAR_COUNT:]
    if len(closed) < MIN_BARS:
        raise ValueError("Onvoldoende afgesloten uurcandles.")
    candles = []
    now = datetime.now(timezone.utc)
    previous = None
    for row in closed:
        if len(row) != 8:
            raise ValueError("Onvolledige Kraken-candle.")
        start = _from_epoch(row[0])
        if start.minute or start.second or (previous is not None and start != previous + HOUR):
            raise ValueError("Onderbreking in de uurcandles.")
        prices = [decimal_value(value) for value in row[1:5]]
        if not (prices[2] <= min(prices[0], prices[3]) <= max(prices[0], prices[3]) <= prices[1]):
            raise ValueError("Inconsistente OHLC-prijzen.")
        candles.append(dict(zip(("open", "high", "low", "close"), map(str, prices)),
                            open_at=start.isoformat(), volume=str(decimal_value(row[6], zero=True))))
        previous = start
    if not now - HOUR - timedelta(minutes=2) <= previous + HOUR <= now:
        raise ValueError("De laatste voltooide uurcandle is verouderd of toekomstig.")
    return candles
