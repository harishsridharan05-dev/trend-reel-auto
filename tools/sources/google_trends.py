"""Google Trends (no key).

Primary: the public "Daily Search Trends" RSS feed for India. Fallback: the
unofficial ``pytrends`` library, which Google breaks from time to time, so it
is strictly best-effort.
"""
from __future__ import annotations

import contextlib
import io

import feedparser
import requests

from agents.schemas import RawSignal
from tools.sources.base import HTTP_TIMEOUT_S, USER_AGENT, Source

RSS_URL = "https://trends.google.com/trending/rss?geo=IN"
LIMIT = 25


def _from_rss() -> list[RawSignal]:
    r = requests.get(RSS_URL, timeout=HTTP_TIMEOUT_S, headers={"User-Agent": USER_AGENT})
    r.raise_for_status()
    out: list[RawSignal] = []
    for i, e in enumerate(feedparser.parse(r.content).entries[:LIMIT], start=1):
        # feedparser flattens the ht: namespace: ht_approx_traffic, ht_news_item_title, ...
        traffic = e.get("ht_approx_traffic", "")
        news = e.get("ht_news_item_title", "")
        out.append(RawSignal(source="google_trends", title=e.get("title", ""),
                             detail=f"related headline: {news}" if news else "",
                             metric=f"search rank {i}" + (f", {traffic} searches" if traffic else "")))
    return out


def _from_pytrends() -> list[RawSignal]:
    from pytrends.request import TrendReq

    # retries must stay 0: pytrends 4.9.2 passes an argument urllib3 2.x removed (method_whitelist)
    py = TrendReq(hl="en-IN", tz=330, timeout=(10, HTTP_TIMEOUT_S), retries=0, backoff_factor=0)
    df = py.trending_searches(pn="india")
    return [RawSignal(source="google_trends", title=str(term), metric=f"daily search rank {i}")
            for i, term in enumerate(df.iloc[:, 0].tolist()[:LIMIT], start=1)]


def fetch() -> list[RawSignal]:
    try:
        return _from_rss()
    except requests.exceptions.ConnectionError:
        raise  # site unreachable or blocked; pytrends uses the same host
    except Exception:  # noqa: BLE001 - feed changed? try the unofficial library
        # pytrends prints its own chatter to stdout; keep the console clean.
        with contextlib.redirect_stdout(io.StringIO()):
            return _from_pytrends()


SOURCE = Source(name="google_trends", label="📈 Google Trends", fetch=fetch)
