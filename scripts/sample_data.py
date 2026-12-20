"""Sample outputs: export a finished run into samples/, or load it into the database.

    python -m scripts.sample_data load            # fresh install: makes Demo Cache Mode work at once
    python -m scripts.sample_data export --run 12 # (maintainers) refresh samples/ from a real run

The sample holds the run's trends, concepts, judge scores, final AI reels (MP4), team
call sheets (PDF), storyboard thumbnails and the agent feed. Paths are stored relative
to the project folder so the sample works on any computer.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

import config
from agents.schemas import ReelResult
from core import db

SAMPLES = config.ROOT / "samples"
SAMPLE_JSON = SAMPLES / "run.json"
FINAL = ("pending_approval", "approved", "produced", "posted")


def _rel(p: Path) -> str:
    return p.resolve().relative_to(config.ROOT).as_posix()


def _thumb(src: str, kind: str, dest: Path) -> bool:
    """Small JPEG of a scene visual (first frame for videos)."""
    from PIL import Image

    s = Path(src)
    if not s.exists():
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        if kind == "video":
            import imageio_ffmpeg
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y", "-ss", "0.5", "-i", str(s),
                            "-frames:v", "1", "-vf", "scale=360:-2", str(dest)], check=True, timeout=60)
        else:
            im = Image.open(s).convert("RGB")
            im.thumbnail((360, 640))
            im.save(dest, quality=82)
        return True
    except Exception:  # noqa: BLE001 - a missing thumbnail is cosmetic
        return False


def export(run_id: int) -> Path:
    """Copy one run's final outputs into samples/ and write samples/run.json."""
    with db.connect() as conn:
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not run or run["status"] != "success":
            raise SystemExit(f"Run {run_id} isn't a finished successful run.")
        trends = [dict(r) for r in conn.execute("SELECT id, name, data, rejected, reject_reason FROM trends "
                                                "WHERE run_id = ?", (run_id,))]
        concepts = [dict(r) for r in conn.execute("SELECT concept_id, trend_id, title, data, status FROM concepts "
                                                  "WHERE run_id = ?", (run_id,))]
        verdicts = [dict(r) for r in conn.execute("SELECT concept_id, route, scores, data, overridden FROM verdicts "
                                                  "WHERE run_id = ?", (run_id,))]
        reel_rows = conn.execute("SELECT * FROM ai_reels WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
        script_rows = conn.execute("SELECT * FROM team_scripts WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()

    if SAMPLES.exists():
        for sub in ("reels", "scripts", "thumbs"):
            shutil.rmtree(SAMPLES / sub, ignore_errors=True)
    final_reels: dict[str, dict] = {}
    for r in reel_rows:                       # the newest final version per concept
        if r["status"] in FINAL:
            final_reels[r["concept_id"]] = dict(r)
    reels = []
    for cid, r in final_reels.items():
        res = ReelResult.model_validate_json(r["storyboard"])
        dest = SAMPLES / "reels" / Path(r["path"]).name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(r["path"], dest)
        visuals = []
        for v in res.visuals:
            t = SAMPLES / "thumbs" / f"{cid}_v{res.version}_s{v.scene_no}.jpg"
            ok = _thumb(v.path, v.kind, t)
            visuals.append(v.model_copy(update={"path": _rel(t) if ok else "", "kind": "image"}))
        res = res.model_copy(update={"path": _rel(dest), "visuals": visuals})
        reels.append({"concept_id": cid, "version": r["version"], "storyboard": res.model_dump_json(),
                      "review_json": r["review_json"], "path": _rel(dest)})
    scripts: dict[str, dict] = {}
    for r in script_rows:
        scripts[r["concept_id"]] = dict(r)
    script_out = []
    for cid, r in scripts.items():
        pdf = None
        if r["pdf_path"] and Path(r["pdf_path"]).exists():
            dest = SAMPLES / "scripts" / Path(r["pdf_path"]).name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(r["pdf_path"], dest)
            pdf = _rel(dest)
        script_out.append({"concept_id": cid, "json": r["json"], "pdf_path": pdf, "fallback_reason": r["fallback_reason"]})

    summary = json.loads(run["summary"] or "{}")
    summary["reels"] = {x["concept_id"]: x["path"] for x in reels}
    summary["pdfs"] = {x["concept_id"]: x["pdf_path"] for x in script_out if x["pdf_path"]}
    payload = {"source_run": run_id, "started_at": run["started_at"], "summary": summary,
               "log": json.loads(run["log"] or "[]"), "trends": trends, "concepts": concepts,
               "verdicts": verdicts, "reels": reels, "scripts": script_out}
    SAMPLES.mkdir(exist_ok=True)
    SAMPLE_JSON.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    return SAMPLE_JSON


def _abs(rel: str | None) -> str | None:
    return str((config.ROOT / rel).resolve()) if rel else None


def load(force: bool = False) -> int:
    """Insert the sample run as a new successful run. Returns its run id."""
    if not SAMPLE_JSON.exists():
        raise SystemExit("samples/run.json is missing.")
    db.init_db()
    with db.connect() as conn:
        for r in conn.execute("SELECT id, summary FROM runs WHERE status = 'success'"):
            if '"sample": true' in (r["summary"] or "") and not force:
                print(f"The sample run is already loaded (run {r['id']}). Use --force to load another copy.")
                return int(r["id"])
    p = json.loads(SAMPLE_JSON.read_text(encoding="utf-8"))
    run_id = db.start_run()
    ts = db.now_iso()
    with db.connect() as conn:
        for t in p["trends"]:
            conn.execute("INSERT INTO trends (id, run_id, name, data, rejected, reject_reason, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", (t["id"], run_id, t["name"], t["data"], t["rejected"],
                                                          t["reject_reason"], ts))
        for c in p["concepts"]:
            status = "pending_approval" if c["status"] in FINAL else c["status"]
            conn.execute("INSERT INTO concepts (concept_id, run_id, trend_id, title, data, status, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", (c["concept_id"], run_id, c["trend_id"], c["title"],
                                                          c["data"], status, ts))
        for v in p["verdicts"]:
            conn.execute("INSERT INTO verdicts (concept_id, run_id, route, scores, data, overridden, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)", (v["concept_id"], run_id, v["route"], v["scores"], v["data"],
                                                          v["overridden"], ts))
        for r in p["reels"]:
            res = ReelResult.model_validate_json(r["storyboard"])
            res = res.model_copy(update={"path": _abs(res.path),
                                         "visuals": [v.model_copy(update={"path": _abs(v.path) or ""})
                                                     for v in res.visuals]})
            conn.execute("INSERT INTO ai_reels (run_id, concept_id, path, version, storyboard, review_json, status, "
                         "ai_generated, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending_approval', 1, ?)",
                         (run_id, r["concept_id"], _abs(r["path"]), r["version"], res.model_dump_json(),
                          r["review_json"], ts))
        for s in p["scripts"]:
            conn.execute("INSERT INTO team_scripts (run_id, concept_id, json, pdf_path, fallback_reason, status, "
                         "created_at) VALUES (?, ?, ?, ?, ?, 'pending_approval', ?)",
                         (run_id, s["concept_id"], s["json"], _abs(s["pdf_path"]), s["fallback_reason"], ts))
    summary = dict(p["summary"], sample=True)
    summary["reels"] = {k: _abs(v) for k, v in summary.get("reels", {}).items()}
    summary["pdfs"] = {k: _abs(v) for k, v in summary.get("pdfs", {}).items()}
    log = [f"📦 Sample run from {p['started_at'][:10]} (loaded from samples/)"] + p["log"]
    db.finish_run(run_id, "success", summary, log)
    return run_id


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Export or load the sample run.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export")
    e.add_argument("--run", type=int, required=True)
    lo = sub.add_parser("load")
    lo.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    config.ensure_dirs()
    if args.cmd == "export":
        print(f"✅ Wrote {export(args.run)}")
    else:
        rid = load(force=args.force)
        print(f"✅ Sample run ready (run {rid}). Open the app and turn on Demo Cache Mode, or just browse it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
