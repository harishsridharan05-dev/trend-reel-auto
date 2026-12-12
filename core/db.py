"""SQLite storage: schema, connection helper and the API cache.

Tables: trends, concepts, verdicts, ai_reels, team_scripts, approvals,
api_cache, runs. JSON payloads are stored as TEXT.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, date
from pathlib import Path
from typing import Any, Iterator

import config

STATUSES = ("draft", "pending_approval", "approved", "rejected", "produced", "posted")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT NOT NULL DEFAULT 'running',   -- running | success | failed
    summary      TEXT,                               -- JSON
    log          TEXT                                -- JSON list of progress events
);

CREATE TABLE IF NOT EXISTS trends (
    id          TEXT NOT NULL,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    name        TEXT NOT NULL,
    data        TEXT NOT NULL,                       -- full Trend JSON
    rejected    INTEGER NOT NULL DEFAULT 0,
    reject_reason TEXT,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);

CREATE TABLE IF NOT EXISTS concepts (
    concept_id  TEXT NOT NULL,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    trend_id    TEXT,
    title       TEXT,
    data        TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'draft',
    created_at  TEXT NOT NULL,
    PRIMARY KEY (run_id, concept_id)
);

CREATE TABLE IF NOT EXISTS verdicts (
    concept_id  TEXT NOT NULL,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    route       TEXT NOT NULL CHECK (route IN ('ai','human')),
    scores      TEXT NOT NULL,                       -- JSON
    data        TEXT NOT NULL,
    overridden  INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (run_id, concept_id)
);

CREATE TABLE IF NOT EXISTS ai_reels (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    concept_id  TEXT NOT NULL,
    path        TEXT,
    version     INTEGER NOT NULL DEFAULT 1,
    storyboard  TEXT,                                -- JSON
    review_json TEXT,                                -- JSON
    status      TEXT NOT NULL DEFAULT 'draft',
    ai_generated INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS team_scripts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    concept_id  TEXT NOT NULL,
    json        TEXT NOT NULL,
    pdf_path    TEXT,
    fallback_reason TEXT,
    status      TEXT NOT NULL DEFAULT 'draft',
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    item_type   TEXT NOT NULL CHECK (item_type IN ('ai_reel','team_script')),
    item_id     INTEGER NOT NULL,
    who         TEXT NOT NULL,
    "when"      TEXT NOT NULL,
    decision    TEXT NOT NULL CHECK (decision IN ('approved','rejected')),
    note        TEXT,
    scheduled_for TEXT
);

CREATE TABLE IF NOT EXISTS api_cache (
    key         TEXT PRIMARY KEY,
    namespace   TEXT NOT NULL,
    response    TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_api_cache_created ON api_cache(created_at);
"""


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


