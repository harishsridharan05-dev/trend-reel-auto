"""④B AI Reel Producer: storyboard → visuals → voiceover → music → assembly → MP4.

With ElevenLabs set up, key scenes are generated AI video clips, the voiceover
and background music come from ElevenLabs, and captions use its word timings.
Our own code still assembles the reel, so the watermark, captions, hook text and
end card are always exact.

Every reel carries ``ai_generated = True`` and the disclaimer watermark.
Missing keys, plans or credits degrade gracefully: video falls back to AI
images or stock footage, the voice to Kokoro/edge-tts, music to the library.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import config
from agents.schemas import ContentConcept, ReelResult, ReviewReport, Storyboard, Trend, VisualAsset
from core.brand import BrandBrain, load_brand, load_prompt
from core.gemini_client import GeminiClient
from core.logging_setup import get_logger
from tools.products import ensure_product_images, product_image, product_keys
from tools.safety import brand_flags, match_no_go, sanitize_text, soften_speed_claims, strip_invented_offers, wrap_untrusted

log = get_logger(__name__)
Emit = Callable[[str], None]

MIN_SCENES, MAX_SCENES = 4, 6
MIN_SCENE_S, MAX_SCENE_S = 1.5, 4.0
TARGET_TOTAL = (15.0, 25.0)
MAX_REVIEW_RETRIES = 2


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
    from core.brand import brand_context
    return (f"{brand_context(brand)}\n\n"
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

    scenes, ai_clips = [], 0
    max_clips = max(0, config.MAX_AI_CLIPS_PER_REEL - 1)      # keep one clip for a fix after review
    for s in sb.scenes[:MAX_SCENES]:
        if s.visual_source == "ai_video":
            if not s.video_prompt.strip():
                s = s.model_copy(update={"visual_source": "ai_image" if s.image_prompt.strip() else "stock"})
            elif ai_clips >= max_clips:
                warnings.append(f"scene {s.scene_no}: over the AI clip limit, using stock footage")
                s = s.model_copy(update={"visual_source": "stock"})
            else:
                ai_clips += 1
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
    # style and the story-only fields are set by code, never by the model (a montage is never a "story")
    return sb.model_copy(update={"concept_id": concept.concept_id, "scenes": scenes, "style": "montage",
                                 "story_format": "", "characters": "", "setting": "",
                                 "hook_text": no_offers(sb.hook_text), "end_card_cta": no_offers(sb.end_card_cta)}), warnings


def make_storyboard(concept: ContentConcept, trend: Trend | None, brand: BrandBrain,
                    client: GeminiClient) -> tuple[Storyboard, list[str]]:
    r = client.generate_structured(Storyboard, build_storyboard_prompt(concept, trend, brand),
                                   system=load_prompt("storyboard"), temperature=0.7, cache_namespace="storyboard")
    return clean_storyboard(r.data, concept, brand)


def plan_storyboard(concept: ContentConcept, trend: Trend | None, brand: BrandBrain, client: GeminiClient,
                    emit: Emit | None = None, notes: str = "") -> tuple[Storyboard, list[str]]:
    """Story reel script when ``REEL_STYLE=story`` (default), else / on failure the narrated montage."""
    if config.REEL_STYLE == "story":
        from agents.story_agent import make_story
        try:
            sb, warn = make_story(concept, trend, brand, client, notes)
            if emit:
                emit(f"🎬 Story: {sb.story_format.replace('_', ' ')} · {len(sb.scenes)} shots · "
                     f"hook “{sb.hook_text}”")
                for sc in sb.scenes:
                    emit(f"   shot {sc.scene_no}: “{sc.dialogue}”" if sc.dialogue else f"   shot {sc.scene_no}: (no dialogue)")
            return sb, warn
        except Exception as exc:  # noqa: BLE001 - a broken story must not stop the reel
            from core.errors import friendly_error
            msg = f"story script unavailable ({friendly_error(exc)[:120]}); using a narrated montage"
            if emit:
                emit(f"   ⚠️ {msg}")
            sb, warn = make_storyboard(concept, trend, brand, client)
            return sb, [msg, *warn]
    return make_storyboard(concept, trend, brand, client)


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


def reel_safety_flags(sb: Storyboard, brand: BrandBrain) -> list[str]:
    """Final brand-safety check on everything the reel says or shows as text."""
    texts = {"hook": sb.hook_text, "end card": sb.end_card_cta}
    for sc in sb.scenes:
        texts[f"scene {sc.scene_no} voiceover"] = sc.voiceover_line
        if sc.dialogue:
            texts[f"shot {sc.scene_no} dialogue"] = sc.dialogue
        texts[f"scene {sc.scene_no} text"] = sc.on_screen_text
    return brand_flags(texts, brand)


def end_card_offer(concept: ContentConcept, brand: BrandBrain) -> str:
    """The end card always shows a demo offer: the concept's (already validated) or the first dummy offer."""
    return concept.offer or (brand.dummy_offers[0] if brand.dummy_offers else "")


