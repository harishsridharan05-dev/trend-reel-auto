"""④B Story reels: one mini-story per trend, told in 2-3 connected AI shots where characters speak.

Gemini writes a ``StoryScript`` (format, characters, setting, shots with dialogue).
Code turns it into a ``Storyboard`` with ``style="story"``: one ``ai_video`` scene per
shot whose ``video_prompt`` repeats the exact character and setting descriptions
(continuity) and contains the spoken line (the video model voices it). Everything
downstream (review, fixes, database, UI) works on that Storyboard unchanged.
"""
from __future__ import annotations

import json

import config
from agents.schemas import ContentConcept, Scene, Storyboard, StoryScript, Trend
from core.brand import BrandBrain, load_prompt
from core.gemini_client import GeminiClient
from tools.products import product_keys
from tools.safety import match_no_go, sanitize_text, soften_speed_claims, strip_invented_offers, wrap_untrusted

MIN_SHOTS = 2
MAX_DIALOGUE_WORDS = 17


class StoryError(RuntimeError):
    """The story script could not be made usable."""


def story_system_prompt() -> str:
    """The writer-director's task and rules, plus the shared AI reel playbook (the craft knowledge)."""
    return load_prompt("story_script") + "\n\n" + load_prompt("reel_playbook")


def judge_notes(verdict) -> str:
    """The Feasibility Judge's warning for this concept, for the story writer (empty if none)."""
    if verdict is None:
        return ""
    parts = [f"Avoid: {verdict.blocking_issue}" if getattr(verdict, "blocking_issue", "") else "",
             f"Tip: {verdict.ai_adaptation_tip}" if getattr(verdict, "ai_adaptation_tip", "") else ""]
    return " ".join(p for p in parts if p)


def build_story_prompt(concept: ContentConcept, trend: Trend | None, brand: BrandBrain, notes: str = "") -> str:
    data = json.dumps({
        "concept_id": concept.concept_id, "title": sanitize_text(concept.title, 120),
        "pitch": sanitize_text(concept.one_line_pitch, 250),
        "product_tie_in": sanitize_text(concept.product_tie_in, 200),
        "scene_outline": [sanitize_text(s, 200) for s in concept.scene_outline],
        "tone": sanitize_text(concept.tone, 60), "target_emotion": sanitize_text(concept.target_emotion, 60),
        "trend": sanitize_text(trend.name, 100) if trend else "",
        "trend_description": sanitize_text(trend.description, 300) if trend else "",
        "trend_format": sanitize_text(trend.format_or_mechanic, 200) if trend else "",
        "trend_recognisable_hook": sanitize_text(trend.recognisable_hook, 200) if trend else "",
        "trend_evidence": [sanitize_text(e, 140) for e in trend.evidence[:3]] if trend else [],
        "trend_element": sanitize_text(concept.trend_element, 250),
    }, ensure_ascii=False)
    from core.brand import brand_context
    return (f"{brand_context(brand)}\n\n"
            f"Available product_image_key values: {', '.join(product_keys(brand))}\n"
            f"Shots: {MIN_SHOTS}-{config.MAX_STORY_SHOTS}, each about {config.STORY_SHOT_SECONDS} seconds.\n"
            + (f"Production note from the AI feasibility judge (follow it): {sanitize_text(notes, 400)}\n" if notes else "")
            + "\n"
            f"{wrap_untrusted([data], label='concept')}\n\nWrite the story reel for concept {concept.concept_id}.")


def _trim_words(text: str, n: int) -> str:
    words = text.split()
    return text if len(words) <= n else " ".join(words[:n]).rstrip(",;") + "…"


def shot_prompt(script_characters: str, setting: str, style: str, location: str, action: str,
                speaker: str, dialogue: str, delivery: str = "", sound: str = "",
                continues: bool = False, last: bool = False) -> str:
    """The full video prompt for one shot.

    Repeats the character and setting text (continuity), says how the line is delivered and what the
    scene sounds like, and pins the timing so the clip has no dead air: the line starts at the first
    frame and ends by about second 6, followed by a short reaction.
    """
    parts = [f"{style.strip().rstrip('.')}." if style.strip() else "",
             f"Characters: {script_characters.strip()}",
             f"Setting: {setting.strip()}" + (f" Location in this shot: {location.strip()}." if location.strip() else ""),
             ("Continues directly from the previous shot: same people, clothes, positions and light at the first "
              "frame. " if continues else "") + f"Action: {action.strip()}"]
    if dialogue.strip():
        who = speaker.strip() or "The character"
        how = f", {delivery.strip().rstrip('.')}," if delivery.strip() else ""
        parts.append(f'{who} says{how} in natural Indian English: "{dialogue.strip()}"')
        parts.append(f"Timing: the shot opens mid-moment and {who} starts speaking within the first half second, "
                     "with no pause before the line; the line is finished by about second "
                     f"{max(3, round(config.STORY_SHOT_SECONDS * 0.8))}, then "
                     + ("a big, clear reaction to end the reel." if last else "a brief natural reaction."))
        parts.append(f"Sound: lip-synced dialogue{'; ' + sound.strip().rstrip('.') if sound.strip() else ' and natural room sound'}"
                     ". No background music, no subtitles.")
    else:
        parts.append(f"Sound: {sound.strip().rstrip('.') if sound.strip() else 'natural ambient sound'}; "
                     "no dialogue, no background music.")
    return "\n".join(p for p in parts if p)


