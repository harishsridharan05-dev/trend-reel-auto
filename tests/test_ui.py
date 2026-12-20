"""Milestone 8 tests: the UI data layer, approvals → calendar, scene regeneration, and every screen rendering."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

import config
import graph
from tests.test_graph import _report, pipeline  # noqa: F401 - fixture reused
from ui import actions, data

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def stored_run(pipeline):  # noqa: F811
    """A finished run in a temp DB: c01 reel passed after a fix, c02 fell back, c03 deferred, c04 team."""
    pipeline.set_reviews({"c01": [_report(False, [{"scene_no": 2, "problem": "logo", "fix": "",
                                                   "action": "replace_visual", "new_value": "ice"}]), _report()],
                          "c02": [_report(False)]})
    state = graph.run_pipeline(emit=lambda m: None, client=object(), max_reels=2)
    return state["run_id"], pipeline


def test_load_run_reads_everything_back(stored_run):
    run_id, _ = stored_run
    run = data.load_run(run_id)
    assert run.status == "success" and len(run.trends) == 5 and len(run.concepts) == 5
    assert [r.version for r in run.reels["c01"]] == [1, 2]
    assert run.reels["c01"][-1].status == "pending_approval" and run.reels["c01"][-1].review is not None
    assert run.concept_status["c03"] == "deferred" and run.verdicts["c05"].rejected
    assert run.log and run.log[-1].startswith("📥 Approval queue")
    assert data.pipeline_runs()[0]["id"] == run_id and data.latest_successful_run() == run_id


def test_override_route(stored_run):
    run_id, _ = stored_run
    data.override_route(run_id, "c04", "ai")
    v = data.load_run(run_id).verdicts["c04"]
    assert v.route == "ai" and v.overridden


def test_approval_lands_in_calendar_and_moves_status(stored_run):
    run_id, _ = stored_run
    reel = data.load_run(run_id).reels["c01"][-1]
    monday = date.today() - timedelta(days=date.today().weekday())
    day = monday + timedelta(days=2)
    data.decide("ai_reel", reel.id, "approved", "Priya", "looks good", day)
    items = data.calendar_items(monday)
    assert [(i.day, i.kind, i.concept_id, i.status, i.who) for i in items] == [(day, "ai", "c01", "approved", "Priya")]
    assert data.load_run(run_id).concept_status["c01"] == "approved"
    data.set_item_status("ai_reel", reel.id, "posted")
    assert data.calendar_items(monday)[0].status == "posted"
    data.decide("ai_reel", reel.id, "rejected", "Priya", "changed my mind")
    assert data.calendar_items(monday) == []                       # newest decision wins
    assert data.calendar_items(monday + timedelta(days=7)) == []


def test_urgency_countdown():
    from datetime import datetime
    start = datetime(2026, 1, 1, 10, 0)
    assert data.urgency_left(start.isoformat(), 24, now=start + timedelta(hours=6)) == pytest.approx(18)
    assert data.urgency_left(start.isoformat(), 2, now=start + timedelta(hours=3)) < 0


def test_regenerate_scene_keeps_other_scenes(stored_run, monkeypatch):
    run_id, calls = stored_run
    import tools.review as rv
    monkeypatch.setattr(actions, "produce_reel", graph.produce_reel)     # the stub installed by the fixture
    monkeypatch.setattr(actions, "load_brand", lambda: None)
    monkeypatch.setattr(actions, "GeminiClient", lambda: object())
    monkeypatch.setattr(rv, "review_reel", lambda p, sb, client: _report())
    seen = {}

    def produce(concept, trend, brand, client, emit, storyboard=None, visuals=None, avoid_media=None, notes=""):
        seen.update(storyboard=storyboard, visuals=visuals, avoid=avoid_media)
        return graph.produce_reel(concept, trend, brand, client, emit, storyboard, visuals, avoid_media)
    monkeypatch.setattr(actions, "produce_reel", produce)

    old = data.load_run(run_id).reels["c01"][-1]
    actions.regenerate_scene(lambda m: None, run_id, old.id, 3, "party lights")
    assert set(seen["visuals"]) == {1, 2, 4} and seen["avoid"] == {p.path for p in old.result.visuals
                                                                    if p.scene_no == 3}
    assert seen["storyboard"].scenes[2].stock_keywords == "party lights"
    versions = data.load_run(run_id).reels["c01"]
    assert versions[-1].status == "pending_approval" and versions[-2].status == "draft"   # old one superseded


def test_replay_needs_a_run(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "empty.db")
    from core import db
    db.init_db()
    with pytest.raises(RuntimeError, match="no saved run"):
        actions.replay_run(lambda m: None, 999)


def test_replay_streams_the_stored_log(stored_run):
    run_id, _ = stored_run
    lines = []
    actions.replay_run(lines.append, run_id, delay=0)
    assert lines[0].startswith("🎞️ Demo Cache Mode") and lines[-1].startswith("📥 Approval queue")


SCREENS = ["📡 Trend Radar", "💡 Concepts & Routing", "🎞️ AI Reel Studio", "🎬 Team Shoot Briefs",
           "🗓️ Content Calendar", "🏷️ Brand Setup"]


def _app():
    from streamlit.testing.v1 import AppTest
    return AppTest.from_file(str(ROOT / "app.py"), default_timeout=60)


def test_every_screen_renders_with_no_runs(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "fresh.db")
    at = _app().run()
    for page in SCREENS:
        at.sidebar.radio(key="page").set_value(page).run()
        assert not at.exception, (page, [e.value for e in at.exception])


def test_every_screen_renders_a_stored_run(stored_run, monkeypatch):
    run_id, _ = stored_run
    at = _app().run()
    for page in SCREENS:
        at.sidebar.radio(key="page").set_value(page).run()
        assert not at.exception, (page, [e.value for e in at.exception])
    at.sidebar.radio(key="page").set_value("💡 Concepts & Routing").run()
    assert any("Concept 1" in m.value for m in at.markdown)