@contextmanager
def connect(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open a connection with row access by name; commits on success."""
    path = Path(db_path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    """Create all tables if they do not exist (safe to call repeatedly)."""
    with connect(db_path) as conn:
        conn.executescript(SCHEMA)


# ── API cache ─────────────────────────────────────────────

def cache_key(namespace: str, payload: Any) -> str:
    """Stable hash of ``payload`` (any JSON-able object) within a namespace."""
    blob = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return f"{namespace}:{hashlib.sha256(blob.encode()).hexdigest()[:32]}"


def cache_get(key: str, db_path: Path | None = None, same_day_only: bool = True) -> Any | None:
    """Return the cached JSON value for ``key``, or None if absent / stale."""
    with connect(db_path) as conn:
        row = conn.execute("SELECT response, created_at FROM api_cache WHERE key = ?", (key,)).fetchone()
    if row is None:
        return None
    if same_day_only and row["created_at"][:10] != date.today().isoformat():
        return None
    return json.loads(row["response"])


def cache_put(key: str, value: Any, db_path: Path | None = None) -> None:
    """Store ``value`` (JSON-able) under ``key`` with the current timestamp."""
    namespace = key.split(":", 1)[0]
    with connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO api_cache (key, namespace, response, created_at) VALUES (?, ?, ?, ?)",
            (key, namespace, json.dumps(value, ensure_ascii=False, default=str), now_iso()),
        )


# ── Runs ──────────────────────────────────────────────────

def start_run(db_path: Path | None = None) -> int:
    with connect(db_path) as conn:
        cur = conn.execute("INSERT INTO runs (started_at) VALUES (?)", (now_iso(),))
        return int(cur.lastrowid)


def finish_run(run_id: int, status: str, summary: dict, log: list[str], db_path: Path | None = None) -> None:
    with connect(db_path) as conn:
        conn.execute(
            "UPDATE runs SET finished_at = ?, status = ?, summary = ?, log = ? WHERE id = ?",
            (now_iso(), status, json.dumps(summary, ensure_ascii=False), json.dumps(log, ensure_ascii=False), run_id),
        )


def last_successful_run_id(db_path: Path | None = None) -> int | None:
    """Used by DEMO_CACHE mode to replay the latest good run."""
    with connect(db_path) as conn:
        row = conn.execute("SELECT id FROM runs WHERE status = 'success' ORDER BY id DESC LIMIT 1").fetchone()
    return int(row["id"]) if row else None


# ── Trends ────────────────────────────────────────────────

def save_trends(run_id: int, trends: list, rejected: list, db_path: Path | None = None) -> None:
    """Store kept trends and rejected ones (with their reason) for a run.

    ``trends`` are ``Trend`` models; ``rejected`` are ``RejectedTrend`` models.
    """
    ts = now_iso()
    rows = [(t.id, run_id, t.name, t.model_dump_json(), 0, None, ts) for t in trends]
    rows += [(f"x{i:02d}", run_id, r.trend.name, r.trend.model_dump_json(), 1, r.reason, ts)
             for i, r in enumerate(rejected, start=1)]
    with connect(db_path) as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO trends (id, run_id, name, data, rejected, reject_reason, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", rows)


# ── Concepts and verdicts ─────────────────────────────────

def mark_no_fit(run_id: int, no_fit: list, db_path: Path | None = None) -> None:
    """Record trends the writer rejected (``NoFit`` models) on the trends table."""
    with connect(db_path) as conn:
        conn.executemany(
            "UPDATE trends SET rejected = 1, reject_reason = ? WHERE run_id = ? AND id = ?",
            [(f"No natural product fit: {n.reason}", run_id, n.trend_id) for n in no_fit])


def save_concepts(run_id: int, concepts: list, verdicts: list, db_path: Path | None = None) -> None:
    """Store ``ContentConcept`` rows and their ``Verdict``; IP-rejected concepts get status 'rejected'."""
    ts = now_iso()
    vmap = {v.concept_id: v for v in verdicts}
    with connect(db_path) as conn:
        for c in concepts:
            v = vmap.get(c.concept_id)
            status = "rejected" if v and v.rejected else "draft"
            conn.execute(
                "INSERT OR REPLACE INTO concepts (concept_id, run_id, trend_id, title, data, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", (c.concept_id, run_id, c.trend_id, c.title, c.model_dump_json(),
                                                  status, ts))
            if v:
                conn.execute(
                    "INSERT OR REPLACE INTO verdicts (concept_id, run_id, route, scores, data, overridden, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)", (v.concept_id, run_id, v.route, v.scores.model_dump_json(),
                                                       v.model_dump_json(), int(v.overridden), ts))


def set_concept_status(run_id: int, concept_id: str, status: str, db_path: Path | None = None) -> None:
    """Move a concept along draft → pending_approval → approved | rejected → produced → posted (or 'deferred')."""
    with connect(db_path) as conn:
        conn.execute("UPDATE concepts SET status = ? WHERE run_id = ? AND concept_id = ?", (status, run_id, concept_id))


# ── Team scripts ──────────────────────────────────────────

def save_team_script(run_id: int, script, pdf_path: str | None, db_path: Path | None = None) -> int:
    """Store a ``TeamScript``; it waits for human approval."""
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO team_scripts (run_id, concept_id, json, pdf_path, fallback_reason, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'pending_approval', ?)",
            (run_id, script.concept_id, script.model_dump_json(), pdf_path, script.fallback_reason or None, now_iso()))
        return int(cur.lastrowid)


# ── AI reels ──────────────────────────────────────────────

def save_ai_reel(run_id: int, result, status: str = "draft", review: dict | None = None,
                 db_path: Path | None = None) -> int:
    """Store a ``ReelResult`` (storyboard + path). ``ai_generated`` is always 1."""
    with connect(db_path) as conn:
        cur = conn.execute(
            "INSERT INTO ai_reels (run_id, concept_id, path, version, storyboard, review_json, status, ai_generated,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)",
            (run_id, result.concept_id, result.path, result.version, result.model_dump_json(),
             json.dumps(review) if review else None, status, now_iso()))
        return int(cur.lastrowid)
