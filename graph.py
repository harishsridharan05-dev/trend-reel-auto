"""⑦ LangGraph pipeline: Trend Scout → Content Writer → Feasibility Judge → AI reels | team scripts → approval queue.

Run:  python graph.py --scan                    # full pipeline, prints a summary
      python graph.py --scan --max-reels 1      # render fewer AI reels
      python graph.py --scan --no-review        # skip the Gemini video self-review
      python graph.py --diagram                 # print the graph as Mermaid

Flow (conditional edges in brackets)::

    trend_scout → content_writer → feasibility_judge
        [route_after_judge]      → ai_reel_agent | team_script_agent | approval_queue
    ai_reel_agent → ai_review
        [route_after_ai_review]  → ai_reel_agent (fix + retry) | ai_done
    ai_done
        [route_after_ai_done]    → ai_reel_agent (next concept) | team_script_agent | approval_queue
    team_script_agent → approval_queue → END

AI concepts are produced one after another (rendering is CPU-bound, and free-tier
quotas favour fewer parallel calls). Team scripts, including fallbacks from
failed AI reels, are written in one batched call at the end.

Every node reports progress through ``emit`` (printed, or streamed by the UI
through ``events``) and appends the same lines to ``state["log"]``.
Nothing is ever posted: finished work waits in the approval queue.
"""
from __future__ import annotations

import argparse
import operator
import queue
import sys
import time
from typing import Annotated, Any, Callable, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

import config as settings
from agents.story_agent import judge_notes
from agents.ai_reel_agent import (MAX_REVIEW_RETRIES, ReelOutcome, ReviewAttempt, fallback_reason, plan_retry,
                                  produce_reel, review_step)
from agents.content_writer import write_concepts
from agents.feasibility_judge import judge_concepts
from agents.schemas import ContentConcept, NoFit, RejectedTrend, TeamScript, Trend, Verdict
from agents.team_script_agent import TeamJob, write_team_scripts
from agents.trend_scout import scout_trends
from core import db
from core.brand import BrandBrain, load_brand
from core.gemini_client import GeminiClient
from core.logging_setup import get_logger

log = get_logger(__name__)
Emit = Callable[[str], None]


# ── State ──────────────────────────────────────────────────

class ReelWork(TypedDict, total=False):
    """The AI concept being produced right now, and what its next render should change."""

    concept_id: str
    attempts: list[ReviewAttempt]
    retry: Any                      # RetryPlan for the next render, or None for the first one
    last: ReviewAttempt | None


class State(TypedDict, total=False):
    run_id: int
    brand: BrandBrain
    options: dict                   # use_grounding, review, max_reels
    trends: list[Trend]
    rejected_trends: list[RejectedTrend]
    no_fit: list[NoFit]
    concepts: list[ContentConcept]
    verdicts: dict[str, Verdict]
    ai_queue: list[str]             # AI concepts still to produce
    deferred: list[str]             # AI concepts over the per-run cap
    team_queue: list[TeamJob]       # team concepts + AI fallbacks
    current: ReelWork
    reel_outcomes: dict[str, ReelOutcome]
    team_scripts: dict[str, TeamScript]
    team_pdfs: dict[str, str]
    failed: bool
    log: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]


# ── helpers ────────────────────────────────────────────────

def _ctx(cfg: dict | None) -> tuple[GeminiClient, Emit]:
    c = (cfg or {}).get("configurable", {})
    return c["client"], c["emit"]


class _Collect:
    """An emit that also keeps the lines, so each node can return them into ``state['log']``."""

    def __init__(self, emit: Emit):
        self.emit, self.lines = emit, []

    def __call__(self, msg: str) -> None:
        self.lines.append(msg)
        self.emit(msg)


def _concept(state: State, cid: str) -> ContentConcept:
    return next(c for c in state["concepts"] if c.concept_id == cid)


def _trend(state: State, concept: ContentConcept) -> Trend | None:
    return next((t for t in state.get("trends", []) if t.id == concept.trend_id), None)


def _plain(exc: Exception) -> str:
    from core.errors import friendly_error

    return friendly_error(exc)


# ── Nodes ──────────────────────────────────────────────────

def trend_scout(state: State, config: RunnableConfig) -> dict:
    client, emit = _ctx(config)
    out = _Collect(emit)
    try:
        res = scout_trends(brand=state["brand"], client=client, emit=out,
                           use_grounding=state["options"].get("use_grounding", True))
    except Exception as exc:  # noqa: BLE001
        msg = f"Trend Scout could not finish: {_plain(exc)}"
        out(f"❌ {msg}")
        return {"failed": True, "errors": [msg], "log": out.lines, "trends": [], "rejected_trends": []}
    db.save_trends(state["run_id"], res.trends, res.rejected)
    return {"trends": res.trends, "rejected_trends": res.rejected, "log": out.lines}


