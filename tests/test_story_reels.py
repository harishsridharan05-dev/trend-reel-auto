"""Story reels: one mini-story in 2-3 connected AI shots with dialogue."""
from __future__ import annotations

import subprocess

import imageio_ffmpeg
import pytest

import config
from agents import ai_reel_agent as ara
from agents.schemas import ContentConcept, ReviewIssue, ReviewReport, StoryScript, StoryShot
from agents.story_agent import StoryError, clean_story
from core import db
from core.brand import load_brand
from tools import clip_inbox


def _concept():
    return ContentConcept(concept_id="c07", trend_id="t1", title="Matchday Snack Dash", one_line_pitch="p",
                          product_tie_in="snacks", scene_outline=["a"], tone="fun", target_emotion="joy",
                          offer="DEMO: Free delivery above ₹199")


def _shot(n, **kw):
    base = dict(shot_no=n, beat="hook" if n == 1 else "payoff", location="living room",
                action=f"Ravi does thing {n}", speaker="Ravi", dialogue=f"Line number {n} guaranteed in 10 minutes",
                on_screen_text="", continues_previous=n > 1, show_product=n == 2, product_image_key="snacks-beverages")
    return StoryShot(**{**base, **kw})


def _script(shots=None, **kw):
    base = dict(format="character_vlog", title="t", characters="Ravi, 24, blue cricket jersey, curly hair",
                setting="cosy Indian living room, evening, TV glow", style="handheld smartphone vlog",
                hook_text="Toss in 10 minutes?!", shots=shots or [_shot(1), _shot(2), _shot(3)],
                end_card_cta="Order now", music_mood="upbeat")
    return StoryScript(**{**base, **kw})


def test_story_becomes_connected_ai_shots_with_dialogue():
    sb, _ = clean_story(_script(), _concept(), load_brand())
    assert sb.style == "story" and len(sb.scenes) == 3
    for sc in sb.scenes:
        assert sc.visual_source == "ai_video" and sc.clip_seconds == config.STORY_SHOT_SECONDS
        assert "Ravi, 24, blue cricket jersey" in sc.video_prompt          # same character text in every shot
        assert "cosy Indian living room" in sc.video_prompt
        assert sc.dialogue in sc.video_prompt and "about 10 minutes" in sc.dialogue
    assert not sb.scenes[0].continues_previous and sb.scenes[1].continues_previous
    assert sb.scenes[1].show_product and not sb.scenes[0].show_product


def test_story_caps_shots_and_trims_long_lines(monkeypatch):
    monkeypatch.setattr(config, "MAX_STORY_SHOTS", 2)
    long = " ".join(["word"] * 40)
    sb, _ = clean_story(_script([_shot(1, dialogue=long), _shot(2), _shot(3)]), _concept(), load_brand())
    assert len(sb.scenes) == 2 and len(sb.scenes[0].dialogue.split()) <= 18


def test_story_rejects_no_go_and_too_few_shots():
    with pytest.raises(StoryError):
        clean_story(_script([_shot(1, dialogue="vote for the party in the election politics")] + [_shot(2)]),
                    _concept(), load_brand())
    with pytest.raises(StoryError):
        clean_story(_script([_shot(1)]), _concept(), load_brand())


def test_clip_jobs_ask_for_sound_length_and_chain(tmp_path):
    sb, _ = clean_story(_script(), _concept(), load_brand())
    jobs = clip_inbox.jobs_for("c07", sb)
    assert all(j.generate_audio and j.duration_secs == config.STORY_SHOT_SECONDS for j in jobs)
    assert jobs[0].start_from == "" and jobs[1].start_from == jobs[0].job_id


def test_missing_clips_fall_back_to_montage(monkeypatch):
    db.init_db()
    sb, _ = clean_story(_script(), _concept(), load_brand())
    clips, missing, path = ara.story_clips("c07", sb, None, None, lambda m: None)
    assert missing == [1, 2, 3] and path.exists() and not clips


