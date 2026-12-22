"""⑤ Self-Review: upload the MP4 to Gemini (Files API) and get a structured critique.

The final pass/fail is decided in code from the report, not only the model's
own ``pass`` flag: a reel passes only if the model passes it AND visual quality
is at least ``MIN_QUALITY`` AND no third-party branding is visible.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from agents.schemas import ReviewReport, Storyboard
from core import db
from core.brand import load_prompt
from core.gemini_client import safety_settings, CacheMiss, GeminiClient
from core.logging_setup import get_logger
from core.retry import with_retry
from tools.safety import sanitize_text, wrap_untrusted

log = get_logger(__name__)
MIN_QUALITY = 6
UPLOAD_TIMEOUT_S = 120


def storyboard_block(sb: Storyboard) -> str:
    t, lines = 0.0, [f"style: {sb.style}" + (f" ({sb.story_format}); characters: {sanitize_text(sb.characters, 300)}"
                                              if sb.style == "story" else ""),
                     f"hook (0.0-2.0s): {sanitize_text(sb.hook_text, 80)}"]
    for s in sb.scenes:
        lines.append(json.dumps({"scene_no": s.scene_no, "time": f"{t:.1f}-{t + s.duration_s:.1f}s",
                                 "visual": sanitize_text(s.image_prompt or s.stock_keywords, 160),
                                 "voiceover": sanitize_text(s.voiceover_line, 120),
                                 "dialogue": sanitize_text(s.dialogue, 120) or None,
                                 "on_screen_text": sanitize_text(s.on_screen_text, 60),
                                 "product": s.product_image_key or None}, ensure_ascii=False))
        t += s.duration_s
    lines.append(f"end card (scene 99, {t:.1f}s-end): {sanitize_text(sb.end_card_cta, 60)}")
    return wrap_untrusted(lines, label="storyboard")


def decide(report: ReviewReport) -> tuple[bool, list[str]]:
    """Code-level pass rule. Returns (passed, reasons for failing)."""
    reasons = []
    if not report.pass_:
        reasons.append("reviewer did not pass it")
    if report.visual_quality < MIN_QUALITY:
        reasons.append(f"visual quality {report.visual_quality}/10 (need {MIN_QUALITY})")
    if report.third_party_branding_visible:
        reasons.append("another company's branding is visible")
    if report.restricted_content_visible:
        reasons.append("alcohol, tobacco, weapons or gambling is visible")
    if report.feels_like_ad:
        reasons.append("it plays like an ad, not a story")
    for flag, label in (("hook_lands_in_2s", "hook"), ("captions_readable", "captions"),
                        ("product_visible", "product")):
        if not getattr(report, flag):
            reasons.append(f"{label} check failed")
    return not reasons, reasons


def _upload(client: GeminiClient, path: Path):
    f = with_retry(lambda: client.sdk.files.upload(file=str(path)), what="Gemini file upload", max_attempts=3)
    deadline = time.time() + UPLOAD_TIMEOUT_S
    while getattr(f.state, "name", str(f.state)) == "PROCESSING":
        if time.time() > deadline:
            raise TimeoutError("Gemini took too long to process the video")
        time.sleep(2)
        f = client.sdk.files.get(name=f.name)
    if getattr(f.state, "name", str(f.state)) == "FAILED":
        raise RuntimeError("Gemini could not process the video file")
    return f


def review_reel(path: str | Path, storyboard: Storyboard, client: GeminiClient | None = None,
                model: str | None = None) -> ReviewReport:
    """Upload the reel, ask for a ReviewReport, cache it by the video's hash."""
    import config
    from google.genai import types

    client = client or GeminiClient()
    path = Path(path)
    model = model or config.MODEL_REASONING
    digest = hashlib.sha256(path.read_bytes()).hexdigest()[:24]
    # the prompt is part of the key: changing the review rules re-reviews instead of reusing old verdicts
    from core.brand import load_brand
    brand = load_brand()
    rules = "\n".join(f"- {r}" for r in [*brand.brand_rules, f"Never name: {', '.join(brand.competitors)}"]
                       if r and not r.endswith(": "))
    brand_note = (f"Brand: {brand.company} ({brand.category}). Voice: {brand.brand_voice}\n"
                  f"Brand rules the reel must follow:\n{rules}")
    key = db.cache_key("review", {"video": digest, "model": model, "rules": load_prompt("self_review"),
                                  "brand": brand_note})
    cached = db.cache_get(key, same_day_only=not client.demo_cache)
    if cached is not None:
        return ReviewReport.model_validate(cached)
    if client.demo_cache:
        raise CacheMiss("Demo Cache Mode: no saved review for this video.")

    uploaded = _upload(client, path)
    try:
        prompt = f"{brand_note}\n\n{storyboard_block(storyboard)}\n\nReview the attached reel."
        cfg = types.GenerateContentConfig(system_instruction=load_prompt("self_review"), temperature=0.2,
                                          response_mime_type="application/json", response_schema=ReviewReport,
                                          safety_settings=safety_settings())
        resp = with_retry(lambda: client.sdk.models.generate_content(model=model, contents=[uploaded, prompt],
                                                                    config=cfg), what="Gemini self-review")
        report = resp.parsed if isinstance(resp.parsed, ReviewReport) else ReviewReport.model_validate_json(resp.text)
    finally:
        try:
            client.sdk.files.delete(name=uploaded.name)
        except Exception:  # noqa: BLE001 - files expire on their own after 48 h
            pass
    db.cache_put(key, report.model_dump(mode="json", by_alias=True))
    log.info("Self-review %s: pass=%s quality=%s issues=%d", path.name, report.pass_, report.visual_quality,
             len(report.issues))
    return report
