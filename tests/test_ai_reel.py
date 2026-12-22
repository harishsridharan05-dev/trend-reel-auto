"""Milestone 5 tests: storyboard rules, timing, visual/voice fallbacks and assembly on a tiny fixture."""
from __future__ import annotations

import subprocess

import numpy as np
import pytest
from PIL import Image

import config
from agents.ai_reel_agent import StoryboardError, clean_storyboard, fit_durations
from agents.schemas import ContentConcept, Scene, Storyboard, VisualAsset
from core.brand import load_brand
from core.gemini_client import GeminiClient


def _scene(n, **kw):
    base = dict(scene_no=n, duration_s=2.5, visual_source="ai_image", image_prompt="snacks on a table",
                stock_keywords="party snacks", voiceover_line=f"Line {n}", on_screen_text="", camera_motion="zoom_in",
                show_product=False, product_image_key="")
    return Scene(**{**base, **kw})


def _concept():
    return ContentConcept(concept_id="c04", trend_id="t01", title="Party Squad Assemble", one_line_pitch="p",
                          product_tie_in="snacks", scene_outline=["a", "b", "c"], tone="epic", target_emotion="laugh",
                          offer="DEMO: Free delivery above ₹199")


def _sb(scenes, **kw):
    return Storyboard(**{**dict(concept_id="x", hook_text="Guests in 15 min?", scenes=scenes,
                                end_card_cta="Order in minutes", music_mood="upbeat"), **kw})


# ── storyboard rules ───────────────────────────────────────

def test_clean_storyboard_enforces_rules():
    scenes = [_scene(1, duration_s=0.4), _scene(2, duration_s=9),
              _scene(3, show_product=True, product_image_key="Snacks-Beverages"),
              _scene(4, show_product=True, product_image_key="iphone"),
              _scene(5, voiceover_line="Get 40% off with code PARTY!"), _scene(6), _scene(7)]
    sb, warnings = clean_storyboard(_sb(scenes), _concept(), load_brand())
    assert [s.scene_no for s in sb.scenes] == [1, 2, 3, 4, 5, 6] and sb.concept_id == "c04"
    assert sb.scenes[0].duration_s == 1.5 and sb.scenes[1].duration_s == 4.0
    assert sb.scenes[2].show_product and sb.scenes[2].product_image_key == "snacks-beverages"
    assert not sb.scenes[3].show_product
    assert "40%" not in sb.scenes[4].voiceover_line
    assert any("unknown product key" in w for w in warnings) and any("invented offer" in w for w in warnings)


def test_storyboard_rejects_too_few_scenes_and_no_go():
    with pytest.raises(StoryboardError):
        clean_storyboard(_sb([_scene(1), _scene(2)]), _concept(), load_brand())
    with pytest.raises(StoryboardError, match="no-go"):
        clean_storyboard(_sb([_scene(i) for i in range(1, 5)] + [_scene(5, voiceover_line="Election night snacks")]),
                         _concept(), load_brand())


def test_fit_durations_pads_short_reels():
    durs = fit_durations([1.0, 2.0, 2.0, 2.0, 2.0], end_card_s=2.6)
    assert durs[0] >= 1.5 and abs(sum(durs) + 2.6 - 15.0) < 0.01
    assert fit_durations([3.0] * 6, 2.6) == [3.0] * 6          # long enough: untouched


# ── fallbacks ──────────────────────────────────────────────

class _NoImages:
    demo_cache = False

    def generate_image(self, prompt):
        raise RuntimeError("429 RESOURCE_EXHAUSTED")


def test_visuals_fall_back_to_graphic(monkeypatch, tmp_path):
    from core import db
    from tools import visuals
    monkeypatch.setattr(config, "MEDIA_CACHE_DIR", tmp_path)
    monkeypatch.setattr(config, "PIXABAY_API_KEY", None)
    monkeypatch.setattr(config, "PEXELS_API_KEY", None)
    db.init_db()
    a = visuals.get_visual(_scene(1), load_brand(), _NoImages(), providers=["gemini", "pixabay", "pexels", "graphic"])
    assert a.source == "graphic" and a.kind == "image" and "gemini" in a.note and "pixabay" in a.note
    assert Image.open(a.path).size == config.VIDEO_SIZE
    # the quota failure is remembered: next scene doesn't call Gemini again
    assert db.cache_get(visuals._gemini_flag_key()) == "unavailable"