def test_review_line_change_remakes_that_shot():
    sb, _ = clean_story(_script(), _concept(), load_brand())
    rep = ReviewReport.model_validate({
        "hook_lands_in_2s": True, "product_visible": True, "captions_readable": True, "pacing_ok": True,
        "brand_tone_match": True, "third_party_branding_visible": False, "visual_quality": 5, "pass": False,
        "issues": [ReviewIssue(scene_no=2, problem="line unclear", fix="new line", action="change_voiceover",
                               new_value="Snacks landed before the first ball!").model_dump()]})
    new, refresh, _ = ara.apply_fixes(sb, rep, load_brand())
    assert refresh == {2} and new.scenes[1].dialogue == "Snacks landed before the first ball!"
    assert '"Snacks landed before the first ball!"' in new.scenes[1].video_prompt
    assert clip_inbox.job_id("c07", new.scenes[1]) != clip_inbox.job_id("c07", sb.scenes[1])


def _talking_clip(path, seconds=2):
    path.parent.mkdir(parents=True, exist_ok=True)
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    subprocess.run([ff, "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c=blue:s=360x640:d={seconds}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", "-shortest",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)
    return path


def test_story_reel_renders_with_clip_audio(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "REELS_DIR", tmp_path / "reels")
    monkeypatch.setattr(config, "MEDIA_CACHE_DIR", tmp_path / "media")
    monkeypatch.setattr(config, "STORY_SHOT_SECONDS", 2)
    monkeypatch.setattr("tools.captions.whisper_words", lambda p: (_ for _ in ()).throw(RuntimeError("no whisper")))
    db.init_db()
    sb, _ = clean_story(_script([_shot(1, dialogue="Hi there"), _shot(2, dialogue="Snacks are here")]),
                        _concept(), load_brand())
    for sc in sb.scenes:
        _talking_clip(clip_inbox.clip_path("c07", sc))
    res = ara.produce_reel(_concept(), brand=load_brand(), client=object(), emit=lambda m: None, storyboard=sb)
    assert res.storyboard.style == "story" and res.voice_provider == "ai video dialogue"
    from moviepy import VideoFileClip
    v = VideoFileClip(res.path)
    assert v.audio is not None and v.size == list(config.VIDEO_SIZE) and v.duration > 4
    assert abs(v.audio.to_soundarray(fps=44100)[44100:66150]).max() > 0.01   # the clip's own sound is kept
    v.close()


class _ScriptClient:
    """Fake Gemini client: returns the queued story scripts in order and records the prompts."""

    def __init__(self, *scripts):
        self.scripts, self.prompts = list(scripts), []

    def generate_structured(self, schema, prompt, **kw):
        from types import SimpleNamespace
        self.prompts.append(prompt)
        return SimpleNamespace(data=self.scripts.pop(0))


def test_blocked_word_gets_one_rewrite_instead_of_a_montage():
    from agents.story_agent import make_story
    bad = _script(shots=[_shot(1), _shot(2, dialogue="The floor is icy death, order chai now"), _shot(3)])
    client = _ScriptClient(bad, _script())
    sb, warn = make_story(_concept(), None, load_brand(), client)
    assert sb.style == "story" and len(client.prompts) == 2
    assert "rejected by the brand-safety check" in client.prompts[1]
    assert any("rewritten once" in w for w in warn)


def test_second_rejection_still_raises():
    from agents.story_agent import make_story
    bad = _script(shots=[_shot(1), _shot(2, dialogue="The floor is icy death"), _shot(3)])
    with pytest.raises(StoryError):
        make_story(_concept(), None, load_brand(), _ScriptClient(bad, bad))


def test_judge_note_reaches_the_story_writer():
    from types import SimpleNamespace

    from agents.story_agent import judge_notes, make_story
    v = SimpleNamespace(blocking_issue="Fine motor chin-tapping on a phone", ai_adaptation_tip="Use a voice order")
    notes = judge_notes(v)
    assert notes == "Avoid: Fine motor chin-tapping on a phone Tip: Use a voice order" and judge_notes(None) == ""
    client = _ScriptClient(_script())
    make_story(_concept(), None, load_brand(), client, notes)
    assert "Production note from the AI feasibility judge" in client.prompts[0] and "chin-tapping" in client.prompts[0]
