"""Trend sources. Each module exposes ``SOURCE: Source``.

Every source is optional: a missing key or a network failure produces a
``SourceReport`` with status ``skipped`` / ``failed`` and the scan carries on.
"""
from tools.sources.base import Source, SourceRun, run_sources  # noqa: F401


def all_sources() -> list["Source"]:
    """The default source set, in display order."""
    from tools.sources import apify_instagram, google_news, google_trends, reddit, youtube

    return [youtube.SOURCE, google_news.SOURCE, google_trends.SOURCE, reddit.SOURCE, apify_instagram.SOURCE]
