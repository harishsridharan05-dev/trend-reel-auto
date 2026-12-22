"""Load / save the Brand Brain and agent prompts."""
from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, Field

import config


class TeamMember(BaseModel):
    name: str
    vibe: str


class BrandBrain(BaseModel):
    """Schema for a brand profile (``brands/<name>.json``); every agent reads this."""

    demo_mode: bool = True
    disclaimer: str
    company: str
    category: str
    core_promise: str
    products: list[str]
    usp: list[str]
    target_audience: str
    brand_voice: str
    brand_colors: list[str]
    dummy_offers: list[str] = Field(default_factory=list)
    team_roster: list[TeamMember] = Field(default_factory=list)
    no_go_topics: list[str] = Field(default_factory=list)
    posting_platforms: list[str] = Field(default_factory=list)
    consented_voices: list[str] = Field(default_factory=list)
    # Brand knowledge every agent receives (see brand_context below)
    about: str = ""                                   # who the company is, what it sells, to whom
    key_facts: list[str] = Field(default_factory=list)          # the only facts / statistics content may state
    brand_rules: list[str] = Field(default_factory=list)        # brand-specific dos and don'ts
    content_pillars: list[str] = Field(default_factory=list)    # themes the brand posts about
    story_ideas: list[str] = Field(default_factory=list)        # example everyday problems the brand solves
    trend_search_terms: list[str] = Field(default_factory=list) # extra YouTube / Google News searches
    trend_communities: list[str] = Field(default_factory=list)  # extra subreddits
    trend_hashtags: list[str] = Field(default_factory=list, description="Instagram hashtags to scan for this brand's audience")
    competitors: list[str] = Field(default_factory=list)        # never named in content
    product_photo_style: str = "cutout"               # cutout (background removed) | card (rounded photo)
    content_strategy: list[str] = Field(default_factory=list)  # who the reels are for, goals, tone mix
    reel_language: str = "Natural Indian English; light Hinglish is fine"
    reel_music: bool = True        # False: export voices + scene sound only (the team adds trending audio)
    website: str = ""
    social_handles: list[str] = Field(default_factory=list)


def brand_context(brand: BrandBrain) -> str:
    """Everything an agent needs to know about the brand, as one block for its prompt."""
    def bullets(items: list[str]) -> str:
        return "\n".join(f"- {x}" for x in items) if items else "- (none)"

    parts = [f"# Brand profile: {brand.company}",
             f"Category: {brand.category}",
             f"Core promise: {brand.core_promise}"]
    if brand.about:
        parts.append(f"About: {brand.about}")
    parts += [f"Products / offerings:\n{bullets(brand.products)}",
              f"Why customers choose it:\n{bullets(brand.usp)}",
              f"Audience: {brand.target_audience}",
              f"Brand voice: {brand.brand_voice}",
              f"Language for all dialogue, voiceover and on-screen text: {brand.reel_language}",
              f"Platforms: {', '.join(brand.posting_platforms)}"]
    if brand.key_facts:
        parts.append(f"Key facts (the only facts and statistics content may state, worded as given):\n"
                     f"{bullets(brand.key_facts)}")
    if brand.brand_rules:
        parts.append(f"Brand rules (always follow):\n{bullets(brand.brand_rules)}")
    if brand.content_strategy:
        parts.append(f"Content strategy (follow it):\n{bullets(brand.content_strategy)}")
    if brand.content_pillars:
        parts.append(f"Content pillars:\n{bullets(brand.content_pillars)}")
    if brand.story_ideas:
        parts.append(f"Example situations the brand solves (inspiration, not a list to copy):\n"
                     f"{bullets(brand.story_ideas)}")
    parts.append(f"Approved offers / calls to action (use only these, copied exactly):\n{bullets(brand.dummy_offers)}")
    parts.append(f"No-go topics: {', '.join(brand.no_go_topics)}")
    if brand.competitors:
        parts.append(f"Never name these competitors: {', '.join(brand.competitors)}")
    if brand.website or brand.social_handles:
        tag = re.sub(r"[^a-z0-9]", "", brand.company.lower())
        parts.append("Official links (spell them exactly; brand hashtag #" + tag + "): "
                     + ", ".join([brand.website, *brand.social_handles]).strip(", "))
    return "\n\n".join(parts)


def load_brand() -> BrandBrain:
    return BrandBrain.model_validate_json(config.BRAND_BRAIN_PATH.read_text(encoding="utf-8"))


def save_brand(brand: BrandBrain | dict[str, Any]) -> None:
    model = brand if isinstance(brand, BrandBrain) else BrandBrain.model_validate(brand)
    config.BRAND_BRAIN_PATH.write_text(
        json.dumps(model.model_dump(exclude_defaults=False), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def load_prompt(name: str) -> str:
    """Read ``prompts/{name}.md``."""
    return (config.PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")
