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
    recognisable_hook: str = Field(default="", description="The exact thing a viewer recognises within 2 seconds: "
                                   "the format's opening line or structure, the catchphrase, the event, or the sound")
    evidence: list[str] = Field(default_factory=list, description="2-4 short quotes copied word-for-word from the raw "
                                "signals (video titles, headlines, post captions) that show people doing this; for "
                                "web_search trends, the headline or post title found")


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
    audience: str = Field(default="", description="Who this reel is mainly for, per the brand's content strategy "
                                                  "(e.g. 'students' or 'institutions')")
    trend_element: str = Field(default="", description="What makes the trend instantly recognisable in THIS reel "
                               "(its hook line, structure, event or sound) and how it appears in the first 2 seconds")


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


# ── ④A Team Script Writer ──────────────────────────────────

class Hook(BaseModel):
    first_2s: str = Field(description="What the viewer sees and hears in the first 2 seconds")
    on_screen_text: str = Field(description="Bold text overlay for the hook (max ~8 words)")


class Shot(BaseModel):
    timestamp: str = Field(description="e.g. '0:00-0:02'")
    shot: str = Field(description="Framing / camera, e.g. 'close-up, handheld', 'wide, tripod'")
    who: str = Field(description="Team member name(s) from the roster, or 'none' for product/insert shots")
    action: str = Field(description="What happens on camera")
    dialogue_or_text: str = Field(description="Spoken line, or on-screen text in [brackets]; '-' if none")


class CastMember(BaseModel):
    name: str = Field(description="Exactly a name from the team roster")
    role: str = Field(description="Their part in the reel")
    why: str = Field(description="Why their vibe suits the part")


class CallSheet(BaseModel):
    """What the LLM writes for one team shoot (copy fields are added by a cheaper second call)."""

    concept_id: str
    duration_s: int = Field(description="Target reel length in seconds, 15-30")
    hook: Hook
    shot_list: list[Shot] = Field(description="5-9 shots covering the whole reel in order")
    cast: list[CastMember]
    location_in_office: str = Field(description="Where in a typical office to shoot (pantry, desk area, entrance…)")
    props: list[str]
    dont_do: list[str] = Field(description="3-5 cringe or brand risks to avoid while shooting and editing")


class CallSheetBatch(BaseModel):
    call_sheets: list[CallSheet]


class SocialCopy(BaseModel):
    concept_id: str
    caption: str = Field(description="Instagram caption, 1-3 short lines, brand voice")
    hashtags: list[str] = Field(description="6-10 hashtags without spaces")
    cta: str = Field(description="Short call to action")
    best_post_time: str = Field(description="Day/time window in IST with a one-phrase reason")
    audio_suggestion: str = Field(description="Mood/genre of royalty-free audio to pick from Instagram's in-app "
                                              "Business audio library")


class SocialCopyBatch(BaseModel):
    items: list[SocialCopy]


class TeamScript(BaseModel):
    """The final shoot-ready brief for the office team."""

    concept_id: str
    trend_id: str
    title: str
    one_line_pitch: str
    duration_s: int
    hook: Hook
    shot_list: list[Shot]
    cast: list[CastMember]
    location_in_office: str
    props: list[str]
    audio_suggestion: str
    caption: str
    hashtags: list[str]
    cta: str
    offer: str = ""
    best_post_time: str
    dont_do: list[str]
    ai_alternative: str = ""         # from the Judge's adaptation tip
    fallback_reason: str = ""        # set when an AI reel failed review and fell back here
    safety_flags: list[str] = Field(default_factory=list)
    ai_generated: bool = False


# ── ④B AI Reel Producer ────────────────────────────────────

class Scene(BaseModel):
    scene_no: int
    duration_s: float = Field(description="1.5-4 seconds (adjusted later to fit the voiceover)")
    visual_source: Literal["ai_video", "ai_image", "stock"] = Field(
        description="ai_video for a generated live-action clip (the default for key moments), ai_image for a "
                    "stylised still, stock for generic real-world footage")
    video_prompt: str = Field(default="", description="For ai_video: one continuous shot, max ~4 s. Subject, "
                              "action, setting, camera move, lighting, mood. No text, logos or real people")
    image_prompt: str = Field(description="Prompt for a vertical AI image: subject, setting, style, lighting. "
                                          "No text, no logos, no brand names, no readable labels")
    stock_keywords: str = Field(description="2-4 plain English words to search stock footage, e.g. 'kitchen chai'")
    voiceover_line: str = Field(description="What the narrator says in this scene, max ~9 words")
    on_screen_text: str = Field(description="Short bold overlay text, max ~6 words, or empty")
    camera_motion: Literal["zoom_in", "zoom_out", "pan_left", "pan_right"]
    show_product: bool = Field(description="True to composite a product photo onto this scene")
    product_image_key: str = Field(default="", description="One of the available product keys, or empty")
    # story reels only (filled by code from a StoryScript, never asked of the montage storyboard)
    dialogue: str = ""                 # what the on-screen character says (spoken inside the AI clip)
    continues_previous: bool = False   # clip starts from the last frame of the previous one
    clip_seconds: int = 0              # length of the AI clip to generate (0 = config default)


