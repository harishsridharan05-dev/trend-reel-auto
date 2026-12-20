"""Milestone 6 tests: captions, music ducking, cut-outs, review decision, fixes and the retry/fallback loop."""
from __future__ import annotations

import numpy as np
from PIL import Image

from agents import ai_reel_agent
from agents.ai_reel_agent import apply_fixes, produce_with_review
from agents.schemas import ContentConcept, ReelResult, ReviewIssue, ReviewReport, Scene, Storyboard, VisualAsset
from core.brand import load_brand
from tools.captions import Word, align, chunk_words, proportional_words
from tools.cutout import colour_key_mask, cutout, has_transparency
from tools.music import DUCK_LEVEL, OPEN_LEVEL, duck_envelope, pick_track
from tools.review import decide
from tools.text_render import caption_image


# ── captions ───────────────────────────────────────────────

def test_proportional_words_respect_line_spans():
    words = proportional_words(["Hello there friend", "Bye"], [2.0, 1.5])
    assert [w.line for w in words] == [0, 0, 0, 1]
    assert words[0].start == 0 and words[2].end <= 2.0 and words[3].start == 2.0


def test_align_keeps_script_spelling_and_whisper_times():
    script = proportional_words(["just tap Zepto now"], [2.0])
    heard = [("just", 0.1, 0.3), ("tap", 0.3, 0.5), ("Zeptoe", 0.5, 0.9), ("now", 0.9, 1.2)]
    out = align(script, heard)
    assert [w.text for w in out] == ["just", "tap", "Zepto", "now"]
    assert out[0].start == 0.1 and out[3].end == 1.2
    assert out[2].start >= out[1].start                       # unmatched word stays in order


def test_chunks_never_cross_lines():
    words = proportional_words(["one two three four", "five"], [2.0, 1.5])
    chunks = chunk_words(words, max_words=3)
    assert [[w.text for w in c] for c in chunks] == [["one", "two", "three"], ["four"], ["five"]]


def test_caption_image_renders():
    img = caption_image(["PARTY", "SQUAD", "ASSEMBLED!"], 1, 84, 900)
    assert img.mode == "RGBA" and img.width <= 920 and img.height > 84


# ── music ─────────────────────────────────────────────────

def test_duck_envelope():
    t = np.array([0.0, 1.0, 3.0, 5.0, 9.9])
    env = duck_envelope(t, speech=[(0.5, 4.0)], total=10.0)
    assert env[0] == 0                                    # fade-in starts silent
    assert abs(env[1] - DUCK_LEVEL) < 1e-6 and abs(env[2] - DUCK_LEVEL) < 1e-6
    assert abs(env[3] - OPEN_LEVEL) < 1e-6                # no speech → louder
    assert env[4] < OPEN_LEVEL                            # fading out at the end


def test_pick_track_by_mood(tmp_path):
    assert pick_track("upbeat", tmp_path) is None
    for n in ("upbeat_1.mp3", "dramatic_1.mp3", "notes.txt"):
        (tmp_path / n).write_bytes(b"x")
    assert pick_track("dramatic", tmp_path).name == "dramatic_1.mp3"
    assert pick_track("festive", tmp_path).suffix == ".mp3"   # no match → any track


# ── cut-outs ──────────────────────────────────────────────

def test_cutout_falls_back_to_colour_key(tmp_path, monkeypatch):
    from tools import cutout as mod
    monkeypatch.setattr(mod, "model_mask", lambda img: (_ for _ in ()).throw(RuntimeError("offline")))
    img = Image.new("RGB", (200, 200), (250, 250, 250))
    img.paste((200, 30, 60), (60, 60, 140, 140))
    src = tmp_path / "chips.jpg"
    img.save(src)
    out, method = cutout(src, cache_dir=tmp_path / "c")
    assert method == "colour key"
    cut = Image.open(out)
    assert has_transparency(cut) and cut.size[0] < 200           # cropped to the product
    assert cutout(src, cache_dir=tmp_path / "c")[1] == "cached"


def test_colour_key_mask_marks_background():
    img = Image.new("RGB", (50, 50), (255, 255, 255))
    img.paste((0, 0, 0), (20, 20, 30, 30))
    m = colour_key_mask(img)
    assert m[0, 0] == 0 and m[25, 25] == 1


# ── review decision and fixes ─────────────────────────────

def _report(**kw):
    base = dict(hook_lands_in_2s=True, product_visible=True, captions_readable=True, pacing_ok=True,
                brand_tone_match=True, third_party_branding_visible=False, visual_quality=8, issues=[], summary="")
    base.update(kw)
    base["pass"] = base.pop("passed", True)
    return ReviewReport.model_validate(base)


def test_decide_overrides_a_lenient_reviewer():
    assert decide(_report())[0]
    ok, why = decide(_report(third_party_branding_visible=True))
    assert not ok and "branding" in why[0]
    assert not decide(_report(visual_quality=5))[0]


def _scene(n):
    return Scene(scene_no=n, duration_s=2.5, visual_source="ai_image", image_prompt="p", stock_keywords="k",
                 voiceover_line=f"line {n}", on_screen_text="", camera_motion="zoom_in", show_product=False)


