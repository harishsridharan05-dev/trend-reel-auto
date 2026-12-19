"""ElevenLabs integration: voice with word timings, AI video clips, plan refusals and fallbacks.

All HTTP is faked: no test spends real credits.
"""
from __future__ import annotations

import base64
import subprocess

import numpy as np
import pytest

import config
from agents.ai_reel_agent import apply_fixes, clean_storyboard
from agents.schemas import ContentConcept, ReviewIssue, ReviewReport, Scene, Storyboard
from core import db
from core.brand import load_brand
from tools import elevenlabs as el


@pytest.fixture
def eleven(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "ELEVENLABS_API_KEY", "sk_test")
    monkeypatch.setattr(config, "MEDIA_CACHE_DIR", tmp_path)
    el.ClipBudget.reset()
    db.init_db()
    calls = []
    yield calls
    el.ClipBudget.reset()


def _scene(n, **kw):
    base = dict(scene_no=n, duration_s=3, visual_source="ai_video", video_prompt=f"shot {n}", image_prompt="",
                stock_keywords="kitchen", voiceover_line=f"Line {n}", on_screen_text="", camera_motion="zoom_in",
                show_product=False)
    return Scene(**{**base, **kw})


def _concept():
    return ContentConcept(concept_id="c09", trend_id="t1", title="Rain pakoras", one_line_pitch="p",
                          product_tie_in="snacks", scene_outline=["a"], tone="fun", target_emotion="joy")


def test_words_from_alignment_groups_characters():
    al = {"characters": list("Hi you"), "character_start_times_seconds": [0, .1, .2, .3, .4, .5],
          "character_end_times_seconds": [.1, .2, .3, .4, .5, .6]}
    words = el.words_from_alignment(al)
    assert [(w.text, w.start, w.end) for w in words] == [("Hi", 0.0, 0.2), ("you", 0.3, 0.6)]


def test_video_clip_polls_downloads_and_caches(eleven, monkeypatch):
    calls = eleven
    def fake_request(method, path, **kw):
        calls.append((method, path, kw.get("json_body")))
        if method == "POST":
            return {"id": "gen1", "status": "pending"}
        return {"id": "gen1", "status": "completed" if len(calls) > 2 else "generating", "content_url": "https://x/c.mp4"}
    monkeypatch.setattr(el, "_request", fake_request)
    monkeypatch.setattr(el, "_download", lambda url, dest: (dest.parent.mkdir(parents=True, exist_ok=True),
                                                            dest.write_bytes(b"mp4"), dest)[2])
    p = el.video_clip("mango on a counter", reel_key="c09", sleep=lambda s: None)
    body = calls[0][2]
    assert p.exists() and body["aspect_ratio"] == "9:16" and body["generate_audio"] is False
    assert "No on-screen text" in body["prompt"] and body["duration_secs"] == config.ELEVEN_CLIP_SECONDS
    n = len(calls)
    assert el.video_clip("mango on a counter", reel_key="c09") == p and len(calls) == n     # cached: no new call
    assert el.video_clip("mango on a counter", reel_key="c09", avoid={str(p)}, sleep=lambda s: None) != p


def test_plan_refusal_is_remembered_and_falls_back(eleven, monkeypatch):
    from tools import visuals
    hits = []
    def refuse(method, path, **kw):
        hits.append(path)
        raise el.ElevenLabsUnavailable("your ElevenLabs plan doesn't include this through the API")
    monkeypatch.setattr(el, "_request", refuse)
    monkeypatch.setattr(config, "PIXABAY_API_KEY", None)
    monkeypatch.setattr(config, "PEXELS_API_KEY", None)
    a = visuals.get_visual(_scene(1), load_brand(), client=None, providers=["elevenlabs", "graphic"], reel_key="c09")
    assert a.source == "graphic" and "plan" in a.note
    assert el.video_blocked_reason()
    visuals.get_visual(_scene(2), load_brand(), client=None, providers=["elevenlabs", "graphic"], reel_key="c09")
    assert len(hits) == 1          # second scene didn't ask again


