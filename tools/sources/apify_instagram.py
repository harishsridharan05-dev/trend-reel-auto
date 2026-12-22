"""Instagram hashtag posts via Apify (optional; uses free monthly credits)."""
from __future__ import annotations

import config
from agents.schemas import RawSignal
from tools.sources.base import Source

ACTOR = "apify/instagram-hashtag-scraper"
HASHTAGS = ["reelsindia", "trendingreels", "indianmemes"]
LIMIT = 15
MAX_BRAND_TAGS = 4
RUN_TIMEOUT_S = 240
MAX_CHARGE_USD = "0.50"            # hard cap per scan, well inside the free $5/month


def hashtags() -> list[str]:
    """General Indian reels tags plus the active brand's own (``trend_hashtags``)."""
    try:
        from core.brand import load_brand
        extra = [t.lstrip("#").lower() for t in load_brand().trend_hashtags][:MAX_BRAND_TAGS]
    except Exception:  # noqa: BLE001 - a broken profile must not stop the scan
        extra = []
    return list(dict.fromkeys([*HASHTAGS, *extra]))


def _get(obj, key: str, default=None):
    """apify-client 1.x returns dicts, 2.x+ returns models: read either."""
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, None) or getattr(obj, "".join(w.title() if i else w for i, w in enumerate(key.split("_"))), default)


def fetch() -> list[RawSignal]:
    from apify_client import ApifyClient

    client = ApifyClient(config.APIFY_TOKEN)
    run_input = {"hashtags": hashtags(), "resultsLimit": LIMIT}
    try:                                   # apify-client 2.x+
        from datetime import timedelta
        from decimal import Decimal
        run = client.actor(ACTOR).call(run_input=run_input, run_timeout=timedelta(seconds=RUN_TIMEOUT_S),
                                       max_total_charge_usd=Decimal(MAX_CHARGE_USD))
    except TypeError:                      # apify-client 1.x
        run = client.actor(ACTOR).call(run_input=run_input, timeout_secs=RUN_TIMEOUT_S)
    if run is None:
        raise RuntimeError("Apify run did not finish")
    dataset = _get(run, "defaultDatasetId") or _get(run, "default_dataset_id")
    if not dataset:
        raise RuntimeError("Apify run finished without a dataset")
    out: list[RawSignal] = []
    for item in client.dataset(dataset).iterate_items():
        caption = item.get("caption") or ""
        music = (item.get("musicInfo") or {}).get("song_name", "")
        out.append(RawSignal(source="instagram", title=caption[:120] or "(no caption)",
                             detail=f"tags: {' '.join((item.get('hashtags') or [])[:6])}; audio: {music}",
                             metric=f"{item.get('likesCount', 0)} likes", url=item.get("url", "")))
    return out


SOURCE = Source(name="instagram", label="📸 Instagram (Apify)", fetch=fetch, required=("APIFY_TOKEN",),
                how_to_enable="free token at console.apify.com")