def content_writer(state: State, config: RunnableConfig) -> dict:
    client, emit = _ctx(config)
    out = _Collect(emit)
    if state.get("failed") or not state.get("trends"):
        return {"concepts": [], "no_fit": [], "log": out.lines}
    try:
        res = write_concepts(state["trends"], brand=state["brand"], client=client, emit=out)
    except Exception as exc:  # noqa: BLE001
        msg = f"Content Writer could not finish: {_plain(exc)}"
        out(f"❌ {msg}")
        return {"failed": True, "errors": [msg], "log": out.lines, "concepts": [], "no_fit": []}
    db.mark_no_fit(state["run_id"], res.no_fit)
    return {"concepts": res.concepts, "no_fit": res.no_fit, "log": out.lines}


def feasibility_judge(state: State, config: RunnableConfig) -> dict:
    client, emit = _ctx(config)
    out = _Collect(emit)
    concepts = state.get("concepts", [])
    if state.get("failed") or not concepts:
        return {"verdicts": {}, "ai_queue": [], "deferred": [], "team_queue": [], "log": out.lines}
    try:
        res = judge_concepts(concepts, client=client, emit=out)
    except Exception as exc:  # noqa: BLE001
        msg = f"Feasibility Judge could not finish: {_plain(exc)}"
        out(f"❌ {msg}")
        return {"failed": True, "errors": [msg], "log": out.lines, "verdicts": {}, "ai_queue": [],
                "deferred": [], "team_queue": []}
    verdicts = res.by_id()
    db.save_concepts(state["run_id"], concepts, res.verdicts)

    ai = sorted((c for c in concepts if verdicts[c.concept_id].route == "ai" and not verdicts[c.concept_id].rejected),
                key=lambda c: (-verdicts[c.concept_id].average, c.concept_id))
    cap = max(0, int(state["options"].get("max_reels", config_max_reels())))
    ai_queue = [c.concept_id for c in ai[:cap]]
    deferred = [c.concept_id for c in ai[cap:]]
    team = [TeamJob(concept=c, verdict=verdicts[c.concept_id], trend=_trend(state, c))
            for c in concepts if verdicts[c.concept_id].route == "human" and not verdicts[c.concept_id].rejected]
    for cid in deferred:
        db.set_concept_status(state["run_id"], cid, "deferred")
    if deferred:
        out(f"   ⏸️ Rendering the top {len(ai_queue)} AI reel(s) now; deferred: {', '.join(deferred)} "
            f"(MAX_AI_REELS_PER_RUN={cap})")
    return {"verdicts": verdicts, "ai_queue": ai_queue, "deferred": deferred, "team_queue": team, "log": out.lines}


def ai_reel_agent(state: State, config: RunnableConfig) -> dict:
    """Render one version of the current AI concept (first render, or a fix after a failed review)."""
    client, emit = _ctx(config)
    out = _Collect(emit)
    work: ReelWork = dict(state.get("current") or {})
    if not work.get("concept_id"):
        work = {"concept_id": state["ai_queue"][0], "attempts": [], "retry": None, "last": None}
    concept = _concept(state, work["concept_id"])
    plan = work.get("retry")
    if plan is None:
        out(f"🤖 AI Reel Producer: '{concept.title}' [{concept.concept_id}]")
    try:
        res = produce_reel(concept, _trend(state, concept), state["brand"], client, out,
                           storyboard=plan.storyboard if plan else None,
                           visuals=plan.visuals if plan else None,
                           avoid_media=plan.avoid if plan else None,
                           notes=judge_notes((state.get("verdicts") or {}).get(concept.concept_id)))
    except Exception as exc:  # noqa: BLE001 - a broken render falls back to the team, never stops the run
        msg = f"the AI reel could not be made ({_plain(exc)})"
        out(f"   ❌ {msg}")
        work["last"] = None
        work["error"] = msg
        return {"current": work, "log": out.lines, "errors": [f"{concept.concept_id}: {msg}"]}
    work["last"] = ReviewAttempt(res.version, res.path, None, False, [], res)
    work.pop("error", None)
    return {"current": work, "log": out.lines}


