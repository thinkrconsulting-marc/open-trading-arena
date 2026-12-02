"""Timestamped headline snapshots for the paper-trading competition."""

import hashlib
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
from typing import TypedDict
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree


@dataclass(frozen=True)
class Feed:
    source: str
    category: str
    url: str
    domains: tuple[str, ...]


class Article(TypedDict):
    id: str
    title: str
    url: str
    source: str
    category: str
    published_at: str


class FeedStatus(TypedDict):
    source: str
    category: str
    url: str
    status: str
    count: int


class News(TypedDict):
    as_of: str
    articles: list[Article]
    sources: list[FeedStatus]


BBC_DOMAINS = ("bbc.co.uk", "bbc.com")
FEEDS = (
    Feed("BBC Business", "beurs", "https://feeds.bbci.co.uk/news/business/rss.xml", BBC_DOMAINS),
    Feed("BBC World", "wereld", "https://feeds.bbci.co.uk/news/world/rss.xml", BBC_DOMAINS),
    Feed("BBC Politics", "politiek", "https://feeds.bbci.co.uk/news/politics/rss.xml", BBC_DOMAINS),
    Feed("ECB", "monetair", "https://www.ecb.europa.eu/rss/press.html", ("ecb.europa.eu",)),
    Feed("Federal Reserve", "monetair", "https://www.federalreserve.gov/feeds/press_all.xml", ("federalreserve.gov",)),
)
MAX_BYTES = 2_000_000
MAX_ARTICLES_PER_FEED = 8
NEWS_WINDOW = timedelta(hours=72)


def parse_date(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        parsed = parsedate_to_datetime(value)
    if parsed.tzinfo is None:
        raise ValueError("Tijdzone ontbreekt")
    return parsed.astimezone(timezone.utc)


def parse_feed(raw: bytes, feed: Feed, as_of: datetime) -> list[Article]:
    if len(raw) > MAX_BYTES or b"<!DOCTYPE" in raw.upper():
        raise ValueError("Ongeldig feedformaat")
    articles: dict[str, Article] = {}
    for item in ElementTree.fromstring(raw).findall(".//{*}item"):
        url = (item.findtext("{*}link") or "").strip()
        address = urlsplit(url)
        host = address.hostname or ""
        if address.scheme != "https" or not any(host == d or host.endswith("." + d) for d in feed.domains):
            continue
        try:
            published = parse_date(item.findtext("{*}pubDate") or item.findtext("{*}date") or "")
        except (TypeError, ValueError, OverflowError):
            continue
        title = " ".join(re.sub("<[^>]+>", "", unescape(item.findtext("{*}title") or "")).split())[:350]
        if not title or not as_of - NEWS_WINDOW <= published <= as_of:
            continue
        item_id = hashlib.sha256(url.encode()).hexdigest()[:20]
        articles[item_id] = Article(id=item_id, title=title, url=url, source=feed.source,
                                    category=feed.category, published_at=published.isoformat())
    return sorted(articles.values(), key=lambda article: article["published_at"], reverse=True)[:MAX_ARTICLES_PER_FEED]


def fetch_feed(feed: Feed, as_of: datetime) -> tuple[FeedStatus, list[Article]]:
    status = FeedStatus(source=feed.source, category=feed.category, url=feed.url, status="ok", count=0)
    try:
        request = Request(feed.url, headers={"User-Agent": "OpenTradingCompetition/1.0"})
        with urlopen(request, timeout=8) as response:
            articles = parse_feed(response.read(MAX_BYTES + 1), feed, as_of)
    except (OSError, ValueError, ElementTree.ParseError) as error:
        status["status"] = f"onbereikbaar ({type(error).__name__})"
        return status, []
    status["count"] = len(articles)
    return status, articles


def collect_news() -> News:
    cutoff = datetime.now(timezone.utc)
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        results = list(pool.map(lambda feed: fetch_feed(feed, cutoff), FEEDS))
    articles = {article["id"]: article for _, items in results for article in items}
    sorted_articles = sorted(articles.values(), key=lambda article: article["published_at"], reverse=True)
    return News(as_of=datetime.now(timezone.utc).isoformat(), articles=sorted_articles,
                sources=[status for status, _ in results])
