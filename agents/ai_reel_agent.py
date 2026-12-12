"""④B AI Reel Producer: storyboard → visuals → voiceover → assembly → MP4.

Every reel carries ``ai_generated = True`` and the disclaimer watermark.
Missing keys or quotas degrade gracefully: visuals fall back to the built-in
graphic scene, the voice falls back to edge-tts and then to silence.
"""
from __future__ import annotations

import json
import time
from typing import Callable

import config
from agents.schemas import ContentConcept, ReelResult, Storyboard, Trend
from core.brand import BrandBrain, load_brand, load_prompt
from core.gemini_client import GeminiClient
from core.logging_setup import get_logger
from tools.products import ensure_product_images, product_image, product_keys
from tools.safety import match_no_go, sanitize_text, soften_speed_claims, strip_invented_offers, wrap_untrusted

log = get_logger(__name__)
Emit = Callable[[str], None]

MIN_SCENES, MAX_SCENES = 4, 6
MIN_SCENE_S, MAX_SCENE_S = 1.5, 3.5
TARGET_TOTAL = (15.0, 25.0)


class StoryboardError(RuntimeError):
    """The storyboard could not be made usable."""


# ── storyboard ─────────────────────────────────────────────

def build_storyboard_prompt(concept: ContentConcept, trend: Trend | None, brand: BrandBrain) -> str:
    data = json.dumps({
        "concept_id": concept.concept_id, "title": sanitize_text(concept.title, 120),
        "pitch": sanitize_text(concept.one_line_pitch, 250), "product_tie_in": sanitize_text(concept.product_tie_in, 200),
        "scene_outline": [sanitize_text(s, 200) for s in concept.scene_outline], "tone": sanitize_text(concept.tone, 60),
        "trend": sanitize_text(trend.name, 100) if trend else "",
    }, ensure_ascii=False)
    keys = ", ".join(product_keys(brand))
    return (f"Brand: {brand.company} — {brand.core_promise}. Voice: {brand.brand_voice}\n"
            f"Available product_image_key values: {keys}\n\n{wrap_untrusted([data], label='concept')}\n\n"
            f"Write the storyboard for concept {concept.concept_id}.")


def clean_storyboard(sb: Storyboard, concept: ContentConcept, brand: BrandBrain) -> tuple[Storyboard, list[str]]:
    """Enforce scene count, durations, product keys, offers and brand safety in code."""
    warnings: list[str] = []
    keys = set(product_keys(brand))

    def no_offers(text: str) -> str:
        out, gone = strip_invented_offers(text, brand.dummy_offers)
        warnings.extend(f"removed invented offer: {g}" for g in gone)
        return soften_speed_claims(out)

    scenes = []
    for s in sb.scenes[:MAX_SCENES]:
        key = s.product_image_key.strip().lower()
        show = bool(s.show_product and key in keys)
        if s.show_product and not show:
            warnings.append(f"scene {s.scene_no}: unknown product key '{s.product_image_key}', product hidden")
        vo, ost = no_offers(s.voiceover_line), no_offers(s.on_screen_text)
        hit = match_no_go(f"{vo} {ost}", brand.no_go_topics)
        if hit:
            raise StoryboardError(f"scene {s.scene_no} touches no-go topic '{hit[0]}'")
        scenes.append(s.model_copy(update={
            "scene_no": len(scenes) + 1, "duration_s": max(MIN_SCENE_S, min(MAX_SCENE_S, s.duration_s)),
            "voiceover_line": vo, "on_screen_text": ost, "show_product": show,
            "product_image_key": key if show else "",
            "stock_keywords": s.stock_keywords.strip() or concept.title,
        }))
    if len(scenes) < MIN_SCENES:
        raise StoryboardError(f"only {len(scenes)} usable scenes (need {MIN_SCENES}+)")
    return sb.model_copy(update={"concept_id": concept.concept_id, "scenes": scenes,
                                 "hook_text": no_offers(sb.hook_text), "end_card_cta": no_offers(sb.end_card_cta)}), warnings


def make_storyboard(concept: ContentConcept, trend: Trend | None, brand: BrandBrain,
                    client: GeminiClient) -> tuple[Storyboard, list[str]]:
    r = client.generate_structured(Storyboard, build_storyboard_prompt(concept, trend, brand),
                                   system=load_prompt("storyboard"), temperature=0.7, cache_namespace="storyboard")
    return clean_storyboard(r.data, concept, brand)