def ai_review(state: State, config: RunnableConfig) -> dict:
    """⑤ Self-review the version just rendered, and plan a fix if it failed."""
    from tools.review import review_reel

    client, emit = _ctx(config)
    out = _Collect(emit)
    work: ReelWork = dict(state["current"])
    if work.get("last") is None:          # render failed: nothing to review
        return {"current": work, "log": out.lines}
    res = work["last"].result
    if not state["options"].get("review", True):
        attempt = ReviewAttempt(res.version, res.path, None, True, ["self-review skipped (--no-review)"], res)
        out("   ⏭️ Self-review skipped")
    else:
        attempt = review_step(res, lambda path, sb: review_reel(path, sb, client), out)
    work["attempts"] = list(work.get("attempts", [])) + [attempt]
    work["last"] = attempt
    work["retry"] = None
    if not attempt.passed and len(work["attempts"]) <= MAX_REVIEW_RETRIES:
        plan = plan_retry(attempt, state["brand"], work.get("avoid"))
        if plan.changes:
            for c in plan.changes:
                out(f"   🔧 {c}")
            work["retry"], work["avoid"] = plan, plan.avoid
        else:
            out("   no automatic fix available")
    return {"current": work, "log": out.lines}


def ai_done(state: State, config: RunnableConfig) -> dict:
    """Close the current AI concept: save every version; queue a team script if it failed."""
    _, emit = _ctx(config)
    out = _Collect(emit)
    work = state["current"]
    cid = work["concept_id"]
    concept = _concept(state, cid)
    attempts: list[ReviewAttempt] = work.get("attempts", [])
    passed = bool(attempts) and attempts[-1].passed
    outcome = ReelOutcome(concept_id=cid, passed=passed, attempts=attempts)
    run_id = state["run_id"]
    for a in attempts:
        status = ("pending_approval" if passed else "rejected") if a is attempts[-1] else "draft"
        db.save_ai_reel(run_id, a.result, status=status,
                        review=a.report.model_dump(mode="json", by_alias=True) if a.report else {"note": a.reasons})
    team_queue = list(state.get("team_queue", []))
    if passed:
        db.set_concept_status(run_id, cid, "pending_approval")
        out(f"✅ '{concept.title}' → approval queue (v{attempts[-1].version}, AI label required when posting)")
    else:
        outcome.fallback_reason = work.get("error") and f"The AI reel could not be made: {work['error']}" \
            or fallback_reason(attempts)
        out(f"↩️ '{concept.title}' → team shoot instead: {outcome.fallback_reason}")
        team_queue.append(TeamJob(concept=concept, verdict=state["verdicts"][cid], trend=_trend(state, concept),
                                  fallback_reason=outcome.fallback_reason))
    outcomes = dict(state.get("reel_outcomes", {}))
    outcomes[cid] = outcome
    return {"reel_outcomes": outcomes, "ai_queue": state["ai_queue"][1:], "current": {},
            "team_queue": team_queue, "log": out.lines}


def team_script_agent(state: State, config: RunnableConfig) -> dict:
    client, emit = _ctx(config)
    out = _Collect(emit)
    jobs = state.get("team_queue", [])
    try:
        res = write_team_scripts(jobs, brand=state["brand"], client=client, emit=out)
    except Exception as exc:  # noqa: BLE001
        msg = f"Team Script Writer could not finish: {_plain(exc)}"
        out(f"❌ {msg}")
        return {"errors": [msg], "log": out.lines, "team_scripts": {}, "team_pdfs": {}}
    for s in res.scripts:
        db.save_team_script(state["run_id"], s, res.pdfs.get(s.concept_id))
        db.set_concept_status(state["run_id"], s.concept_id, "pending_approval")
    errors = [f"{cid}: no call sheet came back" for cid in res.failed]
    return {"team_scripts": {s.concept_id: s for s in res.scripts}, "team_pdfs": res.pdfs,
            "errors": errors, "log": out.lines}


def approval_queue(state: State, config: RunnableConfig) -> dict:
    """Finish the run: everything produced is waiting for a human. Nothing is posted."""
    _, emit = _ctx(config)
    out = _Collect(emit)
    s = summarize(state)
    n_wait = s["ai_reels_ready"] + s["team_scripts"]
    out(f"📥 Approval queue: {n_wait} item(s) waiting for a human ({s['ai_reels_ready']} AI reel, "
        f"{s['team_scripts']} team brief). Nothing is posted automatically.")
    if state["options"].get("notify", True):
        _notify_telegram(s, out)
    status = "failed" if state.get("failed") else "success"
    db.finish_run(state["run_id"], status, s, list(state.get("log", [])) + out.lines)
    return {"log": out.lines}


