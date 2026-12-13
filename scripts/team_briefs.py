"""Milestone 4: write shoot-ready call sheets (+ PDFs) for concepts routed to the team.

Run:  python -m scripts.team_briefs            # every team-routed concept
      python -m scripts.team_briefs --concept c02
Earlier steps are cached for the day, so only the script-writing calls are new.
"""
from __future__ import annotations

import argparse
import sys

import config
from agents.schemas import TeamScript
from agents.team_script_agent import TeamJob, write_team_scripts
from core import db
from core.errors import friendly_error
from core.gemini_client import GeminiClient
from scripts.concepts import plan


def print_call_sheet(s: TeamScript, pdf: str | None) -> None:
    print("═" * 78)
    print(f"🎬 {s.title}  [{s.concept_id}]  ·  {s.duration_s}s  ·  {s.location_in_office}")
    print(f"   {s.one_line_pitch}")
    print(f"\nHOOK (first 2s): {s.hook.first_2s}")
    print(f"   on screen: “{s.hook.on_screen_text}”")
    print("\nCAST")
    for m in s.cast:
        print(f"   {m.name:8s} {m.role}  ({m.why})")
    print("\nSHOT LIST")
    for sh in s.shot_list:
        print(f"   {sh.timestamp:11s} {sh.shot:22.22s} {sh.who:14.14s} {sh.action}")
        if sh.dialogue_or_text and sh.dialogue_or_text != "-":
            print(f"   {'':11s} ↳ {sh.dialogue_or_text}")
    print(f"\nPROPS: {', '.join(s.props)}")
    print(f"AUDIO: {s.audio_suggestion}")
    print(f"\nCAPTION: {s.caption}")
    print(f"   {' '.join(s.hashtags)}")
    print(f"CTA: {s.cta}" + (f"   ·   OFFER: {s.offer}" if s.offer else ""))
    print(f"POST: {s.best_post_time}")
    print("\nDON'T DO")
    for d in s.dont_do:
        print(f"   × {d}")
    if s.ai_alternative:
        print(f"\nAI ALTERNATIVE: {s.ai_alternative}")
    for f in s.safety_flags:
        print(f"⚠️  safety: {f}")
    print(f"\n📄 PDF: {pdf or 'not created'}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Write team call sheets and PDFs.")
    p.add_argument("--concept", help="only this concept id (e.g. c02); may be an AI-routed one")
    args = p.parse_args(argv)
    config.ensure_dirs()
    client = GeminiClient()
    try:
        scout, writer, judge = plan(client)
        trends = {t.id: t for t in scout.trends}
        verdicts = judge.by_id()
        jobs = []
        for c in writer.concepts:
            v = verdicts[c.concept_id]
            if v.rejected:
                continue
            if args.concept:
                if c.concept_id != args.concept:
                    continue
            elif v.route != "human":
                continue
            jobs.append(TeamJob(concept=c, verdict=v, trend=trends.get(c.trend_id)))
        if not jobs:
            print("\nNo matching team-routed concepts today.")
            return 0
        res = write_team_scripts(jobs, client=client, emit=print)
    except Exception as exc:  # noqa: BLE001 - plain-English failure for the CLI
        print(f"\n❌ Could not finish: {friendly_error(exc)}")
        return 1

    run_id = db.start_run()
    for s in res.scripts:
        print_call_sheet(s, res.pdfs.get(s.concept_id))
        db.save_team_script(run_id, s, res.pdfs.get(s.concept_id))
    db.finish_run(run_id, "team_scripts_only", {"scripts": len(res.scripts), "failed": res.failed}, [])
    if res.failed:
        print(f"\n⚠️  No call sheet came back for: {', '.join(res.failed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
