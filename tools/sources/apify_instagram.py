"""Instagram hashtag posts via Apify (optional; uses free monthly credits)."""
from __future__ import annotations

import config
from agents.schemas import RawSignal
from tools.sources.base import Source

ACTOR = "apify/instagram-hashtag-scraper"
HASHTAGS = ["reelsindia", "trendingreels", "indianmemes"]
LIMIT = 15


def fetch() -> list[RawSignal]:
    from apify_client import ApifyClient

    client = ApifyClient(config.APIFY_TOKEN)
    run = client.actor(ACTOR).call(run_input={"hashtags": HASHTAGS, "resultsLimit": LIMIT}, timeout_secs=180)
    out: list[RawSignal] = []
    for item in client.dataset(run["defaultDatasetId"]).iterate_items():
        caption = item.get("caption") or ""
        music = (item.get("musicInfo") or {}).get("song_name", "")
        out.append(RawSignal(source="instagram", title=caption[:120] or "(no caption)",
                             detail=f"tags: {' '.join((item.get('hashtags') or [])[:6])}; audio: {music}",
                             metric=f"{item.get('likesCount', 0)} likes", url=item.get("url", "")))
    return out


SOURCE = Source(name="instagram", label="📸 Instagram (Apify)", fetch=fetch, required=("APIFY_TOKEN",),
                how_to_enable="free token at console.apify.com")
