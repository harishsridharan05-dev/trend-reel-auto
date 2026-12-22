"""YouTube Data API v3: India's most-popular chart plus recent viral Shorts.

Quota: videos.list = 1 unit, search.list = 100 units (free daily quota is
10,000), so one scan costs about 200 units. The key is sent in the
``X-Goog-Api-Key`` header so it never appears in a URL or log line.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import requests

import config
from agents.schemas import RawSignal
from core.retry import with_retry
from tools.sources.base import HTTP_TIMEOUT_S, Source

API = "https://www.googleapis.com/youtube/v3"
SHORTS_QUERIES = ("trending reel india", "viral meme india shorts")


def _get(path: str, params: dict) -> dict:
    def call() -> dict:
        r = requests.get(f"{API}/{path}", params=params, timeout=HTTP_TIMEOUT_S,
                         headers={"X-Goog-Api-Key": config.YOUTUBE_API_KEY or ""})
        r.raise_for_status()
        return r.json()
    return with_retry(call, what=f"YouTube {path}", max_attempts=3)


def _views(n: str | int | None) -> str:
    try:
        v = int(n or 0)
    except ValueError:
        return ""
    for unit, size in (("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if v >= size:
            return f"{v / size:.1f}{unit} views"
    return f"{v} views"


def fetch() -> list[RawSignal]:
    out: list[RawSignal] = []
    chart = _get("videos", {"part": "snippet,statistics", "chart": "mostPopular", "regionCode": "IN",
                            "maxResults": 25})
    for v in chart.get("items", []):
        sn = v.get("snippet", {})
        out.append(RawSignal(
            source="youtube", title=sn.get("title", ""),
            detail=f"channel: {sn.get('channelTitle', '')}; tags: {', '.join((sn.get('tags') or [])[:5])}",
            metric=f"#{len(out) + 1} trending IN, {_views(v.get('statistics', {}).get('viewCount'))}",
            url=f"https://youtu.be/{v.get('id', '')}",
        ))

    since = (datetime.now(timezone.utc) - timedelta(days=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
    from tools.sources.base import brand_search_terms

    for q in (*SHORTS_QUERIES, *brand_search_terms(4)):
        res = _get("search", {"part": "snippet", "q": q, "type": "video", "videoDuration": "short",
                              "regionCode": "IN", "relevanceLanguage": "en", "order": "viewCount",
                              "publishedAfter": since, "maxResults": 15})
        for it in res.get("items", []):
            sn = it.get("snippet", {})
            vid = it.get("id", {}).get("videoId", "")
            out.append(RawSignal(source="youtube", title=sn.get("title", ""),
                                 detail=f"Short; channel: {sn.get('channelTitle', '')}",
                                 metric=f"top Shorts this week for '{q}'", url=f"https://youtu.be/{vid}"))
    return out


SOURCE = Source(name="youtube", label="📺 YouTube", fetch=fetch, required=("YOUTUBE_API_KEY",),
                how_to_enable="free key from Google Cloud Console → YouTube Data API v3")
