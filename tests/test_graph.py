"""Milestone 7 tests: the LangGraph pipeline end to end, with every agent stubbed (no API calls, no rendering)."""
from __future__ import annotations

import json
import sqlite3
from types import SimpleNamespace

import pytest

import config
import graph
from agents.feasibility_judge import route_for
from agents.schemas import ContentConcept, JudgeScores, ReelResult, ReviewIssue, ReviewReport, Scene, Storyboard, \
    TeamScript, Trend, Verdict, VisualAsset
from agents.team_script_agent import TeamResult


def _trend(i):
    return Trend(id=f"t{i:02d}", name=f"Trend {i}", description="d", format_or_mechanic="f", platform_origin="IG",
                 audio_hint="original audio", momentum="rising", urgency_hours=24, sensitivity_flag=False,
                 sources=["youtube"])


def _concept(i):
    return ContentConcept(concept_id=f"c{i:02d}", trend_id=f"t{i:02d}", title=f"Concept {i}", one_line_pitch="p",
                          product_tie_in="snacks", scene_outline=["a", "b"], tone="t", target_emotion="e")


def _verdict(cid, score, rejected=False):
    s = JudgeScores(visual_generability=score, human_independence=score, trend_format_match=score,
                    brand_accuracy=score, authenticity_ok=score)
    route, avg, mn = route_for(s)
    return Verdict(concept_id=cid, scores=s, average=avg, minimum=mn, route=route, rejected=rejected)


def _report(passed=True, issues=()):
    return ReviewReport.model_validate(dict(
        hook_lands_in_2s=True, product_visible=True, captions_readable=True, pacing_ok=True, brand_tone_match=True,
        third_party_branding_visible=not passed, visual_quality=8, issues=list(issues), summary="", **{"pass": passed}))


