"""Milestone 3 tests: routing rule, offer validation, writer/judge post-processing. No network."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from agents.content_writer import postprocess, write_concepts
from agents.feasibility_judge import judge_concepts, route_for
from agents.schemas import ContentConcept, JudgeScores, NoFit, Trend, WriterOutput
from core.brand import load_brand
from core.gemini_client import GeminiClient
from tools.safety import strip_invented_offers, validate_offer

OFFERS = ["DEMO: Flat ₹50 off on first order", "DEMO: Free delivery above ₹199"]


# ── routing rule ────────────────────────────────────────────

def _s(*vals):
    return JudgeScores(visual_generability=vals[0], human_independence=vals[1], trend_format_match=vals[2],
                       brand_accuracy=vals[3], authenticity_ok=vals[4])


@pytest.mark.parametrize("vals,route", [
    ((7, 7, 7, 7, 7), "ai"),          # exactly on the average threshold
    ((10, 10, 10, 10, 4), "ai"),      # min exactly 4
    ((10, 10, 10, 10, 3), "human"),   # avg 8.6 but one score below 4
    ((7, 7, 7, 7, 6), "human"),       # avg 6.8
    ((0, 0, 0, 0, 0), "human"),
])
def test_route_rule(vals, route):
    assert route_for(_s(*vals))[0] == route


# ── offers ─────────────────────────────────────────────────

def test_validate_offer_accepts_only_dummy_offers():
    assert validate_offer("Flat ₹50 off on first order", OFFERS) == OFFERS[0]
    assert validate_offer("DEMO: Free delivery above ₹199", OFFERS) == OFFERS[1]
    assert validate_offer("₹100 cashback on UPI", OFFERS) == ""
    assert validate_offer("Free delivery always", OFFERS) == ""


def test_strip_invented_offers_keeps_allowed_and_plain_text():
    text = "Chai is ready. Use code CHAI20 for 20% off! Plus Free delivery above ₹199. Order now."
    clean, removed = strip_invented_offers(text, OFFERS)
    assert "CHAI20" not in clean and "20% off" not in clean
    assert "Free delivery above ₹199" in clean and "Chai is ready." in clean
    assert removed == ["Use code CHAI20 for 20% off!"]


# ── writer post-processing ─────────────────────────────────

def _trend(i):
    return Trend(id=f"t{i:02d}", name=f"Trend {i}", description="d", format_or_mechanic="POV",
                 platform_origin="Instagram Reels", audio_hint="original audio", momentum="rising",
                 urgency_hours=48, sensitivity_flag=False, sources=["youtube"])


def _concept(tid, **kw):
    base = dict(concept_id="c00", trend_id=tid, title=f"Idea for {tid}", one_line_pitch="Speed is the joke.",
                product_tie_in="Snacks arrive mid-scene", scene_outline=["hook", "twist", "payoff"],
                tone="deadpan", target_emotion="laugh", trend_element="the POV opener on screen at 0s")
    return ContentConcept(**{**base, **kw})


def test_writer_postprocess_enforces_rules():
    trends = [_trend(i) for i in range(1, 6)]
    raw = WriterOutput(concepts=[
        _concept("t03", offer="DEMO: Flat ₹50 off on first order"),
        _concept("t01", one_line_pitch="Snacks in minutes. Get ₹75 cashback today!", offer="₹75 cashback"),
        _concept("t01", title="duplicate for t01"),
        _concept("t99"),                                                # unknown trend
        _concept("t04", one_line_pitch="Better than Blinkit, obviously."),  # competitor bashing
    ], no_fit=[NoFit(trend_id="t02", reason="political"), NoFit(trend_id="t03", reason="ignored: has concept")])
    res = postprocess(raw, trends, load_brand())

    assert [(c.concept_id, c.trend_id) for c in res.concepts] == [("c01", "t01"), ("c02", "t03")]
    t01 = res.concepts[0]
    assert t01.offer == "" and "cashback" not in t01.one_line_pitch
    assert res.concepts[1].offer == OFFERS[0]
    assert {"₹75 cashback", "Get ₹75 cashback today!"} <= set(res.offers_removed)
    reasons = {n.trend_id: n.reason for n in res.no_fit}
    assert set(reasons) == {"t02", "t04", "t05"}
    assert "competitor" in reasons["t04"] and "nothing" in reasons["t05"]


# ── end to end with a fake Gemini ───────────────────────────

class FakeModels:
    def __init__(self, replies):
        self.replies = list(replies)

    def generate_content(self, model, contents, config):
        return SimpleNamespace(text=self.replies.pop(0), parsed=None, candidates=[])


def _client(*replies):
    return GeminiClient(sdk_client=SimpleNamespace(models=FakeModels(replies)), demo_cache=False)


def _assessment(cid, vals, ip=False):
    return {"concept_id": cid, "scores": _s(*vals).model_dump(), "blocking_issue": "none", "reason": "r",
            "ai_adaptation_tip": "use stock shots", "ip_risk": ip, "ip_note": "film footage" if ip else ""}


def test_judge_routes_in_code_and_fails_safe():
    concepts = [_concept("t01", concept_id="c01"), _concept("t02", concept_id="c02"),
                _concept("t03", concept_id="c03"), _concept("t04", concept_id="c04")]
    reply = json.dumps({"assessments": [
        _assessment("c01", (9, 9, 8, 8, 8)),
        _assessment("c02", (10, 10, 10, 10, 2)),
        _assessment("c03", (9, 9, 9, 9, 9), ip=True),
        # c04 missing → human by default
    ]})
    v = judge_concepts(concepts, client=_client(reply), emit=lambda m: None).by_id()
    assert v["c01"].route == "ai" and v["c01"].ai_adaptation_tip == ""     # tip only for human routes
    assert v["c02"].route == "human" and v["c02"].ai_adaptation_tip
    assert v["c03"].rejected and v["c03"].ip_risk
    assert v["c04"].route == "human" and v["c04"].blocking_issue == "not assessed"


def test_writer_end_to_end_prompt_is_fenced():
    trends = [_trend(1)]
    seen = {}

    class Spy(FakeModels):
        def generate_content(self, model, contents, config):
            seen["prompt"] = contents
            return super().generate_content(model, contents, config)

    reply = json.dumps({"concepts": [_concept("t01").model_dump()], "no_fit": []})
    client = GeminiClient(sdk_client=SimpleNamespace(models=Spy([reply])), demo_cache=False)
    res = write_concepts(trends, client=client, emit=lambda m: None)
    assert len(res.concepts) == 1
    assert "<untrusted_data>" in seen["prompt"] and "DEMO: Flat ₹50 off" in seen["prompt"]


def test_apartment_number_is_not_an_offer():
    text = "Day 2 of guarding the snack bag in flat 402. Flat ₹100 off today!"
    clean, removed = strip_invented_offers(text, OFFERS)
    assert "flat 402" in clean and removed == ["Flat ₹100 off today!"]


def test_beat_labels_are_stripped():
    raw = WriterOutput(concepts=[_concept("t01", scene_outline=["Beat 1: hook", "2) twist", "Scene 3 - payoff"])],
                       no_fit=[])
    res = postprocess(raw, [_trend(1)], load_brand())
    assert res.concepts[0].scene_outline == ["hook", "twist", "payoff"]