# ── main entry point ───────────────────────────────────────

def produce_reel(concept: ContentConcept, trend: Trend | None = None, brand: BrandBrain | None = None,
                 client: GeminiClient | None = None, emit: Emit | None = None,
                 storyboard: Storyboard | None = None, version: int | None = None,
                 visuals: dict[int, VisualAsset] | None = None, avoid_media: set[str] | None = None,
                 notes: str = "") -> ReelResult:
    """Make one AI reel MP4. Raises only if the storyboard or the final render fails.

    ``visuals`` lets a retry reuse scenes that were fine; scenes missing from
    it are fetched again (avoiding anything in ``avoid_media``).
    """
    from tools.assembly import END_CARD_S, AssemblyInput, assemble_reel
    from tools.captions import word_timings
    from tools import clip_inbox
    from tools import elevenlabs as el
    from tools.music import pick_track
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
    credits_before = el.credits_left() if el.configured() else None
    if storyboard is None:
        el.ClipBudget.reset(concept.concept_id)
        emit(f"🎞️ AI Reel Producer: storyboarding '{concept.title}'…")
        storyboard, sb_warn = plan_storyboard(concept, trend, brand, client, emit, notes)
        warnings += sb_warn
    if storyboard.style == "story":
        clips, missing, jobs_path = story_clips(concept.concept_id, storyboard, visuals, avoid_media, emit)
        if not missing:
            return render_story(concept, brand, storyboard, clips, warnings, version, emit, t0, credits_before)
        msg = (f"story reel needs {len(missing)} more AI clip(s) (shots {', '.join(map(str, missing))}); "
               f"made a narrated montage instead. Clip list: {jobs_path}")
        emit(f"   📋 {msg}")
        warnings.append(msg)
        storyboard, sb_warn = make_storyboard(concept, trend, brand, client)
        warnings += sb_warn
        visuals = None
    emit(f"🎞️ Storyboard: {len(storyboard.scenes)} scenes · hook “{storyboard.hook_text}”")

    emit("🖼️ Visuals: fetching / generating…")
    visuals = dict(visuals or {})
    for s in storyboard.scenes:
        if s.scene_no in visuals:
            continue
        if s.visual_source == "ai_video" and not clip_inbox.find(concept.concept_id, s, avoid_media) \
                and el.configured() and not el.video_blocked_reason():
            emit(f"   scene {s.scene_no}: generating AI clip… (about 1-2 min)")
        v = get_visual(s, brand, client, avoid=avoid_media, reel_key=concept.concept_id)
        visuals[s.scene_no] = v
        emit(f"   scene {s.scene_no}: {v.source} {v.kind}" + (f"  ({v.note})" if v.note else ""))
    jobs_path, jobs = clip_inbox.export_jobs(concept.concept_id, storyboard)
    missing = [j for j in jobs if visuals.get(j.scene_no) is None or visuals[j.scene_no].source != "elevenlabs"]
    if missing:
        msg = (f"{len(missing)} AI clip(s) not made yet (scenes {', '.join(str(j.scene_no) for j in missing)}); "
               f"stand-in visuals used. Clip list: {jobs_path}")
        emit(f"   📋 {msg}")
        warnings.append(msg)

    version = version or next_version(concept.concept_id)
    out = config.REELS_DIR / f"{concept.concept_id}_v{version}.mp4"
    emit("🎙️ Voiceover…")
    lines = [s.voiceover_line for s in storyboard.scenes]
    voice = synthesize_lines(lines, config.MEDIA_CACHE_DIR / "voice" / f"{concept.concept_id}_v{version}.wav")
    warnings += voice.warnings
    emit(f"   {voice.provider} voice, {voice.total:.1f}s of narration")

    durations = fit_durations(voice.line_durations, END_CARD_S)
    storyboard = storyboard.model_copy(update={"scenes": [s.model_copy(update={"duration_s": d})
                                                          for s, d in zip(storyboard.scenes, durations)]})
    words, cap_method = [], "none"
    if voice.provider != "silent":
        # timings are measured on the voice track; scenes padded beyond their line shift later lines
        offsets = _line_offsets(voice.line_durations, durations)
        if voice.words:
            from tools.captions import Word
            words, cap_method = [Word(t, s, e, i) for t, s, e, i in voice.words], "elevenlabs"
        else:
            words, cap_method = word_timings(lines, voice.line_durations, voice.path)
        words = [w.__class__(w.text, w.start + offsets[w.line], w.end + offsets[w.line], w.line) for w in words]
        emit(f"💬 Captions: {len(words)} words ({cap_method} timings)")
    track, music_source = None, "none"
    if config.ELEVEN_MUSIC and el.configured():
        try:
            track = el.music(storyboard.music_mood, sum(durations) + END_CARD_S, theme=concept.title)
            music_source = "elevenlabs"
            emit(f"🎵 Music: ElevenLabs {storyboard.music_mood} track (ducked under the voice)")
        except Exception as exc:  # noqa: BLE001 - fall back to the music library
            from core.errors import friendly_error
            warnings.append(f"ElevenLabs music unavailable: {friendly_error(exc)[:140]}")
    if track is None:
        track = pick_track(storyboard.music_mood, seed=concept.concept_id)
        if track:
            music_source = "library"
            emit(f"🎵 Music: {track.name} (ducked under the voice)")
    if track is None:
        warnings.append(f"No music in {config.MUSIC_DIR.name}/ (add royalty-free tracks named by mood, "
                        f"e.g. {storyboard.music_mood}_1.mp3); reel has voice only")

    emit("🎬 Assembly: rendering 1080×1920…")
    voice_path = voice.path if voice.provider != "silent" else None
    if voice_path and durations != voice.line_durations:
        voice_path = _respace_voice(voice.path, voice.line_durations, durations)
    total = assemble_reel(AssemblyInput(storyboard=storyboard, visuals=visuals, durations=durations,
                                        voice_path=voice_path, offer=end_card_offer(concept, brand), words=words,
                                        music_path=str(track) if track else None), brand, out)
    if not TARGET_TOTAL[0] <= total <= TARGET_TOTAL[1] + 1:
        warnings.append(f"reel is {total:.1f}s (target {TARGET_TOTAL[0]:.0f}-{TARGET_TOTAL[1]:.0f}s)")
    credits_used = None
    if credits_before is not None:
        after = el.credits_left()
        credits_used = max(0, credits_before - after) if after is not None else None
    spent = f", {credits_used:,} ElevenLabs credits" if credits_used else ""
    emit(f"✅ AI reel ready: {out.name} ({total:.1f}s, {time.perf_counter() - t0:.0f}s to make{spent})")
    for w in warnings:
        log.warning("AI Reel %s: %s", concept.concept_id, w)
    return ReelResult(concept_id=concept.concept_id, path=str(out), version=version, duration_s=round(total, 2),
                      storyboard=storyboard, visuals=[visuals[s.scene_no] for s in storyboard.scenes],
                      voice_provider=voice.provider, warnings=warnings,
                      safety_flags=reel_safety_flags(storyboard, brand), music_source=music_source,
                      credits_used=credits_used)


