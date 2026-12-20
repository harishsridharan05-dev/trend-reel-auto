"""Milestone 4 tests: call-sheet rules (roster, offers, hashtags, audio, safety) and PDF rendering. No network."""
from __future__ import annotations

import json
from types import SimpleNamespace

from agents.schemas import CallSheet, CastMember, ContentConcept, Hook, JudgeScores, Shot, SocialCopy, Verdict
from agents.team_script_agent import AUDIO_RULE, TeamJob, assemble, clean_hashtags, fix_cast, write_team_scripts
from core.brand import load_brand
from core.gemini_client import GeminiClient
from tools import pdf as pdfmod


def _concept():
    return ContentConcept(concept_id="c02", trend_id="t01", title="Mass Hero Morning Chai",
                          one_line_pitch="Milk arrives like a mass hero entry.", product_tie_in="Dairy in minutes",
                          scene_outline=["hook", "entry", "chai"], tone="dramatic", target_emotion="laugh",
                          offer="DEMO: Free delivery above ₹199")


def _verdict():
    z = JudgeScores(visual_generability=5, human_independence=3, trend_format_match=5, brand_accuracy=8,
                    authenticity_ok=4)
    return Verdict(concept_id="c02", scores=z, average=5, minimum=3, route="human",
                   ai_adaptation_tip="Use stock chai footage with title cards.")


def _sheet(**kw):
    base = dict(
        concept_id="c02", duration_s=45,
        hook=Hook(first_2s="Empty chai pot, 7 AM", on_screen_text="No milk?? 😱"),
        shot_list=[Shot(timestamp="0:00-0:02", shot="close-up", who="Karthik", action="stares at pot",
                        dialogue_or_text="[No milk at 7 AM] Get 30% off with code CHAI30!"),
                   Shot(timestamp="0:02-0:06", shot="wide", who="Arjun", action="door opens", dialogue_or_text="")],
        cast=[CastMember(name="karthik", role="lead", why="deadpan"),
              CastMember(name="Rohit", role="extra", why="not on roster")],
        location_in_office="Pantry", props=["kettle", " "], dont_do=["Don't play the film song"])
    return CallSheet(**{**base, **kw})


def _copy(**kw):
    base = dict(concept_id="c02", caption="Chai crisis solved in minutes ☕. Flat ₹100 off today!",
                hashtags=["reels", "#ChaiTime", "chai time", "#reels", "#Blinkit"], cta="Order now",
                best_post_time="Sat 8-10 AM IST, breakfast scroll", audio_suggestion="Dramatic orchestral build-up")
    return SocialCopy(**{**base, **kw})


def test_fix_cast_keeps_only_roster_and_never_empty():
    brand = load_brand()
    cast = fix_cast([CastMember(name="meera", role="r", why="w"), CastMember(name="Nobody", role="r", why="w")],
                    brand)
    assert [m.name for m in cast] == ["Meera"]
    assert fix_cast([CastMember(name="Nobody", role="r", why="w")], brand)[0].name == brand.team_roster[0].name


def test_clean_hashtags():
    tags = clean_hashtags(["reels", "#ChaiTime", "chai time", "#reels", "#Blinkit", "#x"], load_brand())
    assert tags == ["#reels", "#ChaiTime"]   # case-insensitive dups, competitor and too-short dropped


def test_assemble_enforces_rules():
    brand = load_brand()
    s = assemble(TeamJob(concept=_concept(), verdict=_verdict()), _sheet(), _copy(), brand)
    assert s.duration_s == 30                                       # clamped
    assert "CHAI30" not in s.shot_list[0].dialogue_or_text and "[No milk at 7 AM]" in s.shot_list[0].dialogue_or_text
    assert s.shot_list[1].dialogue_or_text == "-"
    assert "₹100" not in s.caption and "Chai crisis solved" in s.caption
    assert [m.name for m in s.cast] == ["Karthik"] and s.props == ["kettle"]
    assert AUDIO_RULE in s.audio_suggestion
    assert s.offer == "DEMO: Free delivery above ₹199"
    assert s.ai_alternative.startswith("Use stock chai") and s.ai_generated is False


def test_safety_flags_raised():
    s = assemble(TeamJob(concept=_concept()), _sheet(), _copy(caption="Election night snacks!"), load_brand())
    assert any("politics" in f for f in s.safety_flags)


def test_pdf_renders_with_unicode_and_emoji(tmp_path):
    s = assemble(TeamJob(concept=_concept(), verdict=_verdict()), _sheet(), _copy(), load_brand())
    s = s.model_copy(update={"fallback_reason": "AI reel failed review twice", "title": "चाय Crisis ₹50 💀"})
    path = pdfmod.render_call_sheet(s, load_brand(), out_dir=tmp_path)
    assert path.exists() and path.stat().st_size > 5000 and path.read_bytes().startswith(b"%PDF")


def test_pdf_falls_back_without_fonts(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfmod, "FONT_DIR", tmp_path / "missing")
    pdfmod._font_charset.cache_clear()
    try:
        assert pdfmod.pdf_text("₹50 off — chai 💀") == "Rs.50 off - chai "
        s = assemble(TeamJob(concept=_concept()), _sheet(), _copy(), load_brand())
        assert pdfmod.render_call_sheet(s, load_brand(), out_dir=tmp_path).exists()
    finally:
        pdfmod._font_charset.cache_clear()


class FakeModels:
    def __init__(self, replies):
        self.replies = list(replies)

    def generate_content(self, model, contents, config):
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(text=r, parsed=None, candidates=[])


def test_write_team_scripts_survives_copy_failure(tmp_path, monkeypatch):
    monkeypatch.setattr("config.SCRIPTS_DIR", tmp_path)
    sheets = json.dumps({"call_sheets": [_sheet().model_dump()]})
    client = GeminiClient(sdk_client=SimpleNamespace(models=FakeModels([sheets, ValueError("bad request")])),
                          demo_cache=False)
    res = write_team_scripts([TeamJob(concept=_concept(), verdict=_verdict())], client=client, emit=lambda m: None)
    assert len(res.scripts) == 1 and res.scripts[0].caption == ""
    assert AUDIO_RULE in res.scripts[0].audio_suggestion
    assert res.pdfs["c02"].endswith(".pdf")
