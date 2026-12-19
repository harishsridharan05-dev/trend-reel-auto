"""ElevenLabs client: voiceover with word timings, music, and AI video clips.

Paid service: every generation spends the account's credits. To keep that
under control:

* results are cached on disk by their inputs, so a re-run never pays twice;
* video clips are capped per reel (``MAX_AI_CLIPS_PER_REEL``);
* if the plan refuses video (the API needs a Pro plan or above), that is
  remembered for the day and the producer uses stock visuals instead;
* the key is sent only in the ``xi-api-key`` header and never logged.

Every function raises :class:`ElevenLabsUnavailable` when ElevenLabs can't be
used (no key, plan, credits, outage), so callers can fall back cleanly.
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Callable

import requests

import config
from core import db
from core.logging_setup import get_logger
from core.retry import with_retry

log = get_logger(__name__)
TIMEOUT = 60


class ElevenLabsUnavailable(RuntimeError):
    """ElevenLabs can't be used for this request; fall back to the next provider."""


class ElevenLabsHTTPError(RuntimeError):
    def __init__(self, code: int, message: str):
        super().__init__(f"ElevenLabs HTTP {code}: {message}")
        self.code = code
        self.message = message


def configured() -> bool:
    return bool(config.ELEVENLABS_API_KEY)


# ── HTTP ───────────────────────────────────────────────────

def _detail(resp: requests.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return resp.text[:200]
    d = body.get("detail", body) if isinstance(body, dict) else body
    if isinstance(d, dict):
        return str(d.get("message") or d.get("status") or d)[:300]
    return str(d)[:300]


def _request(method: str, path: str, *, json_body: dict | None = None, params: dict | None = None,
             raw: bool = False, what: str = "ElevenLabs call") -> Any:
    """One API call with retry on 429/5xx. Returns parsed JSON, or bytes when ``raw``."""
    if not configured():
        raise ElevenLabsUnavailable("no ELEVENLABS_API_KEY set")
    url = config.ELEVENLABS_BASE_URL.rstrip("/") + path

    def call() -> Any:
        resp = requests.request(method, url, json=json_body, params=params, timeout=TIMEOUT,
                                headers={"xi-api-key": config.ELEVENLABS_API_KEY, "Accept": "*/*"})
        if resp.status_code >= 400:
            raise ElevenLabsHTTPError(resp.status_code, _detail(resp))
        return resp.content if raw else resp.json()

    try:
        return with_retry(call, what=what, max_attempts=3)
    except ElevenLabsHTTPError as exc:
        if exc.code in (401, 402, 403):
            raise ElevenLabsUnavailable(_plain_refusal(exc)) from exc
        raise


def _plain_refusal(exc: ElevenLabsHTTPError) -> str:
    low = exc.message.lower()
    if exc.code == 401 or "invalid_api_key" in low or "api key" in low and "invalid" in low:
        return "ElevenLabs rejected the API key (check ELEVENLABS_API_KEY)"
    if "quota" in low or "credit" in low or "character" in low:
        return "ElevenLabs credits are used up for this month"
    if "plan" in low or "subscription" in low or "tier" in low or "upgrade" in low:
        return "your ElevenLabs plan doesn't include this through the API"
    if "permission" in low or "scope" in low:
        return "the ElevenLabs API key doesn't have permission for this (edit the key's permissions)"
    return f"ElevenLabs refused the request ({exc.message[:120]})"


def subscription() -> dict:
    """Plan and credit usage: tier, character_count (used), character_limit, next reset."""
    return _request("GET", "/v1/user/subscription", what="ElevenLabs subscription")


def credits_left() -> int | None:
    try:
        s = subscription()
        return int(s.get("character_limit", 0)) - int(s.get("character_count", 0))
    except Exception as exc:  # noqa: BLE001 - informational only
        log.info("ElevenLabs: couldn't read credits (%s)", str(exc)[:120])
        return None


def _cache_file(kind: str, payload: dict, ext: str) -> Path:
    h = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:24]
    return config.MEDIA_CACHE_DIR / "elevenlabs" / f"{kind}_{h}.{ext}"


# ── Voiceover ──────────────────────────────────────────────

@dataclass
class SpeechWord:
    text: str
    start: float
    end: float


