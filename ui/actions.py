"""Work the UI buttons start. Each function takes ``emit`` and runs inside a background Job."""
from __future__ import annotations

import time
from typing import Callable

import config
from agents.ai_reel_agent import ReelOutcome, ReviewAttempt, produce_reel, produce_with_review, review_step
from agents.team_script_agent import TeamJob, write_team_scripts
from core import db
from core.brand import load_brand
from core.gemini_client import GeminiClient
from ui import data

Emit = Callable[[str], None]


def full_scan(emit: Emit, max_reels: int, review: bool, use_grounding: bool) -> int:
    """The whole LangGraph pipeline. Returns the new run id."""
    from graph import run_pipeline

    state = run_pipeline(emit=emit, max_reels=max_reels, review=review, use_grounding=use_grounding)
    return state["run_id"]


def replay_run(emit: Emit, run_id: int, delay: float = 0.06) -> int:
    """Demo Cache Mode: replay a stored run's progress feed. No API calls, no rendering."""
    run = data.load_run(run_id)
    if not run:
        raise RuntimeError("There is no saved run to replay yet. Turn Demo Cache Mode off and run one live scan.")
    emit(f"🎞️ Demo Cache Mode: replaying run {run_id} from {run.started_at[:16].replace('T', ' ')}")
    for line in run.log:
        emit(line)
        time.sleep(delay)
    return run_id


def save_outcome(run_id: int, outcome: ReelOutcome) -> None:
    for a in outcome.attempts:
        status = ("pending_approval" if outcome.passed else "rejected") if a is outcome.attempts[-1] else "draft"
        db.save_ai_reel(run_id, a.result, status=status,
                        review=a.report.model_dump(mode="json", by_alias=True) if a.report else {"note": a.reasons})
    db.set_concept_status(run_id, outcome.concept_id, "pending_approval" if outcome.passed else "draft")


def produce_ai_reel(emit: Emit, run_id: int, concept_id: str) -> None:
    """Render (and self-review) one concept: a deferred one, or one manually routed to AI."""
    run = data.load_run(run_id)
    concept = run.concept(concept_id)
    client = GeminiClient()
    from agents.story_agent import judge_notes
    outcome = produce_with_review(concept, trend=run.trend(concept.trend_id), client=client, emit=emit,
                                  notes=judge_notes(run.verdicts.get(concept_id)))
    save_outcome(run_id, outcome)
    if outcome.passed:
        emit(f"✅ '{concept.title}' → approval queue")
    else:
        emit(f"↩️ Writing a team brief instead: {outcome.fallback_reason}")
        team_brief(emit, run_id, concept_id, fallback_reason=outcome.fallback_reason, client=client)


def team_brief(emit: Emit, run_id: int, concept_id: str, fallback_reason: str = "",
               client: GeminiClient | None = None) -> None:
    run = data.load_run(run_id)
    concept = run.concept(concept_id)
    job = TeamJob(concept=concept, verdict=run.verdicts[concept_id], trend=run.trend(concept.trend_id),
                  fallback_reason=fallback_reason)
    res = write_team_scripts([job], client=client or GeminiClient(), emit=emit)
    for s in res.scripts:
        db.save_team_script(run_id, s, res.pdfs.get(s.concept_id))
        db.set_concept_status(run_id, s.concept_id, "pending_approval")
    if res.failed:
        raise RuntimeError("Gemini didn't return a call sheet. Try again in a minute.")


def regenerate_scene(emit: Emit, run_id: int, reel_id: int, scene_no: int, keywords: str = "") -> None:
    """Fetch a different visual for one scene, re-render, and self-review the new version."""
    from tools.review import review_reel

    run = data.load_run(run_id)
    row = next(r for rows in run.reels.values() for r in rows if r.id == reel_id)
    res = row.result
    concept = run.concept(row.concept_id)
    scenes = []
    for s in res.storyboard.scenes:
        if s.scene_no == scene_no and s.visual_source == "ai_video":
            hint = keywords.strip()[:160]          # a new AI clip, steered by the note if given
            s = s.model_copy(update={"video_prompt": f"{s.video_prompt} {hint}".strip() if hint else s.video_prompt})
        elif s.scene_no == scene_no:
            s = s.model_copy(update={"visual_source": "stock", "stock_keywords": keywords.strip()[:60] or s.stock_keywords})
        scenes.append(s)
    sb = res.storyboard.model_copy(update={"scenes": scenes})
    keep = {v.scene_no: v for v in res.visuals if v.scene_no != scene_no}
    avoid = {v.path for v in res.visuals if v.scene_no == scene_no}
    emit(f"🔁 Regenerating scene {scene_no} of '{concept.title}'…")
    from tools import elevenlabs as el
    el.ClipBudget.reset(concept.concept_id)     # one new clip at most: only this scene is regenerated
    client = GeminiClient()
    new = produce_reel(concept, run.trend(concept.trend_id), load_brand(), client, emit,
                       storyboard=sb, visuals=keep, avoid_media=avoid)
    attempt: ReviewAttempt = review_step(new, lambda p, s: review_reel(p, s, client), emit)
    with db.connect() as conn:   # the old version is superseded
        conn.execute("UPDATE ai_reels SET status = 'draft' WHERE id = ? AND status = 'pending_approval'", (reel_id,))
    db.save_ai_reel(run_id, new, status="pending_approval" if attempt.passed else "draft",
                    review=attempt.report.model_dump(mode="json", by_alias=True) if attempt.report
                    else {"note": attempt.reasons})
    db.set_concept_status(run_id, row.concept_id, "pending_approval")
    emit(f"{'✅' if attempt.passed else '⚠️'} New version v{new.version} ready"
         + ("" if attempt.passed else " (the self-review still has notes; check before approving)"))


def scan_defaults() -> dict:
    return {"max_reels": config.MAX_AI_REELS_PER_RUN}
