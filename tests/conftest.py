import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture(autouse=True)
def temp_db(tmp_path, monkeypatch):
    """Every test gets its own SQLite file."""
    import config
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "RETRY_BASE_DELAY_S", 0.0)
    monkeypatch.setattr(config, "ELEVENLABS_API_KEY", None)   # tests never spend real ElevenLabs credits
    from tools import clip_inbox
    monkeypatch.setattr(clip_inbox, "CLIPS_DIR", tmp_path / "ai_clips")
    monkeypatch.setattr(clip_inbox, "JOBS_DIR", tmp_path / "clip_jobs")
    yield tmp_path / "test.db"