def words_from_alignment(alignment: dict | None) -> list[SpeechWord]:
    """Group ElevenLabs character timings into words."""
    if not alignment:
        return []
    chars = alignment.get("characters") or []
    starts = alignment.get("character_start_times_seconds") or []
    ends = alignment.get("character_end_times_seconds") or []
    words, cur, s0, e0 = [], "", None, 0.0
    for ch, s, e in zip(chars, starts, ends):
        if ch.isspace():
            if cur:
                words.append(SpeechWord(cur, s0, e0))
            cur, s0 = "", None
            continue
        if s0 is None:
            s0 = float(s)
        cur += ch
        e0 = float(e)
    if cur:
        words.append(SpeechWord(cur, s0, e0))
    return words


def speech(text: str, voice_id: str | None = None, model_id: str | None = None) -> tuple[bytes, list[SpeechWord]]:
    """MP3 bytes for ``text`` plus word timings (seconds from the start of this clip). Cached."""
    voice_id = voice_id or config.ELEVEN_VOICE_ID
    model_id = model_id or config.ELEVEN_TTS_MODEL
    payload = {"text": text, "voice": voice_id, "model": model_id}
    mp3, meta = _cache_file("tts", payload, "mp3"), _cache_file("tts", payload, "json")
    if mp3.exists() and meta.exists():
        words = [SpeechWord(**w) for w in json.loads(meta.read_text())]
        return mp3.read_bytes(), words
    body = {"text": text, "model_id": model_id,
            "voice_settings": {"stability": 0.4, "similarity_boost": 0.75, "style": 0.35, "speed": 1.05}}
    data = _request("POST", f"/v1/text-to-speech/{voice_id}/with-timestamps", json_body=body,
                    params={"output_format": "mp3_44100_128"}, what="ElevenLabs voiceover")
    audio = base64.b64decode(data["audio_base64"])
    words = words_from_alignment(data.get("alignment"))
    mp3.parent.mkdir(parents=True, exist_ok=True)
    mp3.write_bytes(audio)
    meta.write_text(json.dumps([w.__dict__ for w in words]))
    return audio, words


# ── Music ──────────────────────────────────────────────────

MOOD_PROMPTS = {
    "upbeat": "upbeat, bright, catchy modern Indian pop beat with light percussion",
    "dramatic": "dramatic cinematic build with punchy drums, playful not dark",
    "chill": "chill lo-fi beat, warm keys, relaxed groove",
    "funny": "quirky comedic bouncy beat, pizzicato and claps",
    "festive": "festive celebratory Indian beat with dhol and claps",
}


def music(mood: str, seconds: float, theme: str = "") -> Path:
    """An instrumental background track for a reel. Cached by mood, theme and length."""
    length_ms = int(max(3.0, min(60.0, seconds)) * 1000)
    prompt = (f"Instrumental background music for a short Instagram reel{f' about {theme}' if theme else ''}: "
              f"{MOOD_PROMPTS.get(mood, MOOD_PROMPTS['upbeat'])}. No vocals. Energetic from the first second, "
              f"clean ending.")
    payload = {"prompt": prompt, "ms": length_ms, "model": config.ELEVEN_MUSIC_MODEL}
    dest = _cache_file("music", payload, "mp3")
    if dest.exists():
        return dest
    data = _request("POST", "/v1/music", json_body={"prompt": prompt, "music_length_ms": length_ms,
                                                    "model_id": config.ELEVEN_MUSIC_MODEL,
                                                    "force_instrumental": True},
                    raw=True, what="ElevenLabs music")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return dest


# ── Video ──────────────────────────────────────────────────

NO_TEXT = ("No on-screen text, captions, letters, watermarks, logos or brand names. "
           "No recognisable real people or celebrities.")
NEGATIVE = "text, numbers, aspect-ratio labels, captions, subtitles, watermark, logo, brand name, letters, distorted hands, extra fingers"


def _video_flag_key() -> str:
    return f"eleven_video_status:{date.today().isoformat()}"


def video_blocked_reason() -> str | None:
    """Why video is off today (plan refused it earlier), or None."""
    v = db.cache_get(_video_flag_key())
    return v if isinstance(v, str) and v else None


