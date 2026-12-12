"""Milestone 5: produce one AI reel MP4 for an AI-routed concept.

Run:  python -m scripts.ai_reel                 # first AI-routed concept today
      python -m scripts.ai_reel --concept c04
"""
from __future__ import annotations

import argparse
import sys

import config
from agents.ai_reel_agent import produce_reel
from core import db
from core.gemini_client import GeminiClient
from scripts.concepts import plan


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Produce one AI reel.")
    p.add_argument("--concept", help="concept id, e.g. c04 (default: first AI-routed concept)")
    args = p.parse_args(argv)
    config.ensure_dirs()
    client = GeminiClient()
    try:
        scout, writer, judge = plan(client)
        verdicts = judge.by_id()
        trends = {t.id: t for t in scout.trends}
        pool = [c for c in writer.concepts if not verdicts[c.concept_id].rejected]
        if args.concept:
            pool = [c for c in pool if c.concept_id == args.concept]
        else:
            pool = [c for c in pool if verdicts[c.concept_id].route == "ai"]
        if not pool:
            print("\nNo matching AI-routed concept today.")
            return 0
        concept = pool[0]
        res = produce_reel(concept, trend=trends.get(concept.trend_id), client=client, emit=print)
    except Exception as exc:  # noqa: BLE001 - plain-English failure for the CLI
        print(f"\n❌ Could not make the reel: {str(exc)[:300]}")
        return 1

    sb = res.storyboard
    print("\n" + "═" * 78)
    print(f"🤖 {concept.title}  [{concept.concept_id}]  ·  {res.duration_s:.1f}s  ·  voice: {res.voice_provider}")
    print(f"   hook: “{sb.hook_text}”   end card: “{sb.end_card_cta}”   mood: {sb.music_mood}")
    for s, v in zip(sb.scenes, res.visuals):
        print(f"   {s.scene_no}. {s.duration_s:4.1f}s  {v.source:8s} {v.kind:5s} {s.camera_motion:9s} "
              f"VO: {s.voiceover_line}")
        if s.on_screen_text:
            print(f"      {'':36s}text: {s.on_screen_text}")
        if s.show_product:
            print(f"      {'':36s}product: {s.product_image_key}")
    for w in res.warnings:
        print(f"⚠️  {w}")
    print(f"🏷️  AI label required when posting (ai_generated = true)")
    print(f"🎥 {res.path}")
    run_id = db.start_run()
    db.save_ai_reel(run_id, res)
    db.finish_run(run_id, "ai_reel_only", {"concept": concept.concept_id, "path": res.path}, [])
    return 0


if __name__ == "__main__":
    sys.exit(main())
