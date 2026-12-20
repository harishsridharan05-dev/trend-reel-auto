"""List the AI video clips a reel needs, or add a finished clip to the inbox.

Use this when AI video is made outside the app, e.g. through the ElevenLabs
connection in a Claude chat (works on the Starter plan) or the ElevenLabs web app.

Run:  python -m scripts.clip_jobs --concept c07          # list clips, write outputs/clip_jobs/c07.json
      python -m scripts.clip_jobs --add c07_s1_1a2b3c4d ~/Downloads/clip.mp4
Then render:  python -m scripts.ai_reel --concept c07
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import config
from core.errors import friendly_error
from tools import clip_inbox


def list_jobs(concept_id: str) -> int:
    from agents.ai_reel_agent import plan_storyboard
    from core.brand import load_brand
    from core.gemini_client import GeminiClient
    from scripts.concepts import plan

    client = GeminiClient()
    scout, writer, judge = plan(client)
    concept = next((c for c in writer.concepts if c.concept_id == concept_id), None)
    if concept is None:
        print(f"No concept {concept_id} today. Run python -m scripts.concepts to see today's concepts.")
        return 1
    trend = {t.id: t for t in scout.trends}.get(concept.trend_id)
    from agents.story_agent import judge_notes

    storyboard, warn = plan_storyboard(concept, trend, load_brand(), client, emit=print,
                                       notes=judge_notes(judge.by_id().get(concept_id)))
    for w in warn:
        print(f"⚠️  {w}")
    path, jobs = clip_inbox.export_jobs(concept_id, storyboard)
    kind = "story shots with dialogue" if storyboard.style == "story" else "montage clips, no audio"
    print(f"\n🎬 {concept.title}: {len(jobs)} AI clip(s) · 9:16 · {kind}\n")
    for j in jobs:
        mark = "✅ ready  " if j.status == "ready" else "⏳ missing"
        chain = f" (starts from the end of {j.start_from})" if j.start_from else ""
        print(f"{mark} shot {j.scene_no}  job {j.job_id}  {j.duration_secs}s{chain}")
    print(f"Clip list (with full prompts): {path}")
    print(f"Save each finished clip as {clip_inbox.CLIPS_DIR}/<job id>.mp4, "
          f"or run: python -m scripts.clip_jobs --add <job id> <file.mp4>")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="AI clip inbox for reels.")
    p.add_argument("--concept", help="concept id, e.g. c07")
    p.add_argument("--add", nargs=2, metavar=("JOB_ID", "FILE"), help="copy a finished MP4 into the inbox")
    args = p.parse_args(argv)
    config.ensure_dirs()
    try:
        if args.add:
            dest = clip_inbox.add_clip(args.add[0], Path(args.add[1]).expanduser())
            print(f"✅ Added {dest}")
            return 0
        if args.concept:
            return list_jobs(args.concept)
        p.print_help()
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"❌ {friendly_error(exc)}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
