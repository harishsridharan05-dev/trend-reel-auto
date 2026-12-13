"""Turn any exception into one plain-English sentence a non-technical person can act on.

Used by the pipeline, the UI and the command-line scripts. Keys are never
included: the text is passed through the same redaction as the logs.
"""
from __future__ import annotations

import errno
import sqlite3

from core.logging_setup import redact


def friendly_error(exc: BaseException) -> str:
    """One sentence: what went wrong and what to do about it."""
    from core.gemini_client import CacheMiss, GeminiNotConfigured
    from core.retry import QuotaExhausted

    text = redact(str(exc)).strip()
    low = text.lower()
    name = type(exc).__name__

    # Our own exceptions already carry a readable message.
    if isinstance(exc, (GeminiNotConfigured, CacheMiss)):
        return text
    if isinstance(exc, QuotaExhausted) or "resource_exhausted" in low or " 429" in f" {text}":
        return ("The free Gemini quota is used up for now. Wait a minute and try again (daily limits reset "
                "overnight), or turn on Demo Cache Mode to show the last good run.")
    if "api_key_invalid" in low or "api key not valid" in low or "api key expired" in low:
        return ("Gemini rejected the API key. Check GEMINI_API_KEY in the .env file "
                "(get a free key at aistudio.google.com/apikey).")
    if "permission_denied" in low or ("403" in text and "gemini" in low):
        return ("Your Gemini key isn't allowed to use this model or feature. Run "
                "`python -m scripts.check_setup` to see which models your key can use.")
    if ("404" in text or "not_found" in low) and ("model" in low or "gemini" in low):
        return ("The Gemini model named in config.py isn't available to your key. Run "
                "`python -m scripts.check_setup` and pick one it lists (MODEL_REASONING / MODEL_CHEAP in .env).")
    if isinstance(exc, FileNotFoundError) and "ffmpeg" in low:
        return "The video tool (FFmpeg) is missing. Run `pip install -r requirements.txt` again."
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == errno.ENOSPC:
        return "The disk is full. Free some space (old reels are in outputs/reels/) and try again."
    if isinstance(exc, sqlite3.OperationalError) and "locked" in low:
        return "The database is busy, probably because another scan is running. Wait for it to finish."
    if name in ("ConnectionError", "ProxyError", "NewConnectionError", "ConnectError") or \
            any(s in low for s in ("name or service not known", "failed to resolve", "connection refused",
                                   "network is unreachable", "max retries exceeded")):
        return "Couldn't reach the internet (or the site is blocked on this network). Check the connection."
    if isinstance(exc, TimeoutError) or "timed out" in low or "deadline exceeded" in low:
        return "A service took too long to answer. Try again in a minute."
    if "safety" in low and ("block" in low or "filter" in low):
        return "Gemini's safety filter blocked this answer. Try another trend or concept."
    first = text.splitlines()[0] if text else name
    return first[:240]