def _line_offsets(voice_durs: list[float], scene_durs: list[float]) -> list[float]:
    """How far each line's start moves when scenes are longer than their lines."""
    out, shift = [], 0.0
    for v, d in zip(voice_durs, scene_durs):
        out.append(shift)
        shift += d - v
    return out


def _respace_voice(path: str, voice_durs: list[float], scene_durs: list[float]) -> str:
    """Insert silence after each line so every line starts exactly at its scene."""
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(path, dtype="float32")
    parts, pos = [], 0
    for v, d in zip(voice_durs, scene_durs):
        n = int(round(v * sr))
        parts += [audio[pos:pos + n], np.zeros(max(0, int(round((d - v) * sr))), dtype=np.float32)]
        pos += n
    out = path.replace(".wav", "_spaced.wav")
    sf.write(out, np.concatenate(parts), sr)
    return out


# ── self-review loop (⑤) ───────────────────────────────────

@dataclass
class ReviewAttempt:
    version: int
    path: str
    report: ReviewReport | None
    passed: bool
    reasons: list[str]
    result: ReelResult


@dataclass
class ReelOutcome:
    """Final result for one AI-routed concept: an approved-for-review reel, or a fallback."""

    concept_id: str
    passed: bool
    attempts: list[ReviewAttempt] = field(default_factory=list)
    fallback_reason: str = ""

    @property
    def final(self) -> ReviewAttempt | None:
        return self.attempts[-1] if self.attempts else None


