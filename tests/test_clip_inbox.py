"""AI clip inbox: clips made through the chat connection, dropped into a folder."""
from __future__ import annotations

import json

import pytest

import config
from agents.schemas import Scene, Storyboard
from core.brand import load_brand
from tools import clip_inbox
from tools import elevenlabs as el


def _scene(n, **kw):
    base = dict(scene_no=n, duration_s=3, visual_source="ai_video", video_prompt=f"shot {n}", image_prompt="",
                stock_keywords="kitchen", voiceover_line=f"Line {n}", on_screen_text="", camera_motion="zoom_in",
                show_product=False)
    return Scene(**{**base, **kw})


def _sb():
    return Storyboard(concept_id="c09", hook_text="Hook", end_card_cta="Order now", music_mood="upbeat",
                      scenes=[_scene(1), _scene(2, visual_source="stock"), _scene(3)])


def _fake_mp4(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x00" * 2000)
    return path


def test_export_lists_only_ai_video_scenes_with_full_prompt():
    path, jobs = clip_inbox.export_jobs("c09", _sb())
    assert [j.scene_no for j in jobs] == [1, 3]
    assert all(j.status == "missing" and j.aspect_ratio == "9:16" for j in jobs)
    assert "No on-screen text" in jobs[0].prompt and "9:16" not in jobs[0].prompt
    data = json.loads(path.read_text())
    assert data["jobs"][0]["save_as"].endswith(f"{jobs[0].job_id}.mp4")


def test_dropped_clip_is_used_before_any_paid_provider(monkeypatch, tmp_path):
    from tools import visuals
    monkeypatch.setattr(el, "_request", lambda *a, **k: pytest.fail("API called although the clip was in the inbox"))
    s = _scene(1)
    _fake_mp4(clip_inbox.clip_path("c09", s))
    a = visuals.get_visual(s, load_brand(), client=None, providers=["elevenlabs", "graphic"], reel_key="c09")
    assert a.source == "elevenlabs" and a.kind == "video" and "inbox" in a.note
    assert clip_inbox.jobs_for("c09", _sb())[0].status == "ready"


def test_changed_prompt_or_rejected_clip_is_not_reused(monkeypatch):
    from tools import visuals
    monkeypatch.setattr(config, "PIXABAY_API_KEY", None)
    s = _scene(1)
    p = _fake_mp4(clip_inbox.clip_path("c09", s))
    changed = s.model_copy(update={"video_prompt": "shot 1, brighter"})
    assert clip_inbox.find("c09", changed) is None
    a = visuals.get_visual(s, load_brand(), client=None, providers=["graphic"], avoid={str(p)}, reel_key="c09")
    assert a.source == "graphic"


def test_inbox_never_used_for_stock_scenes():
    s = _scene(2, visual_source="stock")
    _fake_mp4(clip_inbox.clip_path("c09", s))
    from tools import visuals
    a = visuals.get_visual(s, load_brand(), client=None, providers=["graphic"], reel_key="c09")
    assert a.source == "graphic"


def test_add_clip_copies_under_job_id(tmp_path):
    src = _fake_mp4(tmp_path / "download.mp4")
    dest = clip_inbox.add_clip("c09_s1_abcd1234", src)
    assert dest.name == "c09_s1_abcd1234.mp4" and dest.exists()
    with pytest.raises(ValueError):
        clip_inbox.add_clip("x", _fake_mp4(tmp_path / "a.mov"))
