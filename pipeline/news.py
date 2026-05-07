"""
Multi-source Japanese news fetcher.

Sources:
  1. Google News RSS (per-company keyword search) - primary
  2. Yahoo Finance Japan (per-stock URL pattern)
  3. JP business RSS feeds filtered by company name mention
     - Yahoo!ニュース ビジネス
     - 東洋経済オンライン
     - Japan Times (English)

All sources are RSS, no scraping dependencies needed.
Cached per-company for 30 minutes.
"""

import re
import time
import urllib.parse
from datetime import datetime
from xml.etree import ElementTree
from dataclasses import dataclass, field
from typing import Optional

import requests

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
TIMEOUT = 12


# General JP business RSS feeds (no per-company filter at source level)
_GENERAL_RSS = {
    "yahoo_jp_business": {
        "name": "Yahoo!ニュース ビジネス",
        "url": "https://news.yahoo.co.jp/rss/topics/business.xml",
    },
    "toyokeizai": {
        "name": "東洋経済オンライン",
        "url": "https://toyokeizai.net/list/feed/rss",
    },
    "boj": {
        "name": "日本銀行",
        "url": "https://www.boj.or.jp/rss/whatsnew.xml",
    },
}


@dataclass
class NewsItem:
    title: str
    link: str
    source: str
    published_at: str
    snippet: str = ""
    pub_date: Optional[datetime] = field(default=None, compare=False)


# In-memory cache: key=(code, lang) → (timestamp, items)
_cache: dict[tuple[str, str], tuple[float, list[NewsItem]]] = {}
CACHE_TTL = 30 * 60  # 30 minutes


def _parse_rss_date(date_str: str) -> Optional[datetime]:
    if not date_str:
        return None
    for fmt in (
        "%a, %d %b %Y %H:%M:%S %z",
        "%a, %d %b %Y %H:%M:%S %Z",
        "%Y-%m-%dT%H:%M:%S%z",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d",
    ):
        try:
            return datetime.strptime(date_str.strip(), fmt)
        except ValueError:
            continue
    return None


def _fetch_rss(url: str) -> list[dict]:
    """Fetch RSS feed and return raw items."""
    try:
        resp = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})
        resp.raise_for_status()
    except Exception:
        return []

    try:
        root = ElementTree.fromstring(resp.content)
    except ElementTree.ParseError:
        return []

    items = []
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        description = (item.findtext("description") or "").strip()
        pub_date_str = item.findtext("pubDate") or ""
        pub_date = _parse_rss_date(pub_date_str)
        source_el = item.find("source")
        source = source_el.text.strip() if source_el is not None and source_el.text else ""

        # Strip HTML from description
        description = re.sub(r"<[^>]+>", " ", description).strip()
        description = re.sub(r"\s+", " ", description)

        if title:
            items.append({
                "title": title,
                "link": link,
                "source": source,
                "snippet": description[:200],
                "pub_date_str": pub_date_str,
                "pub_date": pub_date,
            })
    return items


def _fetch_google_news(query: str, lang: str = "ja") -> list[NewsItem]:
    """Per-company keyword search via Google News RSS."""
    encoded = urllib.parse.quote(query)
    if lang == "ja":
        url = f"https://news.google.com/rss/search?q={encoded}&hl=ja&gl=JP&ceid=JP:ja"
    else:
        url = f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"

    items = []
    for r in _fetch_rss(url):
        title = r["title"]
        source = r["source"]
        # Google News appends " - Source" to title
        if " - " in title and not source:
            parts = title.rsplit(" - ", 1)
            if len(parts) == 2:
                title = parts[0]
                source = parts[1]

        items.append(NewsItem(
            title=title, link=r["link"], source=source,
            published_at=r["pub_date_str"], snippet=r["snippet"],
            pub_date=r["pub_date"],
        ))
    return items


def _fetch_yahoo_finance_jp(code: str) -> list[NewsItem]:
    """Yahoo Finance Japan per-stock news page.

    Filter to news articles only (exclude discussion board posts)."""
    # Use Google News with site filter, exclude bbs/keiziban paths
    query = f'"{code}" site:finance.yahoo.co.jp -inurl:bbs -inurl:cm'
    encoded = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded}&hl=ja&gl=JP&ceid=JP:ja"

    items = []
    for r in _fetch_rss(url):
        title = r["title"]
        source = r["source"] or "Yahoo!ファイナンス"
        if " - " in title:
            parts = title.rsplit(" - ", 1)
            if len(parts) == 2:
                title, source = parts[0], parts[1]

        # Skip discussion board posts (掲示板)
        if "掲示板" in title or "/bbs/" in r["link"] or "/cm/" in r["link"]:
            continue

        items.append(NewsItem(
            title=title, link=r["link"], source=source,
            published_at=r["pub_date_str"], snippet=r["snippet"],
            pub_date=r["pub_date"],
        ))
    return items


