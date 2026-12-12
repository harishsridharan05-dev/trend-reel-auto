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


# ── Content Writer ─────────────────────────────────────────

class ContentConcept(BaseModel):
    """A reel concept that ties one trend to a brand product or USP."""

    concept_id: str = Field(description="Leave as 'c00'; code assigns ids")
    trend_id: str = Field(description="id of the trend this concept rides, e.g. 't03'")
    title: str
    one_line_pitch: str = Field(description="The whole idea in one punchy sentence")
    product_tie_in: str = Field(description="Which product/USP and why it is part of the joke or format itself")
    scene_outline: list[str] = Field(description="3-6 short beats, in order, for a 15-25s reel")
    tone: str = Field(description="e.g. deadpan, chaotic, wholesome, dramatic parody")
    target_emotion: str = Field(description="e.g. 'that's so me', nostalgia, FOMO, laugh")
    offer: str = Field(default="", description="Exactly one of the dummy offers, or empty")


class NoFit(BaseModel):
    trend_id: str
    reason: str = Field(description="Why no brand product fits this trend naturally")


class WriterOutput(BaseModel):
    concepts: list[ContentConcept]
    no_fit: list[NoFit] = Field(description="Trends rejected with NO_FIT")


# ── AI Feasibility Judge ───────────────────────────────────

SCORE_FIELDS = ("visual_generability", "human_independence", "trend_format_match", "brand_accuracy",
                "authenticity_ok")


class JudgeScores(BaseModel):
    """Five 0-10 scores (clamped to that range in code)."""

    visual_generability: int = Field(description="Can every scene be made from AI stills, stock "
                                                              "footage and motion graphics?")
    human_independence: int = Field(description="Does it work with no real person on camera?")
    trend_format_match: int = Field(description="Can our tools reproduce the trend's format faithfully?")
    brand_accuracy: int = Field(description="Can products/brand be shown correctly without generated "
                                                         "logos or text?")
    authenticity_ok: int = Field(description="Will it feel native and fun, not uncanny or cheap AI?")


class JudgeAssessment(BaseModel):
    """What the LLM returns per concept. It does NOT choose the route."""

    concept_id: str
    scores: JudgeScores
    blocking_issue: str = Field(description="The single biggest obstacle to a high-quality AI reel, or 'none'")
    reason: str = Field(description="One or two sentences explaining the scores")
    ai_adaptation_tip: str = Field(description="How a modified version could work as an AI reel; empty if it "
                                               "already can")
    ip_risk: bool = Field(description="True if the concept depends on someone else's characters, footage, "
                                      "logos, celebrity likeness or a song that must be reproduced")
    ip_note: str = Field(default="", description="What the IP dependency is, if any")


class JudgeOutput(BaseModel):
    assessments: list[JudgeAssessment]


class Verdict(BaseModel):
    """Final routing decision, computed in Python from the judge's scores."""

    concept_id: str
    scores: JudgeScores
    average: float
    minimum: int
    route: Literal["ai", "human"]
    blocking_issue: str = ""
    reason: str = ""
    ai_adaptation_tip: str = ""
    ip_risk: bool = False
    ip_note: str = ""
    rejected: bool = False          # true → not produced at all (IP risk)
    overridden: bool = False
