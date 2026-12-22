"""Retry with exponential backoff + jitter for any external call.

Retries on rate limits (HTTP 429 / RESOURCE_EXHAUSTED), server errors (5xx)
and transient network errors. Honours a server-suggested retry delay when the
error carries one. Non-retryable errors (bad request, auth) are raised at once.
"""
from __future__ import annotations

import random
import re
import time
from typing import Callable, TypeVar

import config
from core.logging_setup import get_logger

log = get_logger(__name__)
T = TypeVar("T")


class QuotaExhausted(RuntimeError):
    """Raised when retries are used up on a rate-limit error.

    Callers can catch this to fall back (e.g. DEMO_CACHE replay) with a
    plain-English message.
    """


_RETRY_DELAY_RE = re.compile(r"retry(?:Delay|\s+in)['\"]?\s*[:=]?\s*['\"]?([\d.]+)\s*s", re.IGNORECASE)


def _status_code(exc: BaseException) -> int | None:
    for attr in ("code", "status_code", "status"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
    resp = getattr(exc, "response", None)
    val = getattr(resp, "status_code", None)
    return val if isinstance(val, int) else None


def is_rate_limit(exc: BaseException) -> bool:
    text = str(exc)
    return _status_code(exc) == 429 or "RESOURCE_EXHAUSTED" in text or "rate limit" in text.lower()


def is_retryable(exc: BaseException) -> bool:
    if is_rate_limit(exc):
        return True
    code = _status_code(exc)
    if code is not None:
        return code >= 500 or code == 408
    return isinstance(exc, (ConnectionError, TimeoutError, OSError))


def suggested_delay(exc: BaseException) -> float | None:
    m = _RETRY_DELAY_RE.search(str(exc))
    return float(m.group(1)) if m else None


def is_daily_limit(exc: BaseException) -> bool:
    """A per-day quota (e.g. the free tier's requests per day per model): retrying in minutes won't help."""
    return is_rate_limit(exc) and "PerDay" in str(exc)


def with_retry(
    fn: Callable[[], T],
    *,
    what: str = "API call",
    max_attempts: int | None = None,
    base_delay: float | None = None,
    max_delay: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call ``fn()`` with retries. ``what`` is a human label used in logs."""
    attempts = max_attempts or config.RETRY_MAX_ATTEMPTS
    base = config.RETRY_BASE_DELAY_S if base_delay is None else base_delay
    cap = config.RETRY_MAX_DELAY_S if max_delay is None else max_delay

    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - classified below
            if is_daily_limit(exc):
                wait = suggested_delay(exc)
                when = f" It resets in about {wait / 3600:.1f} hours." if wait else " It resets overnight."
                raise QuotaExhausted(
                    f"{what}: today's free-tier limit for this Gemini model is used up.{when} "
                    "Try later, use another model in .env, or turn on Demo Cache Mode."
                ) from exc
            if not is_retryable(exc) or attempt == attempts:
                if is_rate_limit(exc):
                    raise QuotaExhausted(
                        f"{what}: the free-tier quota is used up for now. "
                        "Wait a minute and try again, or turn on Demo Cache Mode."
                    ) from exc
                raise
            delay = suggested_delay(exc) or min(cap, base * 2 ** (attempt - 1))
            delay = min(cap, delay) * random.uniform(0.8, 1.2)
            kind = "rate-limited" if is_rate_limit(exc) else f"failed ({type(exc).__name__})"
            log.warning("%s %s, retry %d/%d in %.1fs", what, kind, attempt, attempts - 1, delay)
            sleep(delay)
    raise AssertionError("unreachable")