class Storyboard(BaseModel):
    concept_id: str
    hook_text: str = Field(description="Bold text shown over the first 2 seconds, max ~6 words")
    scenes: list[Scene] = Field(description="5-6 scenes, 15-25 seconds in total")
    end_card_cta: str = Field(description="Soft sign-off for the end card: the brand handle (e.g. '@medisimvr') "
                                          "or empty. Never a sales line")
    music_mood: Literal["upbeat", "dramatic", "chill", "funny", "festive"] = "upbeat"
    # story reels: one continuous mini-story in 2-3 long AI shots with spoken dialogue
    style: Literal["montage", "story"] = "montage"
    story_format: str = ""
    characters: str = ""
    setting: str = ""


# ── ④B Story reels: what Gemini writes (converted to a Storyboard with style="story") ──

class StoryShot(BaseModel):
    shot_no: int
    beat: Literal["hook", "problem", "payoff"] = Field(description="hook = setup, first shot (trend + a stake in "
                                                                  "the first 2 s), problem = the turn or "
                                                                  "escalation, payoff = twist/callback and a "
                                                                  "human reaction (never a moral or pitch)")
    location: str = Field(description="Where this shot happens, a few words; reuse the same place when the "
                                      "story stays there")
    action: str = Field(description="What we see in ONE continuous ~8 s shot: who does what, expressions, "
                                    "camera framing and movement. Visual only, no dialogue here")
    speaker: str = Field(description="Which character speaks (by name from `characters`), or empty for none")
    dialogue: str = Field(description="What that character says on camera, natural Indian English, light "
                                      "in the brand's reel language, 10-15 words (about 4-5 seconds), starting as the shot "
                                      "starts. Empty if no one speaks")
    delivery: str = Field(default="", description="How the line is said: emotion and pace, e.g. 'panicked "
                                                  "and fast', 'smug, slow, to camera'. Empty if no dialogue")
    sound: str = Field(default="", description="Scene sound in this shot (no music): e.g. 'TV commentary "
                                               "murmur and crowd', 'rain on the window', 'doorbell'")
    on_screen_text: str = Field(description="Optional bold text overlay, max 5 words, or empty")
    continues_previous: bool = Field(description="True if this shot continues straight on from the previous "
                                                 "one in the same place (it will start from its last frame)")
    show_product: bool = Field(description="True to place a product photo card in this shot")
    product_image_key: str = Field(default="", description="One of the available product keys, or empty")


class StoryScript(BaseModel):
    format: Literal["character_vlog", "pov_skit", "talking_object", "mini_drama", "cinematic_reveal"] = Field(
        description="The reel format that best fits the trend")
    title: str
    trend_hook: str = Field(default="", description="How a viewer recognises the trend in the first 2 "
                                                    "seconds (what they see and hear)")
    characters: str = Field(description="Exact, reusable description of every character: name, age, look, "
                                        "plain clothes, hair, voice (pitch, energy, accent). Fictional people "
                                        "only. Repeated in every shot")
    setting: str = Field(description="Exact, reusable description of the main place, time of day and lighting")
    style: str = Field(description="Visual style shared by all shots, e.g. 'handheld smartphone vlog, warm "
                                   "natural light, realistic'")
    hook_text: str = Field(description="Bold text over the first 2 seconds, max ~6 words")
    shots: list[StoryShot] = Field(description="2-3 shots that tell ONE continuous story: hook → problem → payoff")
    end_card_cta: str = Field(description="Short call to action for the end card, max ~6 words")
    music_mood: Literal["upbeat", "dramatic", "chill", "funny", "festive"] = "upbeat"


class VisualAsset(BaseModel):
    scene_no: int
    path: str
    kind: Literal["image", "video"]
    source: str            # elevenlabs | gemini | pixabay | pexels | graphic
    note: str = ""


class ReelResult(BaseModel):
    concept_id: str
    path: str
    version: int
    duration_s: float
    storyboard: Storyboard
    visuals: list[VisualAsset]
    voice_provider: str
    ai_generated: bool = True
    warnings: list[str] = Field(default_factory=list)
    safety_flags: list[str] = Field(default_factory=list)   # final brand-safety check on spoken/shown text
    music_source: str = ""                                  # elevenlabs | library | none
    credits_used: int | None = None                         # ElevenLabs credits this version spent (if known)


# ── ⑤ Self-Review ──────────────────────────────────────────

class ReviewIssue(BaseModel):
    scene_no: int = Field(description="Scene number with the problem; 0 for the hook, 99 for the end card")
    problem: str
    fix: str = Field(description="Plain-English fix")
    action: Literal["replace_visual", "change_on_screen_text", "change_voiceover", "change_hook", "none"] = Field(
        description="What the pipeline should change automatically")
    new_value: str = Field(default="", description="For replace_visual: 2-6 words describing the better shot "
                                                   "(used as stock search words or to steer a new AI clip); for "
                                                   "text changes: the new text (short); else empty")


class ReviewReport(BaseModel):
    hook_lands_in_2s: bool
    product_visible: bool
    captions_readable: bool
    pacing_ok: bool
    brand_tone_match: bool
    third_party_branding_visible: bool = Field(description="True if any other company's logo, label or readable "
                                                           "brand text is visible in any frame")
    restricted_content_visible: bool = Field(default=False, description="True if alcohol, cigarettes/vapes, "
                                             "weapons or gambling are visible in any frame")
    visual_quality: int = Field(description="0-10")
    feels_like_ad: bool = Field(default=False, description="True if the reel plays like a commercial: "
                                "characters explain or praise the product, slogans or benefit claims on screen, "
                                "a moral in the last line")
    issues: list[ReviewIssue]
    pass_: bool = Field(alias="pass", description="Your overall verdict")
    summary: str = Field(default="", description="One sentence for the marketing team")

    model_config = {"populate_by_name": True}
