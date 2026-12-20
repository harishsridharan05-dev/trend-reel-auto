"""Milestone 3: Trend Scout → Content Writer → Feasibility Judge, printed in the terminal.

Run:  python -m scripts.concepts
Trend sources and Gemini answers are cached for the day, so re-running is free.
"""
from __future__ import annotations

import argparse
import sys

import config
from agents.content_writer import write_concepts
from agents.feasibility_judge import AI_MIN_AVERAGE, AI_MIN_SCORE, judge_concepts
from agents.schemas import SCORE_FIELDS
from agents.trend_scout import scout_trends
from core import db
from core.errors import friendly_error
from core.gemini_client import GeminiClient

_SHORT = {"visual_generability": "visuals", "human_independence": "no humans", "trend_format_match": "format",
          "brand_accuracy": "brand", "authenticity_ok": "authentic"}


def _bar(n: int) -> str:
    return "█" * n + "·" * (10 - n)


def plan(client: GeminiClient, emit=print, use_grounding: bool = True):
    """Run Trend Scout → Content Writer → Feasibility Judge (all cached for the day)."""
    scout = scout_trends(client=client, emit=emit, use_grounding=use_grounding)
    writer = write_concepts(scout.trends, client=client, emit=emit)
    judge = judge_concepts(writer.concepts, client=client, emit=emit)
    return scout, writer, judge


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--no-grounding", action="store_true")
    args = p.parse_args(argv)
    config.ensure_dirs()
    client = GeminiClient()

    try:
        scout, writer, judge = plan(client, use_grounding=not args.no_grounding)
    except Exception as exc:  # noqa: BLE001 - plain-English failure for the CLI
        print(f"\n❌ Could not finish: {friendly_error(exc)}")
        return 1

    trends = {t.id: t for t in scout.trends}
    verdicts = judge.by_id()
    print(f"\nRouting rule (in code): 🤖 AI only if average ≥ {AI_MIN_AVERAGE:g} and every score ≥ {AI_MIN_SCORE}\n")
    for c in writer.concepts:
        v = verdicts[c.concept_id]
        badge = "⛔ REJECTED (IP)" if v.rejected else ("🤖 AI REEL" if v.route == "ai" else "🎬 TEAM SHOOT")
        print("─" * 78)
        print(f"[{c.concept_id}] {c.title}   {badge}   avg {v.average:.1f} · min {v.minimum}")
        print(f"  trend:   {trends[c.trend_id].name}")
        print(f"  pitch:   {c.one_line_pitch}")
        print(f"  product: {c.product_tie_in}")
        for i, beat in enumerate(c.scene_outline, start=1):
            print(f"    {i}. {beat}")
        if c.offer:
            print(f"  offer:   {c.offer}")
        for f in SCORE_FIELDS:
            n = getattr(v.scores, f)
            print(f"    {_SHORT[f]:10s} {_bar(n)} {n}")
        print(f"  why:     {v.reason}")
        if v.blocking_issue and v.blocking_issue.lower() != "none":
            print(f"  blocker: {v.blocking_issue}")
        if v.ai_adaptation_tip:
            print(f"  AI tip:  {v.ai_adaptation_tip}")
        if v.ip_risk:
            print(f"  IP:      {v.ip_note}")
    print("─" * 78)

    if writer.no_fit:
        print(f"\nTrends with no natural product fit ({len(writer.no_fit)})")
        for nf in writer.no_fit:
            print(f"  ✗ {trends[nf.trend_id].name}: {nf.reason}")
    if writer.offers_removed:
        print(f"\nInvented offers removed ({len(writer.offers_removed)})")
        for o in writer.offers_removed:
            print(f"  ✂ {o}")

    n_ai = sum(v.route == "ai" and not v.rejected for v in judge.verdicts)
    n_rej = sum(v.rejected for v in judge.verdicts)
    print(f"\nSummary: {len(scout.trends)} trends → {len(writer.concepts)} concepts → "
          f"{n_ai} AI reel · {len(judge.verdicts) - n_ai - n_rej} team shoot · {n_rej} rejected")

    run_id = db.start_run()
    db.save_trends(run_id, scout.trends, scout.rejected)
    db.mark_no_fit(run_id, writer.no_fit)
    db.save_concepts(run_id, writer.concepts, judge.verdicts)
    db.finish_run(run_id, "concepts_only", {"trends": len(scout.trends), "concepts": len(writer.concepts),
                                            "ai": n_ai, "rejected": n_rej}, [])
    print(f"Saved to the database (run {run_id}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