def _notify_telegram(summary: dict, out: Emit) -> None:
    """Tell the allowed Telegram chats that items are waiting (only if Telegram is set up)."""
    from tools import telegram_approvals as tg

    if tg.configured():
        return
    try:
        tg.send_text(tg.run_summary_text(summary))
        out("📨 Telegram: sent the summary to the approvers (/pending shows the items)")
    except Exception as exc:  # noqa: BLE001 - a notification must never fail the run
        out(f"   ⚠️ Telegram summary not sent: {_plain(exc)}")


# ── Conditional edges ──────────────────────────────────────

def route_after_judge(state: State) -> str:
    if state.get("ai_queue"):
        return "ai_reel_agent"
    if state.get("team_queue"):
        return "team_script_agent"
    return "approval_queue"


def route_after_ai_review(state: State) -> str:
    """Retry while a fix is planned (≤ MAX_REVIEW_RETRIES); otherwise close the concept."""
    return "ai_reel_agent" if (state.get("current") or {}).get("retry") is not None else "ai_done"


def route_after_ai_done(state: State) -> str:
    return route_after_judge(state)


# ── Build and run ──────────────────────────────────────────

def config_max_reels() -> int:
    return settings.MAX_AI_REELS_PER_RUN


def build_graph():
    g = StateGraph(State)
    for name, fn in (("trend_scout", trend_scout), ("content_writer", content_writer),
                     ("feasibility_judge", feasibility_judge), ("ai_reel_agent", ai_reel_agent),
                     ("ai_review", ai_review), ("ai_done", ai_done), ("team_script_agent", team_script_agent),
                     ("approval_queue", approval_queue)):
        g.add_node(name, fn)
    g.add_edge(START, "trend_scout")
    g.add_edge("trend_scout", "content_writer")
    g.add_edge("content_writer", "feasibility_judge")
    branches = ["ai_reel_agent", "team_script_agent", "approval_queue"]
    g.add_conditional_edges("feasibility_judge", route_after_judge, branches)
    g.add_edge("ai_reel_agent", "ai_review")
    g.add_conditional_edges("ai_review", route_after_ai_review, ["ai_reel_agent", "ai_done"])
    g.add_conditional_edges("ai_done", route_after_ai_done, branches)
    g.add_edge("team_script_agent", "approval_queue")
    g.add_edge("approval_queue", END)
    return g.compile()


def summarize(state: State) -> dict:
    outcomes: dict[str, ReelOutcome] = state.get("reel_outcomes", {})
    verdicts: dict[str, Verdict] = state.get("verdicts", {})
    return {
        "trends": len(state.get("trends", [])),
        "trends_rejected": len(state.get("rejected_trends", [])),
        "no_fit": len(state.get("no_fit", [])),
        "concepts": len(state.get("concepts", [])),
        "routed_ai": sum(v.route == "ai" and not v.rejected for v in verdicts.values()),
        "routed_team": sum(v.route == "human" and not v.rejected for v in verdicts.values()),
        "rejected_ip": sum(v.rejected for v in verdicts.values()),
        "ai_reels_ready": sum(o.passed for o in outcomes.values()),
        "ai_fallbacks": sum(not o.passed for o in outcomes.values()),
        "deferred": list(state.get("deferred", [])),
        "team_scripts": len(state.get("team_scripts", {})),
        "reels": {cid: o.final.path for cid, o in outcomes.items() if o.passed and o.final},
        "pdfs": dict(state.get("team_pdfs", {})),
        "errors": list(state.get("errors", [])),
    }


def run_pipeline(emit: Emit | None = None, events: "queue.Queue[str] | None" = None,
                 client: GeminiClient | None = None, brand: BrandBrain | None = None,
                 use_grounding: bool = True, review: bool = True, max_reels: int | None = None,
                 notify: bool = True) -> State:
    """Run the whole graph once and return the final state. ``events`` receives every progress line (for the UI)."""
    settings.ensure_dirs()
    db.init_db()

    def _emit(msg: str) -> None:
        if events is not None:
            events.put(msg)
        (emit or (lambda m: log.info(m)))(msg)

    run_id = db.start_run()
    state: State = {"run_id": run_id, "brand": brand or load_brand(), "log": [], "errors": [],
                    "options": {"use_grounding": use_grounding, "review": review, "notify": notify,
                                "max_reels": settings.MAX_AI_REELS_PER_RUN if max_reels is None else max_reels}}
    cfg = {"configurable": {"client": client or GeminiClient(), "emit": _emit}, "recursion_limit": 100}
    try:
        return build_graph().invoke(state, cfg)
    except Exception as exc:  # noqa: BLE001 - always close the run with a readable reason
        msg = f"The pipeline stopped: {_plain(exc)}"
        _emit(f"❌ {msg}")
        db.finish_run(run_id, "failed", {"errors": [msg]}, [msg])
        raise