# Quality filter: exclude noise sources/patterns
_NOISE_PATTERNS = [
    "掲示板",
    "口コミ",
    "/bbs/",
    "/cm/",
    "/forum/",
]

def _is_quality_news(item: NewsItem) -> bool:
    """Return False for low-quality items (forum posts, comments, etc.)."""
    text = item.title + " " + item.link
    return not any(p in text for p in _NOISE_PATTERNS)


def _fetch_general_jp_rss_for(company_name: str, code: str) -> list[NewsItem]:
    """Fetch general JP business RSS feeds and filter by company name mention."""
    matched = []
    # Match if company name (without 株式会社 etc.) appears in title or snippet
    short_name = (
        company_name
        .replace("株式会社", "")
        .replace("(株)", "")
        .replace("ホールディングス", "")
        .replace("グループ", "")
        .strip()
    )

    keywords = [short_name, code]

    for source_key, source_info in _GENERAL_RSS.items():
        try:
            for r in _fetch_rss(source_info["url"]):
                text = r["title"] + " " + r["snippet"]
                if any(kw in text for kw in keywords if len(kw) >= 2):
                    matched.append(NewsItem(
                        title=r["title"],
                        link=r["link"],
                        source=source_info["name"],
                        published_at=r["pub_date_str"],
                        snippet=r["snippet"][:200],
                        pub_date=r["pub_date"],
                    ))
        except Exception:
            continue
    return matched


def _dedupe(items: list[NewsItem]) -> list[NewsItem]:
    """Remove duplicate articles by normalized title."""
    seen = set()
    result = []
    for item in items:
        # Normalize title: remove punctuation, whitespace
        norm = re.sub(r"[^\w]", "", item.title.lower())[:50]
        if norm in seen:
            continue
        seen.add(norm)
        result.append(item)
    return result


def get_company_news(code: str, company_name: str, limit: int = 15, lang: str = "ja") -> list[dict]:
    """Get aggregated news for a company from multiple sources.

    Returns list of dicts with: title, link, source, publishedAt, snippet, sourceType.
    """
    cache_key = (code, lang)
    now = time.time()
    if cache_key in _cache:
        ts, cached = _cache[cache_key]
        if now - ts < CACHE_TTL:
            return [_to_dict(i, "cached") for i in cached[:limit]]

    all_items = []

    # 1. Google News keyword search (most relevant)
    google_query = f"{company_name} {code}"
    google_items = _fetch_google_news(google_query, lang=lang)
    for item in google_items:
        all_items.append((item, "google"))

    # 2. Yahoo Finance JP specific
    yahoo_items = _fetch_yahoo_finance_jp(code)
    for item in yahoo_items:
        all_items.append((item, "yahoo_finance"))

    # 3. JP business RSS feeds filtered by company mention
    rss_items = _fetch_general_jp_rss_for(company_name, code)
    for item in rss_items:
        all_items.append((item, "jp_business"))

    # Dedupe, filter noise, and sort by date
    just_items = [i for i, _ in all_items if _is_quality_news(i)]
    deduped = _dedupe(just_items)
    def _sort_key(item):
        d = item.pub_date
        if d is None:
            return datetime(1970, 1, 1).timestamp()
        return d.timestamp() if d.tzinfo is None else d.astimezone().timestamp()
    deduped.sort(key=_sort_key, reverse=True)

    _cache[cache_key] = (now, deduped)

    # Build source type map for display
    source_type_map = {item.title: source_type for item, source_type in all_items}

    return [_to_dict(item, source_type_map.get(item.title, "google")) for item in deduped[:limit]]


def _to_dict(item: NewsItem, source_type: str) -> dict:
    return {
        "title": item.title,
        "link": item.link,
        "source": item.source,
        "publishedAt": item.published_at,
        "snippet": item.snippet,
        "sourceType": source_type,
    }