def test_voice_falls_back_to_silence(monkeypatch, tmp_path):
    from tools import voice
    monkeypatch.setattr(config, "MEDIA_CACHE_DIR", tmp_path)
    def boom(*a, **k):
        raise RuntimeError("offline")
    monkeypatch.setattr(voice, "kokoro_tts", boom)
    monkeypatch.setattr(voice, "edge_tts", boom)
    v = voice.synthesize_lines(["one", "two"], tmp_path / "v.wav")
    assert v.provider == "silent" and len(v.line_durations) == 2 and (tmp_path / "v.wav").exists()


def test_voice_fallback_order(monkeypatch, tmp_path):
    from tools import voice
    monkeypatch.setattr(config, "MEDIA_CACHE_DIR", tmp_path)
    monkeypatch.setattr(voice, "kokoro_tts", lambda t: (_ for _ in ()).throw(ImportError("py3.13")))
    monkeypatch.setattr(voice, "edge_tts", lambda t, d: np.full(int(0.5 * voice.SAMPLE_RATE), 0.3, np.float32))
    v = voice.synthesize_lines(["hello there"], tmp_path / "v.wav")
    assert v.provider == "edge" and v.line_durations == [1.5]       # padded to the 1.5 s minimum


# ── assembly on a tiny fixture ─────────────────────────────

def test_assembly_tiny_fixture(monkeypatch, tmp_path):
    from tools import assembly
    monkeypatch.setattr(assembly, "W", 216)
    monkeypatch.setattr(assembly, "H", 384)
    monkeypatch.setattr(assembly, "FPS", 10)
    monkeypatch.setattr(assembly, "END_CARD_S", 0.6)
    monkeypatch.setattr(assembly, "HOOK_S", 0.5)
    still = tmp_path / "still.png"
    Image.new("RGB", (400, 300), (200, 80, 40)).save(still)
    vid = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=10",
                    "-t", "0.5", "-pix_fmt", "yuv420p", str(vid)], check=True)
    scenes = [_scene(1, duration_s=0.6, on_screen_text="hi", show_product=True, product_image_key="snacks-beverages"),
              _scene(2, duration_s=0.7, camera_motion="pan_left", visual_source="stock")]
    sb = _sb(scenes)
    visuals = {1: VisualAsset(scene_no=1, path=str(still), kind="image", source="graphic"),
               2: VisualAsset(scene_no=2, path=str(vid), kind="video", source="pixabay")}
    monkeypatch.setattr(config, "PRODUCTS_DIR", tmp_path / "products")
    from tools.products import ensure_product_images
    ensure_product_images(load_brand())
    out = tmp_path / "reel.mp4"
    total = assembly.assemble_reel(assembly.AssemblyInput(storyboard=sb, visuals=visuals, durations=[0.6, 0.7],
                                                          voice_path=None, offer="DEMO: Free delivery above ₹199"),
                                   load_brand(), out)
    assert out.exists() and abs(total - 1.9) < 0.05
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height,codec_name", "-of", "csv=p=0", str(out)],
                           capture_output=True, text=True, check=True).stdout.strip()
    assert probe == "h264,216,384"


def test_speed_claims_softened():
    from tools.safety import soften_speed_claims
    assert soften_speed_claims("Squad assembled in ten minutes!") == "Squad assembled in about 10 minutes!"
    assert soften_speed_claims("Delivered in about 10 minutes") == "Delivered in about 10 minutes"
    assert soften_speed_claims("within 10 mins") == "within about 10 minutes"


def test_hook_duplicate_detection():
    from tools.assembly import _similar
    assert _similar("GUESTS ARRIVING IN 10 MINS", "Guests arriving in 10 mins?")
    assert not _similar("SNACK SQUAD UNLOCKED", "Guests arriving in 10 mins?")


def test_montage_storyboard_is_never_marked_as_story():
    """Gemini fills the Storyboard schema itself; code decides the style."""
    sb_in = _sb([_scene(i) for i in range(1, 6)]).model_copy(update={"style": "story", "characters": "x"})
    sb, _ = clean_storyboard(sb_in, _concept(), load_brand())
    assert sb.style == "montage" and sb.characters == ""
