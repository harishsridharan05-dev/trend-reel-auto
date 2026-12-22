"""Milestone 1 tests: retry/backoff, cache, structured parsing, redaction. No network."""
from __future__ import annotations

import os
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from core import db
from core.brand import load_brand
from core.gemini_client import CacheMiss, GeminiClient, extract_json
from core.logging_setup import redact
from core.retry import QuotaExhausted, with_retry


class FakeAPIError(Exception):
    def __init__(self, code, msg=""):
        super().__init__(msg or f"{code} error")
        self.code = code


class Out(BaseModel):
    greeting: str
    n: int


class FakeModels:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0

    def generate_content(self, model, contents, config):
        self.calls += 1
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return SimpleNamespace(text=r, parsed=None, candidates=[])


def fake_client(replies, **kw):
    models = FakeModels(replies)
    return GeminiClient(sdk_client=SimpleNamespace(models=models), demo_cache=kw.get("demo_cache", False)), models


# ── retry ──────────────────────────────────────────────────

def test_retry_recovers_from_429():
    calls, sleeps = [], []
    def fn():
        calls.append(1)
        if len(calls) < 3:
            raise FakeAPIError(429, "RESOURCE_EXHAUSTED")
        return "ok"
    assert with_retry(fn, sleep=sleeps.append, base_delay=1, max_delay=10) == "ok"
    assert len(calls) == 3 and len(sleeps) == 2
    assert sleeps[1] > sleeps[0] * 1.2  # exponential growth (with jitter)


def test_retry_uses_server_suggested_delay():
    sleeps = []
    seq = iter([FakeAPIError(429, "RESOURCE_EXHAUSTED ... 'retryDelay': '7s'"), "ok"])
    def fn():
        v = next(seq)
        if isinstance(v, Exception):
            raise v
        return v
    with_retry(fn, sleep=sleeps.append, base_delay=1, max_delay=60)
    assert 5.5 <= sleeps[0] <= 8.5


def test_retry_gives_plain_english_quota_error():
    def fn():
        raise FakeAPIError(429, "RESOURCE_EXHAUSTED")
    with pytest.raises(QuotaExhausted, match="quota"):
        with_retry(fn, sleep=lambda s: None, max_attempts=3)


def test_no_retry_on_bad_request():
    calls = []
    def fn():
        calls.append(1)
        raise FakeAPIError(400, "INVALID_ARGUMENT")
    with pytest.raises(FakeAPIError):
        with_retry(fn, sleep=lambda s: None)
    assert len(calls) == 1


# ── structured output + cache ───────────────────────────────

def test_structured_call_then_cache_hit():
    client, models = fake_client(['{"greeting": "hi", "n": 1}'])
    r1 = client.generate_structured(Out, "p")
    r2 = client.generate_structured(Out, "p")
    assert r1.data == Out(greeting="hi", n=1) and not r1.from_cache
    assert r2.from_cache and r2.data == r1.data
    assert models.calls == 1


def test_malformed_json_is_reasked_once():
    client, models = fake_client(["not json", '```json\n{"greeting": "yo", "n": 2}\n```'])
    assert client.generate_structured(Out, "p").data.n == 2
    assert models.calls == 2


def test_stale_cache_ignored_but_demo_cache_replays(temp_db):
    client, models = fake_client(['{"greeting": "a", "n": 1}', '{"greeting": "b", "n": 2}'])
    client.generate_structured(Out, "p")
    with db.connect() as c:  # age the cache entry to yesterday
        c.execute("UPDATE api_cache SET created_at = '2000-01-01T00:00:00'")
    assert client.generate_structured(Out, "p").data.greeting == "b"   # live again
    with db.connect() as c:
        c.execute("UPDATE api_cache SET created_at = '2000-01-01T00:00:00'")
    demo, demo_models = fake_client([], demo_cache=True)
    assert demo.generate_structured(Out, "p").data.greeting == "b"     # old entry replayed
    assert demo_models.calls == 0
    with pytest.raises(CacheMiss):
        demo.generate_structured(Out, "other prompt")


def test_extract_json_bare():
    assert extract_json('Sure! {"a": [1, 2]} hope that helps') == {"a": [1, 2]}


# ── misc ───────────────────────────────────────────────────

def test_redact_hides_keys(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSECRET123456")
    msg = redact("failed https://x.googleapis.com/v1?key=abc123&q=1 with AIzaSECRET123456")
    assert "AIzaSECRET123456" not in msg and "abc123" not in msg


def test_brand_brain_loads():
    b = load_brand()
    assert b.company == "Zepto" and len(b.team_roster) == 4
    assert all(o.startswith("DEMO:") for o in b.dummy_offers)


def test_schema_has_all_tables():
    db.init_db()
    with db.connect() as c:
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"trends", "concepts", "verdicts", "ai_reels", "team_scripts", "approvals", "api_cache", "runs"} <= names


def test_daily_limit_fails_fast_without_retrying():
    from core.retry import QuotaExhausted, with_retry

    calls, sleeps = [], []
    msg = ("429 RESOURCE_EXHAUSTED. Quota exceeded ... 'quotaId': 'GenerateRequestsPerDayPerProjectPerModel-FreeTier'"
           " ... Please retry in 2h10.38s. 'retryDelay': '7210s'")

    def boom():
        calls.append(1)
        raise RuntimeError(msg)

    import pytest
    with pytest.raises(QuotaExhausted) as e:
        with_retry(boom, what="Gemini test", sleep=sleeps.append)
    assert len(calls) == 1 and sleeps == []
    assert "today's free-tier limit" in str(e.value) and "2.0 hours" in str(e.value)