def apply_fixes(sb: Storyboard, report: ReviewReport, brand: BrandBrain) -> tuple[Storyboard, set[int], list[str]]:
    """Turn review issues into storyboard edits. Returns (new storyboard, scenes needing new visuals, change log)."""
    scenes = {s.scene_no: s for s in sb.scenes}
    hook, refresh, log_ = sb.hook_text, set(), []

    def safe(text: str) -> str:
        out, _ = strip_invented_offers(sanitize_text(text, 120), brand.dummy_offers)
        return soften_speed_claims(out)

    for issue in report.issues:
        val = issue.new_value.strip()
        if issue.action == "change_hook" and val:
            hook = safe(val)
            log_.append(f"hook → “{hook}”")
            continue
        s = scenes.get(issue.scene_no)
        if s is None or issue.action == "none":
            continue
        if issue.action == "replace_visual":
            kw = sanitize_text(val, 60) or s.stock_keywords
            if s.visual_source == "ai_video":
                # regenerate the clip with the reviewer's direction (falls back to stock past the clip limit)
                hint = sanitize_text(val, 160)
                prompt = f"{s.video_prompt.strip()} {hint}".strip() if hint else s.video_prompt
                scenes[s.scene_no] = s.model_copy(update={"video_prompt": prompt, "stock_keywords": kw})
                log_.append(f"scene {s.scene_no}: new AI clip" + (f" ({hint})" if hint else ""))
            else:
                scenes[s.scene_no] = s.model_copy(update={"visual_source": "stock", "stock_keywords": kw})
                log_.append(f"scene {s.scene_no}: new visual for “{kw}”")
            refresh.add(s.scene_no)
        elif issue.action == "change_on_screen_text" and val:
            scenes[s.scene_no] = s.model_copy(update={"on_screen_text": safe(val)})
            log_.append(f"scene {s.scene_no}: text → “{safe(val)}”")
        elif issue.action == "change_voiceover" and val and sb.style == "story":
            new = safe(val)
            if not match_no_go(new, brand.no_go_topics) and s.dialogue:
                # the line is spoken inside the clip, so the shot must be made again
                prompt = s.video_prompt.replace(f'"{s.dialogue}"', f'"{new}"')
                scenes[s.scene_no] = s.model_copy(update={"dialogue": new, "video_prompt": prompt})
                refresh.add(s.scene_no)
                log_.append(f"shot {s.scene_no}: new line “{new}” (new clip)")
        elif issue.action == "change_voiceover" and val:
            new = safe(val)
            if not match_no_go(new, brand.no_go_topics):
                scenes[s.scene_no] = s.model_copy(update={"voiceover_line": new})
                log_.append(f"scene {s.scene_no}: voiceover → “{new}”")
    return sb.model_copy(update={"hook_text": hook, "scenes": [scenes[s.scene_no] for s in sb.scenes]}), refresh, log_