def _sb():
    return Storyboard(concept_id="c04", hook_text="Hook", scenes=[_scene(i) for i in range(1, 6)],
                      end_card_cta="Order", music_mood="upbeat")


def test_apply_fixes():
    rep = _report(passed=False, issues=[
        ReviewIssue(scene_no=3, problem="soda labels", fix="", action="replace_visual", new_value="ice cubes glass"),
        ReviewIssue(scene_no=2, problem="", fix="", action="change_on_screen_text", new_value="Get ₹99 cashback now!"),
        ReviewIssue(scene_no=4, problem="", fix="", action="change_voiceover", new_value="Here in 10 minutes"),
        ReviewIssue(scene_no=0, problem="", fix="", action="change_hook", new_value="Empty fridge, guests coming?"),
        ReviewIssue(scene_no=5, problem="", fix="", action="none")])
    sb, refresh, changes = apply_fixes(_sb(), rep, load_brand())
    assert refresh == {3} and sb.scenes[2].visual_source == "stock" and sb.scenes[2].stock_keywords == "ice cubes glass"
    assert "cashback" not in sb.scenes[1].on_screen_text                  # invented offer stripped
    assert sb.scenes[3].voiceover_line == "Here in about 10 minutes"       # speed claim softened
    assert sb.hook_text == "Empty fridge, guests coming?" and len(changes) == 4


# ── the loop ──────────────────────────────────────────────

def _fake_produce(calls):
    def produce(concept, trend, brand, client, emit, storyboard=None, visuals=None, avoid_media=None, notes=""):
        calls.append({"storyboard": storyboard, "visuals": visuals, "avoid": set(avoid_media or ())})
        sb = storyboard or _sb()
        n = len(calls)
        vis = [(visuals or {}).get(s.scene_no) or VisualAsset(scene_no=s.scene_no, path=f"/m/{n}_{s.scene_no}.jpg",
                                                              kind="image", source="pixabay") for s in sb.scenes]
        return ReelResult(concept_id="c04", path=f"/r/c04_v{n}.mp4", version=n, duration_s=16, storyboard=sb,
                          visuals=vis, voice_provider="kokoro")
    return produce


def _concept():
    return ContentConcept(concept_id="c04", trend_id="t01", title="Party", one_line_pitch="p", product_tie_in="x",
                          scene_outline=["a", "b"], tone="t", target_emotion="e")


def test_loop_fixes_then_passes(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_reel_agent, "produce_reel", _fake_produce(calls))
    reports = iter([_report(passed=False, third_party_branding_visible=True, issues=[
        ReviewIssue(scene_no=3, problem="labels", fix="", action="replace_visual", new_value="ice cubes")]),
        _report()])
    out = produce_with_review(_concept(), client=object(), emit=lambda m: None, reviewer=lambda p, sb: next(reports))
    assert out.passed and len(out.attempts) == 2
    assert calls[1]["avoid"] == {"/m/1_3.jpg"}                       # old scene-3 media avoided
    assert set(calls[1]["visuals"]) == {1, 2, 4, 5}                    # other scenes reused


def test_loop_falls_back_after_two_retries(monkeypatch):
    calls = []
    monkeypatch.setattr(ai_reel_agent, "produce_reel", _fake_produce(calls))
    bad = _report(passed=False, visual_quality=4, issues=[
        ReviewIssue(scene_no=1, problem="blurry", fix="", action="replace_visual", new_value="kitchen")])
    out = produce_with_review(_concept(), client=object(), emit=lambda m: None, reviewer=lambda p, sb: bad)
    assert not out.passed and len(out.attempts) == 3 and "3 attempt" in out.fallback_reason


def test_loop_stops_when_nothing_is_fixable(monkeypatch):
    monkeypatch.setattr(ai_reel_agent, "produce_reel", _fake_produce([]))
    bad = _report(passed=False, issues=[ReviewIssue(scene_no=1, problem="meh", fix="", action="none")])
    out = produce_with_review(_concept(), client=object(), emit=lambda m: None, reviewer=lambda p, sb: bad)
    assert not out.passed and len(out.attempts) == 1


def test_loop_survives_review_outage(monkeypatch):
    monkeypatch.setattr(ai_reel_agent, "produce_reel", _fake_produce([]))
    def down(p, sb):
        raise RuntimeError("quota")
    out = produce_with_review(_concept(), client=object(), emit=lambda m: None, reviewer=down)
    assert out.passed and out.final.report is None


def test_pixabay_relevance_filters_off_topic_hits():
    from tools.visuals import relevance
    horses = {"tags": "horses, snow, winter, nature"}
    cans = {"tags": "soda, cans, drink, ice"}
    assert relevance(horses, "chilled soda cans ice") == 0
    assert relevance(cans, "chilled soda cans ice") >= 2
    assert relevance({"tags": "party, friends"}, "a living room party") == 1


def test_end_card_always_has_a_demo_offer():
    from agents.ai_reel_agent import end_card_offer
    brand = load_brand()
    c = _concept()
    assert end_card_offer(c, brand) == brand.dummy_offers[0]
    assert end_card_offer(c.model_copy(update={"offer": brand.dummy_offers[1]}), brand) == brand.dummy_offers[1]
