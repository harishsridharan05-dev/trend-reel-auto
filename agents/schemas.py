"""Pydantic models passed between agents (structured output only)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# ── Trend Scout ────────────────────────────────────────────

SourceName = Literal["youtube", "google_news", "google_trends", "reddit", "instagram", "web_search"]


class RawSignal(BaseModel):
    """One scraped item from a trend source (untrusted until sanitised)."""

    source: str
    title: str
    detail: str = ""
    metric: str = ""      # e.g. "2.1M views", "rank 3", "4.3k upvotes"
    url: str = ""         # kept for the UI only; never sent to the LLM


class SourceReport(BaseModel):
    """How one source fared in a scan (shown in the UI and CLI)."""

    name: str
    status: Literal["ok", "skipped", "failed"]
    count: int = 0
    message: str = ""
    from_cache: bool = False


class Trend(BaseModel):
    """A consolidated trend, as returned by the Trend Scout."""

    id: str = Field(description="Short slug, e.g. 't01'")
    name: str = Field(description="Short catchy name of the trend")
    description: str = Field(description="1-2 sentences: what it is and why people are engaging")
    format_or_mechanic: str = Field(description="How the reel format works (structure, edit, punchline pattern)")
    platform_origin: str = Field(description="Where it started or is biggest, e.g. Instagram Reels, YouTube Shorts, X")
    audio_hint: str = Field(description="Trending audio/sound style if any, else 'original audio'")
    momentum: Literal["rising", "peaking", "dying"]
    urgency_hours: int = Field(description="Hours left before the trend feels stale to post on", ge=1, le=720)
    sensitivity_flag: bool = Field(description="True if it touches politics, religion, tragedy, health claims "
                                               "or other no-go topics")
    sensitivity_reason: str = Field(default="", description="Why it is sensitive, if flagged")
    sources: list[str] = Field(description="Which inputs support it: youtube, google_news, google_trends, "
                                           "reddit, instagram, web_search")


class TrendList(BaseModel):
    trends: list[Trend]


class RejectedTrend(BaseModel):
    trend: Trend
    reason: str