# ── timing ─────────────────────────────────────────────────

def fit_durations(voice_durations: list[float], end_card_s: float) -> list[float]:
    """Scene length = its voice line; stretched evenly if the reel would be under 15 s."""
    durs = [max(MIN_SCENE_S, d) for d in voice_durations]
    short = TARGET_TOTAL[0] - (sum(durs) + end_card_s)
    if short > 0:
        durs = [d + short / len(durs) for d in durs]
    return [round(d, 3) for d in durs]


def next_version(concept_id: str) -> int:
    n = 1
    while (config.REELS_DIR / f"{concept_id}_v{n}.mp4").exists():
        n += 1
    return n


# ── main entry point ───────────────────────────────────────

def produce_reel(concept: ContentConcept, trend: Trend | None = None, brand: BrandBrain | None = None,
                 client: GeminiClient | None = None, emit: Emit | None = None,
                 storyboard: Storyboard | None = None, version: int | None = None) -> ReelResult:
    """Make one AI reel MP4. Raises only if the storyboard or the final render fails."""
    from tools.assembly import END_CARD_S, AssemblyInput, assemble_reel
    from tools.visuals import get_visual
    from tools.voice import synthesize_lines

    brand = brand or load_brand()
    client = client or GeminiClient()
    emit = emit or (lambda m: log.info(m))
    config.ensure_dirs()
    warnings: list[str] = []
    created = ensure_product_images(brand)
    if created:
        warnings.append(f"Using placeholder product images for {len(created)} products "
                        f"(add real photos to {config.PRODUCTS_DIR.name}/<key>.png)")

    t0 = time.perf_counter()
    if storyboard is None:
        emit(f"🎞️ AI Reel Producer: storyboarding '{concept.title}'…")
        storyboard, sb_warn = make_storyboard(concept, trend, brand, client)
        warnings += sb_warn
    emit(f"🎞️ Storyboard: {len(storyboard.scenes)} scenes · hook “{storyboard.hook_text}”")

    emit("🖼️ Visuals: fetching / generating…")
    visuals = {}
    for s in storyboard.scenes:
        v = get_visual(s, brand, client)
        visuals[s.scene_no] = v
        emit(f"   scene {s.scene_no}: {v.source} {v.kind}" + (f"  ({v.note})" if v.note else ""))

    version = version or next_version(concept.concept_id)
    out = config.REELS_DIR / f"{concept.concept_id}_v{version}.mp4"
    emit("🎙️ Voiceover…")
    voice = synthesize_lines([s.voiceover_line for s in storyboard.scenes],
                             config.MEDIA_CACHE_DIR / "voice" / f"{concept.concept_id}_v{version}.wav")
    warnings += voice.warnings
    emit(f"   {voice.provider} voice, {voice.total:.1f}s of narration")

    durations = fit_durations(voice.line_durations, END_CARD_S)
    storyboard = storyboard.model_copy(update={"scenes": [s.model_copy(update={"duration_s": d})
                                                          for s, d in zip(storyboard.scenes, durations)]})
    emit("🎬 Assembly: rendering 1080×1920…")
    total = assemble_reel(AssemblyInput(storyboard=storyboard, visuals=visuals, durations=durations,
                                        voice_path=voice.path if voice.provider != "silent" else None,
                                        offer=concept.offer), brand, out)
    if not TARGET_TOTAL[0] <= total <= TARGET_TOTAL[1] + 1:
        warnings.append(f"reel is {total:.1f}s (target {TARGET_TOTAL[0]:.0f}-{TARGET_TOTAL[1]:.0f}s)")
    emit(f"✅ AI reel ready: {out.name} ({total:.1f}s, {time.perf_counter() - t0:.0f}s to make)")
    for w in warnings:
        log.warning("AI Reel %s: %s", concept.concept_id, w)
    return ReelResult(concept_id=concept.concept_id, path=str(out), version=version, duration_s=round(total, 2),
                      storyboard=storyboard, visuals=list(visuals.values()), voice_provider=voice.provider,
                      warnings=warnings)
