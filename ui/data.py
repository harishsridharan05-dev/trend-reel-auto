"""Read and update what the pipeline stored in SQLite, for the Streamlit UI.

Screens never call agents directly for reads: everything shown comes from the
database, so the UI also works for past runs and in Demo Cache Mode.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from agents.schemas import ContentConcept, ReelResult, ReviewReport, TeamScript, Trend, Verdict
from core import db

# Concept / item statuses: draft → pending_approval → approved | rejected → produced → posted (+ deferred)
STATUS_LABEL = {"draft": "draft", "pending_approval": "waiting for approval", "approved": "approved",
                "rejected": "rejected", "produced": "produced", "posted": "posted", "deferred": "deferred"}


@dataclass
class ReelRow:
    id: int
    concept_id: str
    version: int
    path: str
    status: str
    result: ReelResult
    review: ReviewReport | None
    review_note: list[str]
    created_at: str


@dataclass
class ScriptRow:
    id: int
    concept_id: str
    script: TeamScript
    pdf_path: str | None
    status: str
    fallback_reason: str | None
    created_at: str


@dataclass
class RunData:
    run_id: int
    started_at: str
    finished_at: str | None
    status: str
    summary: dict
    log: list[str]
    trends: list[Trend] = field(default_factory=list)
    rejected: list[tuple[str, str]] = field(default_factory=list)      # (name, reason)
    trend_created: str = ""
    concepts: list[ContentConcept] = field(default_factory=list)
    concept_status: dict[str, str] = field(default_factory=dict)
    verdicts: dict[str, Verdict] = field(default_factory=dict)
    reels: dict[str, list[ReelRow]] = field(default_factory=dict)       # concept_id → versions, oldest first
    scripts: dict[str, ScriptRow] = field(default_factory=dict)         # concept_id → newest script

    def trend(self, trend_id: str) -> Trend | None:
        return next((t for t in self.trends if t.id == trend_id), None)

    def concept(self, concept_id: str) -> ContentConcept | None:
        return next((c for c in self.concepts if c.concept_id == concept_id), None)


def pipeline_runs(limit: int = 20) -> list[dict]:
    """Full pipeline runs (newest first). Runs made by the single-step scripts are left out."""
    db.init_db()
    with db.connect() as conn:
        rows = conn.execute("SELECT id, started_at, finished_at, status, summary FROM runs "
                            "WHERE status IN ('success', 'failed') ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def latest_successful_run() -> int | None:
    return db.last_successful_run_id()


def load_run(run_id: int) -> RunData | None:
    with db.connect() as conn:
        run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if not run:
            return None
        data = RunData(run_id=run_id, started_at=run["started_at"], finished_at=run["finished_at"],
                       status=run["status"], summary=json.loads(run["summary"] or "{}"),
                       log=json.loads(run["log"] or "[]"))
        for r in conn.execute("SELECT * FROM trends WHERE run_id = ? ORDER BY id", (run_id,)):
            t = Trend.model_validate_json(r["data"])
            data.trend_created = data.trend_created or r["created_at"]
            if r["rejected"]:
                data.rejected.append((r["name"], r["reject_reason"] or ""))
                if (r["reject_reason"] or "").startswith("No natural product fit"):
                    data.trends.append(t)     # kept trend the writer couldn't use: still on the radar
            else:
                data.trends.append(t)
        for r in conn.execute("SELECT * FROM concepts WHERE run_id = ? ORDER BY concept_id", (run_id,)):
            data.concepts.append(ContentConcept.model_validate_json(r["data"]))
            data.concept_status[r["concept_id"]] = r["status"]
        for r in conn.execute("SELECT * FROM verdicts WHERE run_id = ?", (run_id,)):
            v = Verdict.model_validate_json(r["data"])
            data.verdicts[r["concept_id"]] = v.model_copy(update={"route": r["route"],
                                                                  "overridden": bool(r["overridden"])})
        for r in conn.execute("SELECT * FROM ai_reels WHERE run_id = ? ORDER BY id", (run_id,)):
            data.reels.setdefault(r["concept_id"], []).append(_reel_row(r))
        for r in conn.execute("SELECT * FROM team_scripts WHERE run_id = ? ORDER BY id", (run_id,)):
            data.scripts[r["concept_id"]] = _script_row(r)
    return data


def _reel_row(r) -> ReelRow:
    review, note = None, []
    if r["review_json"]:
        raw = json.loads(r["review_json"])
        if "visual_quality" in raw:
            review = ReviewReport.model_validate(raw)
        else:
            note = raw.get("note") or raw.get("skipped") or []
    return ReelRow(id=r["id"], concept_id=r["concept_id"], version=r["version"], path=r["path"] or "",
                   status=r["status"], result=ReelResult.model_validate_json(r["storyboard"]), review=review,
                   review_note=note if isinstance(note, list) else [str(note)], created_at=r["created_at"])


def _script_row(r) -> ScriptRow:
    return ScriptRow(id=r["id"], concept_id=r["concept_id"], script=TeamScript.model_validate_json(r["json"]),
                     pdf_path=r["pdf_path"], status=r["status"], fallback_reason=r["fallback_reason"],
                     created_at=r["created_at"])


# ── updates ───────────────────────────────────────────────

def override_route(run_id: int, concept_id: str, route: str) -> None:
    """Manual override from the Concepts screen. The judge's scores are kept; only the route changes."""
    assert route in ("ai", "human")
    with db.connect() as conn:
        conn.execute("UPDATE verdicts SET route = ?, overridden = 1 WHERE run_id = ? AND concept_id = ?",
                     (route, run_id, concept_id))


