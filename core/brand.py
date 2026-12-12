"""Load / save the Brand Brain and agent prompts."""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

import config


class TeamMember(BaseModel):
    name: str
    vibe: str


class BrandBrain(BaseModel):
    """Schema for ``brand_brain.json``; every agent reads this."""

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