def clean_story(script: StoryScript, concept: ContentConcept, brand: BrandBrain) -> tuple[Storyboard, list[str]]:
    """Enforce shot count, safety, offers and speed claims in code; convert to a story Storyboard."""
    warnings: list[str] = []
    keys = set(product_keys(brand))

    def safe(text: str, limit: int = 200) -> str:
        out, gone = strip_invented_offers(sanitize_text(text, limit), brand.dummy_offers)
        warnings.extend(f"removed invented offer: {g}" for g in gone)
        return soften_speed_claims(out)

    characters, setting = safe(script.characters, 600), safe(script.setting, 400)
    style = sanitize_text(script.style, 200) or "realistic smartphone footage, natural light"
    scenes: list[Scene] = []
    for sh in script.shots[:config.MAX_STORY_SHOTS]:
        dialogue = _trim_words(safe(sh.dialogue, 200), MAX_DIALOGUE_WORDS)
        action, ost = safe(sh.action, 500), safe(sh.on_screen_text, 60)
        hit = match_no_go(f"{dialogue} {action} {ost}", brand.no_go_topics)
        if hit:
            raise StoryError(f"shot {sh.shot_no} touches no-go topic '{hit[0]}'")
        key = sh.product_image_key.strip().lower()
        show = bool(sh.show_product and key in keys)
        n = len(scenes) + 1
        is_last = sh is script.shots[:config.MAX_STORY_SHOTS][-1]
        prompt = shot_prompt(characters, setting, style, safe(sh.location, 120), action, sh.speaker, dialogue,
                             delivery=sanitize_text(sh.delivery, 80), sound=sanitize_text(sh.sound, 120),
                             continues=bool(sh.continues_previous and n > 1), last=is_last)
        scenes.append(Scene(
            scene_no=n, duration_s=float(config.STORY_SHOT_SECONDS), visual_source="ai_video",
            video_prompt=prompt, image_prompt=f"{style}. {characters}. {setting}. {action}"[:600],
            stock_keywords=sanitize_text(concept.title, 60), voiceover_line="", on_screen_text=ost,
            camera_motion="zoom_in", show_product=show, product_image_key=key if show else "",
            dialogue=dialogue, continues_previous=bool(sh.continues_previous and n > 1),
            clip_seconds=config.STORY_SHOT_SECONDS))
    if len(scenes) < MIN_SHOTS:
        raise StoryError(f"only {len(scenes)} usable shots (need {MIN_SHOTS}+)")
    sb = Storyboard(concept_id=concept.concept_id, hook_text=safe(script.hook_text, 80), scenes=scenes,
                    end_card_cta=safe(script.end_card_cta, 80), music_mood=script.music_mood, style="story",
                    story_format=script.format, characters=characters, setting=setting)
    return sb, warnings


def make_story(concept: ContentConcept, trend: Trend | None, brand: BrandBrain,
               client: GeminiClient, notes: str = "") -> tuple[Storyboard, list[str]]:
    """Write the story script. If code rejects it (e.g. a blocked word), the writer gets one rewrite."""
    prompt = build_story_prompt(concept, trend, brand, notes)
    r = client.generate_structured(StoryScript, prompt, system=story_system_prompt(), temperature=0.8,
                                   cache_namespace="story")
    try:
        return clean_story(r.data, concept, brand)
    except StoryError as exc:
        retry = (f"{prompt}\n\nYour previous script was rejected by the brand-safety check: {exc}. "
                 "Rewrite it with the same story, avoiding that topic and any word that suggests it "
                 "(for example death, dying, killing, disaster), even as a joke.")
        r = client.generate_structured(StoryScript, retry, system=story_system_prompt(), temperature=0.8,
                                       cache_namespace="story-rewrite")
        sb, warnings = clean_story(r.data, concept, brand)
        return sb, [f"story rewritten once ({exc})", *warnings]