def decide(item_type: str, item_id: int, decision: str, who: str, note: str = "",
           scheduled_for: date | None = None) -> None:
    """Record a human approval or rejection and move the item (and its concept) along."""
    assert item_type in ("ai_reel", "team_script") and decision in ("approved", "rejected")
    table = "ai_reels" if item_type == "ai_reel" else "team_scripts"
    with db.connect() as conn:
        conn.execute('INSERT INTO approvals (item_type, item_id, who, "when", decision, note, scheduled_for) '
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (item_type, item_id, (who or "Reviewer")[:60], db.now_iso(), decision, note[:500] or None,
                      scheduled_for.isoformat() if scheduled_for else None))
        conn.execute(f"UPDATE {table} SET status = ? WHERE id = ?", (decision, item_id))
        row = conn.execute(f"SELECT run_id, concept_id FROM {table} WHERE id = ?", (item_id,)).fetchone()
        if row:
            conn.execute("UPDATE concepts SET status = ? WHERE run_id = ? AND concept_id = ?",
                         (decision, row["run_id"], row["concept_id"]))


def set_item_status(item_type: str, item_id: int, status: str) -> None:
    """'produced' (team shot it) or 'posted' (someone posted it by hand). Nothing is posted by the app."""
    assert status in db.STATUSES
    table = "ai_reels" if item_type == "ai_reel" else "team_scripts"
    with db.connect() as conn:
        conn.execute(f"UPDATE {table} SET status = ? WHERE id = ?", (status, item_id))


def last_decision(item_type: str, item_id: int) -> dict | None:
    with db.connect() as conn:
        r = conn.execute('SELECT * FROM approvals WHERE item_type = ? AND item_id = ? ORDER BY id DESC LIMIT 1',
                         (item_type, item_id)).fetchone()
    return dict(r) if r else None


@dataclass
class CalendarItem:
    day: date
    kind: str            # "ai" | "team"
    item_type: str
    item_id: int
    concept_id: str
    title: str
    status: str
    who: str
    path: str | None


def calendar_items(week_start: date) -> list[CalendarItem]:
    """Approved (and later) items scheduled in the 7 days from ``week_start``, newest decision per item."""
    end = week_start + timedelta(days=7)
    out: list[CalendarItem] = []
    with db.connect() as conn:
        rows = conn.execute(
            'SELECT a.* FROM approvals a JOIN (SELECT item_type, item_id, MAX(id) AS mid FROM approvals '
            'GROUP BY item_type, item_id) m ON a.id = m.mid WHERE a.decision = "approved" '
            "AND a.scheduled_for >= ? AND a.scheduled_for < ?", (week_start.isoformat(), end.isoformat())).fetchall()
        for a in rows:
            if a["item_type"] == "ai_reel":
                r = conn.execute("SELECT * FROM ai_reels WHERE id = ?", (a["item_id"],)).fetchone()
                if not r:
                    continue
                res = ReelResult.model_validate_json(r["storyboard"])
                title = conn.execute("SELECT title FROM concepts WHERE run_id = ? AND concept_id = ?",
                                     (r["run_id"], r["concept_id"])).fetchone()
                out.append(CalendarItem(date.fromisoformat(a["scheduled_for"]), "ai", "ai_reel", r["id"],
                                        r["concept_id"], title["title"] if title else res.concept_id, r["status"],
                                        a["who"], r["path"]))
            else:
                r = conn.execute("SELECT * FROM team_scripts WHERE id = ?", (a["item_id"],)).fetchone()
                if not r:
                    continue
                s = TeamScript.model_validate_json(r["json"])
                out.append(CalendarItem(date.fromisoformat(a["scheduled_for"]), "team", "team_script", r["id"],
                                        r["concept_id"], s.title, r["status"], a["who"], r["pdf_path"]))
    return sorted(out, key=lambda i: (i.day, i.kind, i.title))


def urgency_left(created_at: str, urgency_hours: int, now: datetime | None = None) -> float:
    """Hours left before the trend goes stale (negative = already stale)."""
    try:
        start = datetime.fromisoformat(created_at)
    except ValueError:
        return float(urgency_hours)
    return (start + timedelta(hours=urgency_hours) - (now or datetime.now())).total_seconds() / 3600
