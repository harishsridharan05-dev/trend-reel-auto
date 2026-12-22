"""Google News RSS (no key): India top stories, entertainment and 'viral' searches."""
from __future__ import annotations

import feedparser
import requests

from agents.schemas import RawSignal
from core.retry import with_retry
from tools.sources.base import HTTP_TIMEOUT_S, USER_AGENT, Source

_BASE = "https://news.google.com/rss"
_LOCALE = "hl=en-IN&gl=IN&ceid=IN:en"
FEEDS = {
    "top stories": f"{_BASE}?{_LOCALE}",
    "entertainment": f"{_BASE}/headlines/section/topic/ENTERTAINMENT?{_LOCALE}",
    "viral": f"{_BASE}/search?q=viral+trend+india+when:3d&{_LOCALE}",
    "instagram trend": f"{_BASE}/search?q=instagram+reels+trend+when:7d&{_LOCALE}",
}
PER_FEED = 12


def _feed(url: str) -> feedparser.FeedParserDict:
    def call():
        r = requests.get(url, timeout=HTTP_TIMEOUT_S, headers={"User-Agent": USER_AGENT})
        r.raise_for_status()
        return feedparser.parse(r.content)
    try:
        return call()
    except requests.exceptions.ProxyError:
        raise  # blocked by a proxy/firewall; retrying will not help
    except Exception:  # noqa: BLE001 - one retry for transient errors
        return with_retry(call, what="Google News RSS", max_attempts=1)


def fetch() -> list[RawSignal]:
    out: list[RawSignal] = []
    errors: list[Exception] = []
    from urllib.parse import quote_plus

    from tools.sources.base import brand_search_terms

    feeds = dict(FEEDS)
    for term in brand_search_terms(6):      # the brand's own field (e.g. medical education news)
        feeds[term] = f"{_BASE}/search?q={quote_plus(term)}+when:7d&{_LOCALE}"
    for label, url in feeds.items():
        try:
            entries = _feed(url).entries[:PER_FEED]
        except requests.exceptions.ConnectionError:
            raise  # site unreachable or blocked: the other feeds will fail the same way
        except Exception as exc:  # noqa: BLE001 - keep the other feeds
            errors.append(exc)
            continue
        for e in entries:
            publisher = getattr(getattr(e, "source", None), "title", "") or ""
            out.append(RawSignal(source="google_news", title=e.get("title", ""),
                                 detail=f"{label}; {publisher}".strip("; "),
                                 metric=e.get("published", ""), url=e.get("link", "")))
    if not out and errors:
        raise errors[0]
    return out


SOURCE = Source(name="google_news", label="📰 Google News", fetch=fetch)