def review_step(res: ReelResult, reviewer: Callable[[str, Storyboard], ReviewReport], emit: Emit) -> ReviewAttempt:
    """Review one rendered version. A review outage passes the reel on to humans, with a warning."""
    from tools.review import decide

    emit(f"🔍 Self-review: watching {Path(res.path).name}…")
    try:
        report = reviewer(res.path, res.storyboard)
    except Exception as exc:  # noqa: BLE001 - no review must not lose the reel; humans still approve
        from core.errors import friendly_error
        msg = f"self-review unavailable: {friendly_error(exc)}"
        emit(f"   ⚠️ {msg}; sending to human approval without it")
        res.warnings.append(msg)
        return ReviewAttempt(res.version, res.path, None, True, [msg], res)
    passed, reasons = decide(report)
    emit(f"   {'✅ passed' if passed else '❌ failed'} · quality {report.visual_quality}/10 · "
         f"{len(report.issues)} issue(s)" + ("" if passed else f" · {'; '.join(reasons)}"))
    return ReviewAttempt(res.version, res.path, report, passed, reasons, res)


@dataclass
class RetryPlan:
    """What the next render should change: a fixed storyboard, scenes to keep, media to avoid."""

    storyboard: Storyboard
    visuals: dict[int, VisualAsset]
    avoid: set[str]
    changes: list[str]


def plan_retry(attempt: ReviewAttempt, brand: BrandBrain, avoid: set[str] | None = None) -> RetryPlan:
    """Turn a failed review into the inputs for the next render (``changes`` empty → nothing to fix)."""
    res = attempt.result
    sb, refresh, changes = apply_fixes(res.storyboard, attempt.report, brand) if attempt.report else \
        (res.storyboard, set(), [])
    avoid = set(avoid or ()) | {v.path for v in res.visuals if v.scene_no in refresh}
    keep = {v.scene_no: v for v in res.visuals if v.scene_no not in refresh}
    return RetryPlan(sb, keep, avoid, changes)


def fallback_reason(attempts: list[ReviewAttempt]) -> str:
    last = attempts[-1] if attempts else None
    return (f"The AI reel did not pass self-review after {len(attempts)} attempt(s): "
            + "; ".join(last.reasons if last else ["unknown"]))


def produce_with_review(concept: ContentConcept, trend: Trend | None = None, brand: BrandBrain | None = None,
                        client: GeminiClient | None = None, emit: Emit | None = None,
                        max_retries: int = MAX_REVIEW_RETRIES, reviewer=None, notes: str = "") -> ReelOutcome:
    """Produce → review → fix → re-render (≤ ``max_retries`` times). Never raises for review problems.

    The LangGraph pipeline (``graph.py``) runs the same steps as separate nodes.
    """
    from tools.review import review_reel

    brand = brand or load_brand()
    client = client or GeminiClient()
    emit = emit or (lambda m: log.info(m))
    reviewer = reviewer or (lambda path, sb: review_reel(path, sb, client))
    outcome = ReelOutcome(concept_id=concept.concept_id, passed=False)
    sb, visuals, avoid = None, None, set()

    for attempt_no in range(max_retries + 1):
        res = produce_reel(concept, trend, brand, client, emit, storyboard=sb, visuals=visuals, avoid_media=avoid,
                           notes=notes)
        attempt = review_step(res, reviewer, emit)
        outcome.attempts.append(attempt)
        if attempt.passed:
            outcome.passed = True
            return outcome
        if attempt_no == max_retries:
            break
        plan = plan_retry(attempt, brand, avoid)
        if not plan.changes:
            emit("   no automatic fix available")
            break
        for c in plan.changes:
            emit(f"   🔧 {c}")
        sb, visuals, avoid = plan.storyboard, plan.visuals, plan.avoid

    outcome.fallback_reason = fallback_reason(outcome.attempts)
    emit(f"↩️ Falling back to a team shoot: {outcome.fallback_reason}")
    return outcome


