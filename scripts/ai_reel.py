"""Milestones 5-6: produce an AI reel with captions + music, self-review it, fix and retry, or fall back.

Run:  python -m scripts.ai_reel                 # first AI-routed concept today
      python -m scripts.ai_reel --concept c04
      python -m scripts.ai_reel --no-review     # skip the Gemini video review
"""
from __future__ import annotations

import argparse
import sys

import config
from agents.ai_reel_agent import ReelOutcome, produce_reel, produce_with_review
from agents.team_script_agent import TeamJob, write_team_scripts
from core import db
from core.errors import friendly_error
from core.gemini_client import GeminiClient
from agents.story_agent import judge_notes
from scripts.concepts import plan


def print_outcome(title: str, outcome: ReelOutcome) -> None:
    print("\n" + "═" * 78)
    for a in outcome.attempts:
        r = a.report
        verdict = "✅ PASS" if a.passed else "❌ FAIL"
        print(f"v{a.version}  {verdict}  {a.path}")
        if r:
            checks = {"hook ≤2s": r.hook_lands_in_2s, "product": r.product_visible, "captions": r.captions_readable,
                      "pacing": r.pacing_ok, "tone": r.brand_tone_match,
                      "no 3rd-party brands": not r.third_party_branding_visible}
            print("     " + "  ".join(f"{'✓' if ok else '✗'} {k}" for k, ok in checks.items())
                  + f"  · quality {r.visual_quality}/10")
            for i in r.issues:
                print(f"     • scene {i.scene_no}: {i.problem}  → {i.action}"
                      + (f" “{i.new_value}”" if i.new_value else ""))
            if r.summary:
                print(f"     “{r.summary}”")
        if not a.passed and a.reasons:
            print(f"     why it failed: {'; '.join(a.reasons)}")
    final = outcome.final
    if outcome.passed and final:
        res = final.result
        print(f"\n🤖 {title} → approval queue · {res.duration_s:.1f}s · voice: {res.voice_provider}")
        for w in res.warnings:
            print(f"⚠️  {w}")
        print("🏷️  AI label required when posting (ai_generated = true)")
        print(f"🎥 {final.path}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Produce and self-review one AI reel.")
    p.add_argument("--concept", help="concept id, e.g. c04 (default: first AI-routed concept)")
    p.add_argument("--no-review", action="store_true", help="skip the self-review step")
    p.add_argument("--override", action="store_true",
                   help="produce the named --concept even if the Judge rejected it (a person's decision, logged)")
    args = p.parse_args(argv)
    config.ensure_dirs()
    client = GeminiClient()
    try:
        scout, writer, judge = plan(client)
        verdicts = judge.by_id()
        trends = {t.id: t for t in scout.trends}
        pool = [c for c in writer.concepts if not verdicts[c.concept_id].rejected
                or (args.override and c.concept_id == args.concept)]
        if args.override and args.concept and verdicts.get(args.concept) and verdicts[args.concept].rejected:
            print(f"⚠️  Override: producing {args.concept} although the Judge rejected it "
                  f"({verdicts[args.concept].ip_note or verdicts[args.concept].reason})")
        pool = [c for c in pool if c.concept_id == args.concept] if args.concept else \
               [c for c in pool if verdicts[c.concept_id].route == "ai"]
        if not pool:
            print("\nNo matching AI-routed concept today.")
            return 0
        concept = pool[0]
        trend = trends.get(concept.trend_id)
        if args.no_review:
            res = produce_reel(concept, trend=trend, client=client, emit=print,
                               notes=judge_notes(verdicts.get(concept.concept_id)))
            run_id = db.start_run()
            db.save_ai_reel(run_id, res, status="pending_approval")
            db.finish_run(run_id, "ai_reel_only", {"concept": concept.concept_id, "path": res.path}, [])
            print(f"\n🎥 {res.path}  (not self-reviewed)")
            return 0
        outcome = produce_with_review(concept, trend=trend, client=client, emit=print,
                                      notes=judge_notes(verdicts.get(concept.concept_id)))
    except Exception as exc:  # noqa: BLE001 - plain-English failure for the CLI
        print(f"\n❌ Could not make the reel: {friendly_error(exc)}")
        return 1

    print_outcome(concept.title, outcome)
    run_id = db.start_run()
    for a in outcome.attempts:
        last = a is outcome.final
        status = ("pending_approval" if outcome.passed else "rejected") if last else "draft"
        db.save_ai_reel(run_id, a.result, status=status,
                        review=a.report.model_dump(mode="json", by_alias=True) if a.report else {"skipped": a.reasons})
    summary = {"concept": concept.concept_id, "passed": outcome.passed, "versions": len(outcome.attempts)}
    if not outcome.passed:
        team = write_team_scripts([TeamJob(concept=concept, verdict=verdicts[concept.concept_id], trend=trend,
                                           fallback_reason=outcome.fallback_reason)], client=client, emit=print)
        for s in team.scripts:
            db.save_team_script(run_id, s, team.pdfs.get(s.concept_id))
            print(f"\n🎬 Fallback team call sheet: {team.pdfs.get(s.concept_id, '(PDF not created)')}")
        summary["fallback"] = outcome.fallback_reason
    db.finish_run(run_id, "ai_reel_only", summary, [])
    return 0


if __name__ == "__main__":
    sys.exit(main())