class ClipBudget:
    """Counts AI clips per reel so retries can't spend without limit."""

    _used: dict[str, int] = {}

    @classmethod
    def take(cls, reel_key: str) -> None:
        n = cls._used.get(reel_key, 0)
        if n >= config.MAX_AI_CLIPS_PER_REEL:
            raise ElevenLabsUnavailable(f"AI clip limit for this reel reached ({config.MAX_AI_CLIPS_PER_REEL})")
        cls._used[reel_key] = n + 1

    @classmethod
    def used(cls, reel_key: str) -> int:
        return cls._used.get(reel_key, 0)

    @classmethod
    def reset(cls, reel_key: str | None = None) -> None:
        if reel_key is None:
            cls._used.clear()
        else:
            cls._used.pop(reel_key, None)


def video_clip(prompt: str, reel_key: str, seconds: int | None = None, start_frame: Path | None = None,
               avoid: set[str] | None = None, sleep: Callable[[float], None] = time.sleep) -> Path:
    """Generate one vertical clip and return the MP4 path. Cached by prompt and settings.

    A cached clip listed in ``avoid`` (rejected earlier) is not reused: a new take is generated.
    """
    reason = video_blocked_reason()
    if reason:
        raise ElevenLabsUnavailable(reason)
    secs = seconds or config.ELEVEN_CLIP_SECONDS
    model = config.ELEVEN_VIDEO_MODEL
    full_prompt = f"{prompt.strip()}\n\nVertical portrait framing for a phone screen. {NO_TEXT}"
    body: dict[str, Any] = {"model_id": model, "prompt": full_prompt, "aspect_ratio": "9:16",
                            "duration_secs": secs, "resolution": config.ELEVEN_VIDEO_RESOLUTION,
                            "generate_audio": False}
    if model.startswith("veo"):
        body["negative_prompt"] = NEGATIVE
        body["enhance_prompt"] = True
    frame_hash = hashlib.sha256(start_frame.read_bytes()).hexdigest()[:16] if start_frame else ""
    key = dict(body) | {"frame": frame_hash}
    dest, take = _cache_file("video", key, "mp4"), 1
    while avoid and str(dest) in avoid:
        take += 1
        dest = _cache_file("video", key | {"take": take}, "mp4")
    if dest.exists():
        return dest
    if start_frame:
        mime = "image/png" if start_frame.suffix.lower() == ".png" else "image/jpeg"
        body["start_frame"] = {"type": "inline_base64", "mime_type": mime,
                               "content_base64": base64.b64encode(start_frame.read_bytes()).decode()}
    ClipBudget.take(reel_key)
    try:
        job = _request("POST", "/v1/flows/video", json_body=body, what="ElevenLabs video")
    except ElevenLabsUnavailable as exc:
        db.cache_put(_video_flag_key(), f"ElevenLabs video unavailable: {exc}")
        raise
    except ElevenLabsHTTPError as exc:
        raise ElevenLabsUnavailable(f"ElevenLabs video request failed ({exc.message[:120]})") from exc
    gen_id = job["id"]
    log.info("ElevenLabs video: started %s (%s, %ss)", gen_id, model, secs)
    deadline = time.monotonic() + config.ELEVEN_VIDEO_TIMEOUT_S
    wait = 8.0
    while True:
        status = _request("GET", f"/v1/flows/video/{gen_id}", what="ElevenLabs video status")
        state = status.get("status")
        if state == "completed":
            break
        if state == "failed":
            raise ElevenLabsUnavailable(f"ElevenLabs video failed ({status.get('failure_reason')}: "
                                        f"{str(status.get('error_message', ''))[:120]}); not charged")
        if time.monotonic() > deadline:
            raise ElevenLabsUnavailable("ElevenLabs video took too long; try again later")
        sleep(wait)
        wait = min(20.0, wait * 1.3)
    _download(status["content_url"], dest)
    return dest


def _download(url: str, dest: Path) -> Path:
    def call() -> Path:
        with requests.get(url, timeout=TIMEOUT, stream=True) as r:
            r.raise_for_status()
            tmp = dest.with_suffix(dest.suffix + ".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
            tmp.replace(dest)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    return with_retry(call, what="ElevenLabs download", max_attempts=3)