def _sb(cid):
    scenes = [Scene(scene_no=n, duration_s=2.5, visual_source="stock", image_prompt="p", stock_keywords="k",
                    voiceover_line="l", on_screen_text="", camera_motion="zoom_in", show_product=False)
              for n in range(1, 5)]
    return Storyboard(concept_id=cid, hook_text="Hook", scenes=scenes, end_card_cta="Order", music_mood="upbeat")


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    """Stub every agent; scores: c01=9 (AI), c02=8 (AI), c03=7 (AI, over the cap), c04=3 (team), c05 IP-rejected."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", None)       # tests never message a real chat
    trends = [_trend(i) for i in range(1, 6)]
    concepts = [_concept(i) for i in range(1, 6)]
    verdicts = [_verdict("c01", 9), _verdict("c02", 8), _verdict("c03", 7), _verdict("c04", 3),
                _verdict("c05", 9, rejected=True)]
    calls = SimpleNamespace(renders=[], team_jobs=[], reviews={})

    monkeypatch.setattr(graph, "scout_trends", lambda **kw: SimpleNamespace(trends=trends, rejected=[]))
    monkeypatch.setattr(graph, "write_concepts", lambda t, **kw: SimpleNamespace(concepts=concepts, no_fit=[]))
    monkeypatch.setattr(graph, "judge_concepts", lambda c, **kw: SimpleNamespace(
        verdicts=verdicts, by_id=lambda: {v.concept_id: v for v in verdicts}))

    def produce(concept, trend, brand, client, emit, storyboard=None, visuals=None, avoid_media=None, notes=""):
        n = sum(r["cid"] == concept.concept_id for r in calls.renders) + 1
        calls.renders.append({"cid": concept.concept_id, "storyboard": storyboard, "avoid": set(avoid_media or ())})
        sb = storyboard or _sb(concept.concept_id)
        vis = [VisualAsset(scene_no=s.scene_no, path=f"/m/{concept.concept_id}_{n}_{s.scene_no}.jpg", kind="image",
                           source="pixabay") for s in sb.scenes]
        return ReelResult(concept_id=concept.concept_id, path=f"/r/{concept.concept_id}_v{n}.mp4", version=n,
                          duration_s=16, storyboard=sb, visuals=vis, voice_provider="kokoro")
    monkeypatch.setattr(graph, "produce_reel", produce)

    def team(jobs, **kw):
        calls.team_jobs.extend(jobs)
        scripts = [SimpleNamespace(concept_id=j.concept.concept_id, title=j.concept.title,
                                   fallback_reason=j.fallback_reason) for j in jobs]
        return TeamResult(scripts=scripts, pdfs={j.concept.concept_id: f"/p/{j.concept.concept_id}.pdf" for j in jobs})
    monkeypatch.setattr(graph, "write_team_scripts", team)
    monkeypatch.setattr(graph.db, "save_team_script", lambda run_id, s, pdf: 1)

    def set_reviews(per_concept):
        """per_concept: {cid: [report, report, ...]} consumed in order."""
        its = {k: iter(v) for k, v in per_concept.items()}
        import tools.review as rv
        monkeypatch.setattr(rv, "review_reel", lambda path, sb, client: next(its[path.split("/")[-1][:3]]))
    calls.set_reviews = set_reviews
    return calls


def _fix(scene=2):
    return ReviewIssue(scene_no=scene, problem="logo", fix="", action="replace_visual", new_value="ice cubes")


def _run(**kw):
    events = []
    state = graph.run_pipeline(emit=events.append, client=object(), **kw)
    return state, events


def test_full_run_routes_retries_and_falls_back(pipeline):
    # c01 passes after one fix; c02 fails three times → team fallback; c03 deferred by the cap of 2
    pipeline.set_reviews({"c01": [_report(False, [_fix()]), _report()],
                          "c02": [_report(False, [_fix()]), _report(False, [_fix(3)]), _report(False, [_fix()])]})
    state, events = _run(max_reels=2)
    s = graph.summarize(state)

    assert [r["cid"] for r in pipeline.renders] == ["c01", "c01", "c02", "c02", "c02"]
    assert pipeline.renders[1]["avoid"] == {"/m/c01_1_2.jpg"}            # failed scene's media avoided on retry
    assert s["ai_reels_ready"] == 1 and s["reels"] == {"c01": "/r/c01_v2.mp4"}
    assert s["ai_fallbacks"] == 1 and s["deferred"] == ["c03"]
    jobs = {j.concept.concept_id: j for j in pipeline.team_jobs}
    assert set(jobs) == {"c04", "c02"}                                    # team concept + AI fallback, one batch
    assert "3 attempt(s)" in jobs["c02"].fallback_reason and not jobs["c04"].fallback_reason
    assert "c05" not in jobs                                               # IP-rejected: never produced
    assert any("Feasibility Judge" in e or "Rendering the top" in e for e in events) and any("📥 Approval queue" in e for e in events)
    assert state["log"] == events                                          # every progress line lands in state

    with sqlite3.connect(config.DB_PATH) as conn:
        status, summary = conn.execute("SELECT status, summary FROM runs").fetchone()
        reels = conn.execute("SELECT concept_id, version, status FROM ai_reels ORDER BY id").fetchall()
        concept_status = dict(conn.execute("SELECT concept_id, status FROM concepts"))
    assert status == "success" and json.loads(summary)["ai_reels_ready"] == 1
    assert reels == [("c01", 1, "draft"), ("c01", 2, "pending_approval"),
                     ("c02", 1, "draft"), ("c02", 2, "draft"), ("c02", 3, "rejected")]
    assert concept_status["c01"] == "pending_approval" and concept_status["c03"] == "deferred"
    assert concept_status["c05"] == "rejected"


def test_review_outage_still_reaches_approval(pipeline, monkeypatch):
    import tools.review as rv
    monkeypatch.setattr(rv, "review_reel", lambda *a: (_ for _ in ()).throw(RuntimeError("429 quota")))
    state, _ = _run(max_reels=1)
    assert graph.summarize(state)["reels"] == {"c01": "/r/c01_v1.mp4"}
    assert len(pipeline.renders) == 1


def test_render_crash_falls_back_to_team(pipeline, monkeypatch):
    monkeypatch.setattr(graph, "produce_reel", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("ffmpeg died")))
    state, _ = _run(max_reels=1)
    jobs = {j.concept.concept_id: j for j in pipeline.team_jobs}
    assert "ffmpeg died" in jobs["c01"].fallback_reason
    assert any("ffmpeg died" in e for e in state["errors"])


def test_zero_reels_and_no_review(pipeline):
    state, _ = _run(max_reels=0, review=False)
    assert pipeline.renders == [] and graph.summarize(state)["deferred"] == ["c01", "c02", "c03"]


def test_writer_failure_finishes_run_as_failed(pipeline, monkeypatch):
    monkeypatch.setattr(graph, "write_concepts", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("quota")))
    state, events = _run()
    assert state["failed"] and pipeline.renders == [] and pipeline.team_jobs == []
    assert any("Content Writer could not finish" in e for e in events)
    with sqlite3.connect(config.DB_PATH) as conn:
        assert conn.execute("SELECT status FROM runs").fetchone()[0] == "failed"


def test_events_queue_receives_progress(pipeline):
    import queue
    q = queue.Queue()
    graph.run_pipeline(emit=lambda m: None, events=q, client=object(), max_reels=0)
    lines = []
    while not q.empty():
        lines.append(q.get())
    assert lines and lines[-1].startswith("📥 Approval queue")
