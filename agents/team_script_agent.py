"""④A Team Script Writer: shoot-ready call sheets and branded PDFs for the office team.

Two batched calls for all team concepts: Flash writes the call sheets,
Flash-Lite writes the posting copy (caption, hashtags, CTA, time, audio).
Code then enforces the roster, offers, hashtag hygiene and brand safety.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

import config
from agents.schemas import (CallSheet, CallSheetBatch, CastMember, ContentConcept, SocialCopy, SocialCopyBatch,
                            TeamScript, Trend, Verdict)
from core.brand import BrandBrain, load_brand, load_prompt
from core.gemini_client import GeminiClient
from core.logging_setup import get_logger
from tools.safety import match_no_go, sanitize_text, strip_invented_offers, wrap_untrusted

log = get_logger(__name__)
Emit = Callable[[str], None]

AUDIO_RULE = "Pick royalty-free audio from Instagram's in-app Business audio library (Meta Sound Collection); " \
             "no copyrighted or film songs."
MAX_HASHTAGS = 10


@dataclass
class TeamJob:
    """One concept routed to the team (or falling back from the AI route)."""

    concept: ContentConcept
    verdict: Verdict | None = None
    trend: Trend | None = None
    fallback_reason: str = ""


@dataclass
class TeamResult:
    scripts: list[TeamScript] = field(default_factory=list)
    pdfs: dict[str, str] = field(default_factory=dict)       # concept_id → pdf path
    failed: list[str] = field(default_factory=list)


# ── prompt building ────────────────────────────────────────

def _jobs_block(jobs: list[TeamJob]) -> str:
    lines = []
    for j in jobs:
        c = j.concept
        lines.append(json.dumps({
            "concept_id": c.concept_id, "title": sanitize_text(c.title, 120),
            "pitch": sanitize_text(c.one_line_pitch, 250), "product_tie_in": sanitize_text(c.product_tie_in, 200),
            "scene_outline": [sanitize_text(s, 200) for s in c.scene_outline], "tone": sanitize_text(c.tone, 60),
            "target_emotion": sanitize_text(c.target_emotion, 60),
            "trend": sanitize_text(j.trend.name, 100) if j.trend else "",
            "trend_format": sanitize_text(j.trend.format_or_mechanic, 200) if j.trend else "",
            "urgency_hours": j.trend.urgency_hours if j.trend else None,
        }, ensure_ascii=False))
    return wrap_untrusted(lines, label="concepts for the team")


def _brand_block(brand: BrandBrain) -> str:
    return json.dumps({"company": brand.company, "brand_voice": brand.brand_voice, "products": brand.products,
                       "target_audience": brand.target_audience,
                       "team_roster": [m.model_dump() for m in brand.team_roster]}, ensure_ascii=False, indent=1)


# ── post-processing (enforced in code) ─────────────────────

def fix_cast(cast: list[CastMember], brand: BrandBrain) -> list[CastMember]:
    """Keep only roster members (canonical spelling); never return an empty cast."""
    roster = {m.name.lower(): m for m in brand.team_roster}
    out, seen = [], set()
    for m in cast:
        hit = roster.get(m.name.strip().lower())
        if hit and hit.name not in seen:
            out.append(m.model_copy(update={"name": hit.name}))
            seen.add(hit.name)
        elif not hit:
            log.warning("Team Script: dropped cast member not on the roster: %s", m.name)
    if not out and brand.team_roster:
        first = brand.team_roster[0]
        out = [CastMember(name=first.name, role="lead", why=first.vibe)]
    return out


def clean_hashtags(tags: list[str], brand: BrandBrain) -> list[str]:
    out: list[str] = []
    for t in tags:
        tag = "#" + re.sub(r"[^\w]", "", t.lstrip("#"), flags=re.UNICODE)
        if len(tag) < 3 or tag.lower() in (x.lower() for x in out):
            continue
        if match_no_go(tag.lstrip("#"), brand.no_go_topics):
            continue
        out.append(tag)
    return out[:MAX_HASHTAGS]


def assemble(job: TeamJob, sheet: CallSheet, copy: SocialCopy | None, brand: BrandBrain) -> TeamScript:
    """Merge LLM outputs into a TeamScript and apply every code-level rule."""
    offers = brand.dummy_offers

    def clean(text: str) -> str:
        out, gone = strip_invented_offers(text, offers)
        for g in gone:
            log.warning("Team Script %s: removed invented offer: %s", job.concept.concept_id, g[:100])
        return out

    shots = [s.model_copy(update={"dialogue_or_text": clean(s.dialogue_or_text) or "-", "action": clean(s.action)})
             for s in sheet.shot_list]
    hook = sheet.hook.model_copy(update={"first_2s": clean(sheet.hook.first_2s),
                                         "on_screen_text": clean(sheet.hook.on_screen_text)})
    audio = (copy.audio_suggestion if copy else "").strip()
    if "royalty" not in audio.lower() and "sound collection" not in audio.lower():
        audio = f"{audio} — {AUDIO_RULE}" if audio else AUDIO_RULE
    script = TeamScript(
        concept_id=job.concept.concept_id, trend_id=job.concept.trend_id, title=job.concept.title,
        one_line_pitch=job.concept.one_line_pitch, duration_s=max(15, min(30, sheet.duration_s)),
        hook=hook, shot_list=shots, cast=fix_cast(sheet.cast, brand), location_in_office=sheet.location_in_office,
        props=[p for p in sheet.props if p.strip()], audio_suggestion=audio,
        caption=clean(copy.caption) if copy else "", hashtags=clean_hashtags(copy.hashtags if copy else [], brand),
        cta=clean(copy.cta) if copy else "", offer=job.concept.offer,
        best_post_time=copy.best_post_time if copy else "", dont_do=sheet.dont_do,
        ai_alternative=(job.verdict.ai_adaptation_tip if job.verdict else ""),
        fallback_reason=job.fallback_reason,
    )
    return script.model_copy(update={"safety_flags": safety_flags(script, brand)})


def safety_flags(script: TeamScript, brand: BrandBrain) -> list[str]:
    """Brand-safety keyword check over everything that will be said or posted."""
    texts = {"caption": script.caption, "cta": script.cta, "hook": script.hook.on_screen_text,
             **{f"shot {i}": s.dialogue_or_text for i, s in enumerate(script.shot_list, start=1)}}
    flags = []
    for where, text in texts.items():
        hit = match_no_go(text, brand.no_go_topics)
        if hit:
            flags.append(f"{where}: touches '{hit[0]}' (keyword '{hit[1]}')")
    return flags


# ── main entry point ───────────────────────────────────────

def write_team_scripts(jobs: list[TeamJob], brand: BrandBrain | None = None, client: GeminiClient | None = None,
                       emit: Emit | None = None, make_pdf: bool = True) -> TeamResult:
    """Write call sheets (+ PDFs) for every job. Two Gemini calls in total."""
    brand = brand or load_brand()
    client = client or GeminiClient()
    emit = emit or (lambda m: log.info(m))
    res = TeamResult()
    if not jobs:
        return res

    emit(f"🎬 Team Script Writer: writing {len(jobs)} call sheet(s)…")
    block = _jobs_block(jobs)
    sheets = client.generate_structured(
        CallSheetBatch, f"Brand:\n{_brand_block(brand)}\n\n{block}\n\nWrite {len(jobs)} call sheets.",
        system=load_prompt("team_script"), temperature=0.7, cache_namespace="team_script").data
    try:
        copies = client.generate_structured(
            SocialCopyBatch, f"Brand voice: {brand.brand_voice}\nAudience: {brand.target_audience}\n\n{block}",
            system=load_prompt("social_copy"), model=config.MODEL_CHEAP, temperature=0.8,
            cache_namespace="social_copy").data
        copy_map = {c.concept_id: c for c in copies.items}
    except Exception as exc:  # noqa: BLE001 - copy is nice-to-have; the brief still works
        log.warning("Team Script: caption/hashtag step failed, continuing without it: %s", str(exc)[:150])
        copy_map = {}

    sheet_map = {s.concept_id: s for s in sheets.call_sheets}
    for job in jobs:
        cid = job.concept.concept_id
        if cid not in sheet_map:
            log.warning("Team Script: no call sheet returned for %s", cid)
            res.failed.append(cid)
            continue
        script = assemble(job, sheet_map[cid], copy_map.get(cid), brand)
        res.scripts.append(script)
        if make_pdf:
            try:
                from tools.pdf import render_call_sheet
                res.pdfs[cid] = str(render_call_sheet(script, brand, trend=job.trend))
            except Exception as exc:  # noqa: BLE001 - JSON brief is still saved
                log.warning("Team Script: PDF for %s failed: %s", cid, str(exc)[:150])
        for f in script.safety_flags:
            log.warning("Team Script %s safety flag: %s", cid, f)
    emit(f"🎬 Team Script Writer: {len(res.scripts)} call sheet(s) ready"
         + (f", {len(res.pdfs)} PDF(s)" if make_pdf else ""))
    return res