# ── story reels: 2-3 connected AI shots with dialogue ──────

def story_clips(concept_id: str, sb: Storyboard, visuals: dict[int, VisualAsset] | None,
                avoid: set[str] | None, emit: Emit) -> tuple[dict[int, VisualAsset], list[int], Path]:
    """Find or generate every shot's clip. Returns (clips, missing shot numbers, job list path).

    Order per shot: clip kept from the last attempt → the AI clip inbox → ElevenLabs API
    (Pro plan; a shot that continues the previous one starts from its last frame).
    """
    from tools import clip_inbox
    from tools import elevenlabs as el

    jobs_path, _ = clip_inbox.export_jobs(concept_id, sb)
    clips = {k: v for k, v in (visuals or {}).items()}
    missing: list[int] = []
    prev: Path | None = None
    for s in sb.scenes:
        if s.scene_no in clips:
            prev = Path(clips[s.scene_no].path)
            continue
        found = clip_inbox.find(concept_id, s, avoid)
        if found is None and el.configured() and not el.video_blocked_reason() and not missing:
            start = clip_inbox.last_frame(prev) if (s.continues_previous and prev) else None
            emit(f"   shot {s.scene_no}: generating AI clip with dialogue… (about 1-2 min)")
            try:
                found = el.video_clip(s.video_prompt, reel_key=concept_id, seconds=s.clip_seconds or None,
                                      start_frame=start, avoid=avoid, audio=True)
            except el.ElevenLabsUnavailable as exc:
                emit(f"   shot {s.scene_no}: {exc}")
        if found is None:
            missing.append(s.scene_no)
            continue
        clips[s.scene_no] = VisualAsset(scene_no=s.scene_no, path=str(found), kind="video", source="elevenlabs",
                                        note="AI story clip")
        emit(f"   shot {s.scene_no}: AI clip ready")
        prev = Path(found)
    return clips, missing, jobs_path


def _clip_audio_track(clips: list[str], durations: list[float], out: Path,
                      offsets: list[float] | None = None) -> str | None:
    """Join the clips' own audio (each from its trim offset) into one WAV, for caption timing."""
    import numpy as np
    import soundfile as sf
    from moviepy import VideoFileClip

    sr, parts = 16_000, []
    for i, (path, dur) in enumerate(zip(clips, durations)):
        v = VideoFileClip(path)
        try:
            n = int(dur * sr)
            skip = int((offsets[i] if offsets else 0.0) * sr)
            if v.audio is None:
                parts.append(np.zeros(n, dtype=np.float32))
                continue
            a = v.audio.to_soundarray(fps=44_100)      # read at the native rate (low rates read badly)
            a = (a.mean(axis=1) if a.ndim == 2 else a).astype(np.float32)
            a = np.interp(np.linspace(0, len(a) - 1, int(len(a) * sr / 44_100)), np.arange(len(a)), a)
            a = a.astype(np.float32)[skip:skip + n]
            parts.append(np.pad(a, (0, max(0, n - len(a)))))
        finally:
            v.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out), np.concatenate(parts), sr)
    return str(out)