def test_stock_scenes_never_spend_video_credits(eleven, monkeypatch):
    from tools import visuals
    monkeypatch.setattr(el, "_request", lambda *a, **k: pytest.fail("ElevenLabs called for a stock scene"))
    monkeypatch.setattr(config, "PIXABAY_API_KEY", None)
    a = visuals.get_visual(_scene(1, visual_source="stock"), load_brand(), client=None,
                           providers=["elevenlabs", "graphic"])
    assert a.source == "graphic"


def test_clip_budget_caps_generations(eleven, monkeypatch):
    monkeypatch.setattr(config, "MAX_AI_CLIPS_PER_REEL", 2)
    el.ClipBudget.take("r"); el.ClipBudget.take("r")
    with pytest.raises(el.ElevenLabsUnavailable):
        el.ClipBudget.take("r")


def test_storyboard_caps_ai_video_scenes(monkeypatch):
    monkeypatch.setattr(config, "MAX_AI_CLIPS_PER_REEL", 3)          # 2 in the storyboard, 1 kept for a fix
    sb = Storyboard(concept_id="x", hook_text="POV: it's raining", end_card_cta="Order now",
                    scenes=[_scene(i) for i in range(1, 6)] + [_scene(6, video_prompt="")])
    out, warnings = clean_storyboard(sb, _concept(), load_brand())
    assert [s.visual_source for s in out.scenes] == ["ai_video", "ai_video", "stock", "stock", "stock", "stock"]
    assert any("clip limit" in w for w in warnings)


def test_review_fix_regenerates_ai_clip_with_direction():
    sb = Storyboard(concept_id="c09", hook_text="h", end_card_cta="e", scenes=[_scene(1), _scene(2)])
    rep = ReviewReport.model_validate({
        "hook_lands_in_2s": True, "product_visible": True, "captions_readable": True, "pacing_ok": True,
        "brand_tone_match": True, "third_party_branding_visible": False, "visual_quality": 5, "pass": False,
        "issues": [ReviewIssue(scene_no=2, problem="blurry", fix="sharper", action="replace_visual",
                               new_value="sharp focus, brighter light").model_dump()]})
    new, refresh, _ = apply_fixes(sb, rep, load_brand())
    s2 = new.scenes[1]
    assert refresh == {2} and s2.visual_source == "ai_video" and "sharp focus" in s2.video_prompt


def test_elevenlabs_voice_gives_caption_timings(eleven, monkeypatch, tmp_path):
    from tools import voice
    sr = voice.SAMPLE_RATE
    tone = (0.3 * np.sin(np.linspace(0, 400, int(0.8 * sr)))).astype(np.float32)
    audio = np.concatenate([np.zeros(int(0.2 * sr), np.float32), tone])
    def fake_tts(text, tmp_dir):
        return voice._trim(audio), [("Hello", 0.0, 0.3), ("there", 0.35, 0.7)]
    monkeypatch.setattr(voice, "elevenlabs_tts", fake_tts)
    v = voice.synthesize_lines(["Hello there", "Hello there"], tmp_path / "v.wav")
    assert v.provider == "elevenlabs" and len(v.words) == 4
    assert v.words[2][3] == 1 and v.words[2][1] == pytest.approx(v.line_durations[0], abs=1e-3)


def test_no_key_means_free_voices(monkeypatch, tmp_path):
    from tools import voice
    monkeypatch.setattr(config, "MEDIA_CACHE_DIR", tmp_path)
    monkeypatch.setattr(voice, "elevenlabs_tts", lambda *a: pytest.fail("ElevenLabs used without a key"))
    monkeypatch.setattr(voice, "kokoro_tts", lambda t: np.full(int(0.5 * voice.SAMPLE_RATE), 0.3, np.float32))
    v = voice.synthesize_lines(["hi"], tmp_path / "v.wav", provider="elevenlabs")
    assert v.provider == "kokoro"


def test_refusal_messages_are_plain():
    msg = el._plain_refusal(el.ElevenLabsHTTPError(403, "This feature requires a Pro subscription plan"))
    assert "plan" in msg
    assert "key" in el._plain_refusal(el.ElevenLabsHTTPError(401, "invalid_api_key"))


def test_eleven_key_redacted():
    from core.logging_setup import redact
    key = "sk_" + "ab12" * 12
    assert key not in redact(f"failed with {key}")
