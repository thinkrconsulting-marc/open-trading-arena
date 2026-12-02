"""Public strategy entry points. API inference is explicitly opt-in."""

import os
from datetime import datetime, timezone

from .model import model_decision
from .news import News, collect_news
from .rules import Decision, Portfolio, Tape, apply_rules

__all__ = ["collect_news", "decide"]


def decide(portfolio: Portfolio, market: dict[str, Tape], news: News) -> Decision:
    now = datetime.now(timezone.utc)
    if os.getenv("OPENAI_TRADING_ENABLED") == "1":
        return model_decision(portfolio, market, news, now)
    return apply_rules(portfolio, market, news, now)