def render_story(concept: ContentConcept, brand: BrandBrain, sb: Storyboard, clips: dict[int, VisualAsset],
                 warnings: list[str], version: int | None, emit: Emit, t0: float,
                 credits_before: int | None) -> ReelResult:
    """Assemble a story reel: the clips with their own dialogue, captions, hook, music, end card, watermark."""
    from moviepy import VideoFileClip

    from tools import elevenlabs as el
    from tools.assembly import END_CARD_S, AssemblyInput, assemble_reel
    from tools.captions import story_word_timings
    from tools.music import pick_track

    from tools.speech_trim import Window, clip_window

    durations, offsets = [], []
    last_no = sb.scenes[-1].scene_no
    for s in sb.scenes:
        v = VideoFileClip(clips[s.scene_no].path, audio=False)
        full = round(min(v.duration, float(s.clip_seconds or v.duration)), 3)
        v.close()
        win = (clip_window(clips[s.scene_no].path, s.dialogue, full, s.scene_no == last_no,
                           config.MEDIA_CACHE_DIR / "trim") if config.STORY_TRIM else Window(0.0, full, "full"))
        durations.append(win.duration)
        offsets.append(win.start)
        if win.method != "full":
            emit(f"✂️ Shot {s.scene_no}: kept {win.start:.1f}–{win.end:.1f}s of {full:.0f}s "
                 f"(dead air cut, {win.method})")
    sb = sb.model_copy(update={"scenes": [s.model_copy(update={"duration_s": d}) for s, d in zip(sb.scenes, durations)]})
    version = version or next_version(concept.concept_id)
    out = config.REELS_DIR / f"{concept.concept_id}_v{version}.mp4"

    lines = [s.dialogue for s in sb.scenes]
    audio = _clip_audio_track([clips[s.scene_no].path for s in sb.scenes], durations,
                              config.MEDIA_CACHE_DIR / "voice" / f"{concept.concept_id}_v{version}_dialogue.wav",
                              offsets)
    words, method = story_word_timings(lines, durations, audio)
    emit(f"💬 Captions: {len(words)} words of dialogue ({method} timings)")

    track, music_source = None, "none"
    if not brand.reel_music:
        emit("🎵 Music: none (the team adds a trending audio when posting)")
    elif config.ELEVEN_MUSIC and el.configured():
        try:
            track, music_source = el.music(sb.music_mood, sum(durations) + END_CARD_S, theme=concept.title), "elevenlabs"
        except Exception as exc:  # noqa: BLE001
            from core.errors import friendly_error
            warnings.append(f"ElevenLabs music unavailable: {friendly_error(exc)[:140]}")
    if track is None and brand.reel_music:
        track = pick_track(sb.music_mood, seed=concept.concept_id)
        music_source = "library" if track else "none"
    if track:
        emit(f"🎵 Music: {music_source} {sb.music_mood} track, quiet under the dialogue")

    emit("🎬 Assembly: rendering 1080×1920 story reel…")
    total = assemble_reel(AssemblyInput(storyboard=sb, visuals=clips, durations=durations, voice_path=None,
                                        offer=end_card_offer(concept, brand), words=words,
                                        music_path=str(track) if track else None, native_audio=True,
                                        clip_offsets={s.scene_no: o for s, o in zip(sb.scenes, offsets)}), brand, out)
    credits_used = None
    if credits_before is not None:
        after = el.credits_left()
        credits_used = max(0, credits_before - after) if after is not None else None
    emit(f"✅ Story reel ready: {out.name} ({total:.1f}s, {time.perf_counter() - t0:.0f}s to make)")
    return ReelResult(concept_id=concept.concept_id, path=str(out), version=version, duration_s=round(total, 2),
                      storyboard=sb, visuals=[clips[s.scene_no] for s in sb.scenes], voice_provider="ai video dialogue",
                      warnings=warnings, safety_flags=reel_safety_flags(sb, brand), music_source=music_source,
                      credits_used=credits_used)
