"""Milestone 10: plain-English errors, sample run round-trip, setup check."""
import sqlite3

from core.errors import friendly_error


def test_friendly_error_quota():
    msg = friendly_error(RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded"))
    assert "quota" in msg and "Demo Cache Mode" in msg


def test_friendly_error_bad_key_and_model():
    assert "GEMINI_API_KEY" in friendly_error(RuntimeError("400 API_KEY_INVALID. API key not valid"))
    assert "check_setup" in friendly_error(RuntimeError("404 NOT_FOUND models/gemini-x is not found"))


def test_friendly_error_misc():
    assert "FFmpeg" in friendly_error(FileNotFoundError("[Errno 2] No such file: 'ffmpeg'"))
    assert "busy" in friendly_error(sqlite3.OperationalError("database is locked"))
    assert "internet" in friendly_error(ConnectionError("Connection refused"))


def test_friendly_error_hides_keys_and_is_short():
    key = "AIza" + "x" * 35
    msg = friendly_error(ValueError(f"something odd with {key}\n" + "detail " * 200))
    assert key not in msg and "\n" not in msg and len(msg) <= 240


def test_sample_load_round_trip():
    from core import db
    from scripts import sample_data
    from ui.data import load_run
    from pathlib import Path

    rid = sample_data.load()
    assert db.last_successful_run_id() == rid
    run = load_run(rid)
    assert len(run.trends) + len(run.rejected) >= 8
    assert run.concepts
    with db.connect() as conn:
        reels = conn.execute("SELECT path FROM ai_reels WHERE run_id = ?", (rid,)).fetchall()
        pdfs = conn.execute("SELECT pdf_path FROM team_scripts WHERE run_id = ?", (rid,)).fetchall()
    assert reels and all(Path(r["path"]).exists() for r in reels)
    assert pdfs and all(Path(r["pdf_path"]).exists() for r in pdfs)
    assert sample_data.load() == rid          # idempotent
    assert sample_data.load(force=True) != rid


def test_check_setup_offline(capsys):
    from scripts import check_setup

    checks = check_setup.run(offline=True)
    names = {c.name for c in checks}
    assert "Demo Cache Mode" in names
    assert all(c.status in (check_setup.OK, check_setup.WARN, check_setup.FAIL) for c in checks)
    check_setup.main(["--offline"])
    out = capsys.readouterr().out
    assert "TrendReel setup check" in out
