"""Logging that redacts secrets.

Any value of a known key env var is replaced by ``***`` in every log record,
so an exception message containing a URL with ``?key=...`` never leaks it.
"""
from __future__ import annotations

import logging
import os
import re

import config

_SECRET_VARS = (
    "GEMINI_API_KEY", "YOUTUBE_API_KEY", "REDDIT_CLIENT_ID", "REDDIT_CLIENT_SECRET",
    "PEXELS_API_KEY", "PIXABAY_API_KEY", "APIFY_TOKEN", "TELEGRAM_BOT_TOKEN", "ELEVENLABS_API_KEY",
)
_KEY_PARAM = re.compile(r"(key|token|secret)=([^&\s]+)", re.IGNORECASE)


# Google API keys (Gemini, YouTube) have a fixed shape; hide them even if they aren't in the environment.
_GOOGLE_KEY = re.compile(r"AIza[0-9A-Za-z_\-]{35}")
_ELEVEN_KEY = re.compile(r"\bsk_[0-9a-f]{40,}\b")


def redact(text: str) -> str:
    """Remove secret values and ``key=...`` query params from ``text``."""
    for var in _SECRET_VARS:
        val = (os.getenv(var) or os.getenv(var.lower()) or "").strip()
        if len(val) >= 6:
            text = text.replace(val, "***")
    text = _GOOGLE_KEY.sub("***", text)
    text = _ELEVEN_KEY.sub("***", text)
    return _KEY_PARAM.sub(r"\1=***", text)


class _RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = ()
        return True


_configured = False


def get_logger(name: str) -> logging.Logger:
    """Return a logger with the redacting filter installed on the root handler."""
    global _configured
    if not _configured:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
        handler.addFilter(_RedactingFilter())
        root = logging.getLogger()
        root.addHandler(handler)
        root.setLevel(config.LOG_LEVEL)
        # quiet noisy libraries
        for noisy in ("httpx", "httpcore", "google_genai", "urllib3", "fontTools", "faster_whisper"):
            logging.getLogger(noisy).setLevel(logging.WARNING)
        _configured = True
    return logging.getLogger(name)