# ── CLI ────────────────────────────────────────────────────

def print_summary(state: State, seconds: float) -> None:
    s = summarize(state)
    concepts = {c.concept_id: c for c in state.get("concepts", [])}
    title = lambda cid: concepts[cid].title if cid in concepts else cid  # noqa: E731
    print("\n" + "═" * 78)
    print(f"TrendReel run {state['run_id']}  ·  {seconds / 60:.1f} min")
    print(f"  {s['trends']} trends ({s['trends_rejected']} unsafe dropped, {s['no_fit']} no product fit)"
          f" → {s['concepts']} concepts → 🤖 {s['routed_ai']} AI · 🎬 {s['routed_team']} team"
          + (f" · ⛔ {s['rejected_ip']} IP-rejected" if s["rejected_ip"] else ""))
    print("\n🤖 AI reels waiting for approval (AI label required when posting)")
    for cid, path in s["reels"].items() or [("", "")]:
        print(f"  {cid}  {title(cid)}\n       {path}" if cid else "  (none)")
    for cid, o in state.get("reel_outcomes", {}).items():
        if not o.passed:
            print(f"  ↩️ {cid}  {title(cid)} fell back to a team shoot: {o.fallback_reason}")
    if s["deferred"]:
        print(f"  ⏸️ deferred (over MAX_AI_REELS_PER_RUN): " + ", ".join(f"{c} {title(c)}" for c in s["deferred"]))
    print("\n🎬 Team briefs waiting for approval")
    for cid, sc in state.get("team_scripts", {}).items():
        tag = "  (fallback from AI)" if sc.fallback_reason else ""
        print(f"  {cid}  {sc.title}{tag}\n       {s['pdfs'].get(cid, '(no PDF)')}")
    if not state.get("team_scripts"):
        print("  (none)")
    if s["errors"]:
        print("\n⚠️  Problems")
        for e in s["errors"]:
            print(f"  • {e}")
    print("\nNothing has been posted. Approve items in the UI (Milestone 8) or Telegram (Milestone 9).")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="TrendReel Agent pipeline")
    p.add_argument("--scan", action="store_true", help="run the full pipeline")
    p.add_argument("--max-reels", type=int, default=None, help=f"AI reels to render (default "
                   f"{settings.MAX_AI_REELS_PER_RUN}, from MAX_AI_REELS_PER_RUN)")
    p.add_argument("--no-review", action="store_true", help="skip the Gemini video self-review")
    p.add_argument("--no-grounding", action="store_true", help="don't try Google Search grounding")
    p.add_argument("--diagram", action="store_true", help="print the graph as Mermaid and exit")
    p.add_argument("--replay", action="store_true",
                   help="Demo Cache Mode: replay the last successful run from the database (no API calls)")
    args = p.parse_args(argv)
    if args.diagram:
        print(build_graph().get_graph().draw_mermaid())
        return 0
    if args.replay or (args.scan and settings.DEMO_CACHE):
        return replay_cli()
    if not args.scan:
        p.print_help()
        return 0
    t0 = time.perf_counter()
    try:
        state = run_pipeline(emit=print, use_grounding=not args.no_grounding, review=not args.no_review,
                             max_reels=args.max_reels)
    except Exception:  # noqa: BLE001 - message already shown
        return 1
    print_summary(state, time.perf_counter() - t0)
    return 1 if state.get("failed") else 0


def replay_cli(delay: float = 0.04) -> int:
    """Print the last successful run's feed and results again. Works with no quota left."""
    from ui import data

    settings.ensure_dirs()
    db.init_db()
    rid = data.latest_successful_run()
    run = data.load_run(rid) if rid else None
    if not run:
        print("❌ There is no saved run to replay yet. Run `python graph.py --scan` once with DEMO_CACHE off.")
        return 1
    print(f"🎞️ Demo Cache Mode: replaying run {rid} from {run.started_at[:16].replace('T', ' ')} (no API calls)\n")
    for line in run.log:
        print(line)
        time.sleep(delay)
    s = run.summary
    print("\n" + "═" * 78)
    print(f"TrendReel run {rid} (replay)")
    print(f"  {s.get('trends', 0)} trends → {s.get('concepts', 0)} concepts → 🤖 {s.get('routed_ai', 0)} AI · "
          f"🎬 {s.get('routed_team', 0)} team")
    for cid, path in (s.get("reels") or {}).items():
        print(f"  🤖 {cid}  {path}")
    for cid, path in (s.get("pdfs") or {}).items():
        print(f"  🎬 {cid}  {path}")
    print("\nOpen the UI (streamlit run app.py) to review and approve. Nothing has been posted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
