"""Shared plumbing for trend sources: key checks, daily cache, parallel runs."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

import config
from agents.schemas import RawSignal, SourceReport
from core import db
from core.logging_setup import get_logger, redact

log = get_logger(__name__)

HTTP_TIMEOUT_S = 20
USER_AGENT = "trendreel-demo/0.1 (internal concept demo)"


@dataclass
class Source:
    """A trend source.

    ``fetch`` returns raw signals and may raise; ``required`` lists config
    attribute names (e.g. ``"YOUTUBE_API_KEY"``) that must be set, otherwise
    the source is skipped with a warning.
    """

    name: str
    label: str
    fetch: Callable[[], list[RawSignal]]
    required: tuple[str, ...] = ()
    how_to_enable: str = ""


@dataclass
class SourceRun:
    signals: list[RawSignal] = field(default_factory=list)
    reports: list[SourceReport] = field(default_factory=list)

    def by_source(self) -> dict[str, list[RawSignal]]:
        out: dict[str, list[RawSignal]] = {}
        for s in self.signals:
            out.setdefault(s.source, []).append(s)
        return out


def _friendly_error(exc: Exception) -> str:
    text = redact(str(exc))
    low = text.lower()
    if "403" in text and ("proxy" in low or "tunnel" in low or "allowlist" in low):
        return "the network blocked this site"
    if "quota" in low or "429" in text:
        return "the free daily quota is used up"
    if "403" in text or "401" in text or "keyinvalid" in low or "api key not valid" in low:
        return "the key was rejected; check it in .env"
    if "timed out" in low or "timeout" in low:
        return "the site did not answer in time"
    if "connection" in low or "resolve" in low or "proxy" in low:
        return "could not connect (no internet or the site is blocked)"
    return text[:160]


def brand_terms() -> list[str]:
    """The active brand's extra search terms and communities (part of the source cache key)."""
    try:
        from core.brand import load_brand
        b = load_brand()
        return [*b.trend_search_terms, *b.trend_communities]
    except Exception:  # noqa: BLE001 - a broken brand file must not stop the scan
        return []


def brand_search_terms(limit: int = 6) -> list[str]:
    try:
        from core.brand import load_brand
        return [t for t in load_brand().trend_search_terms if t.strip()][:limit]
    except Exception:  # noqa: BLE001
        return []


def run_source(source: Source, demo_cache: bool | None = None) -> tuple[list[RawSignal], SourceReport]:
    """Run one source with key check, same-day cache and error capture. Never raises."""
    demo = config.DEMO_CACHE if demo_cache is None else demo_cache
    # Demo mode replays the newest cached result for this source, whatever its date.
    if demo:
        cached = _latest_cached(source.name)
        if cached is None:
            return [], SourceReport(name=source.name, status="skipped", message="nothing cached for demo mode")
        sigs = [RawSignal.model_validate(s) for s in cached]
        return sigs, SourceReport(name=source.name, status="ok", count=len(sigs), from_cache=True)

    missing = [k for k in source.required if not getattr(config, k, None)]
    if missing:
        msg = f"skipped: {', '.join(missing)} not set in .env" + (f" ({source.how_to_enable})" if source.how_to_enable else "")
        log.warning("%s %s", source.label, msg)
        return [], SourceReport(name=source.name, status="skipped", message=msg)

    key = db.cache_key(f"src_{source.name}", {"day": date.today().isoformat(), "brand": brand_terms()})
    cached = db.cache_get(key)
    if cached is not None:
        sigs = [RawSignal.model_validate(s) for s in cached]
        log.info("%s: %d signals (cached today)", source.label, len(sigs))
        return sigs, SourceReport(name=source.name, status="ok", count=len(sigs), from_cache=True)

    try:
        sigs = source.fetch()
    except Exception as exc:  # noqa: BLE001 - any failure just skips this source
        msg = _friendly_error(exc)
        log.warning("%s failed, continuing without it: %s", source.label, msg)
        return [], SourceReport(name=source.name, status="failed", message=msg)

    if sigs:
        db.cache_put(key, [s.model_dump() for s in sigs])
        db.cache_put(f"src_{source.name}_latest:x", [s.model_dump() for s in sigs])
    log.info("%s: %d signals", source.label, len(sigs))
    status = "ok" if sigs else "failed"
    return sigs, SourceReport(name=source.name, status=status, count=len(sigs),
                              message="" if sigs else "returned nothing")


def _latest_cached(name: str) -> list[dict] | None:
    return db.cache_get(f"src_{name}_latest:x", same_day_only=False)


def run_sources(sources: list[Source], demo_cache: bool | None = None, max_workers: int = 5) -> SourceRun:
    """Run all sources in parallel threads; failures never stop the scan."""
    db.init_db()  # sources may run before anything else has touched the database
    out = SourceRun()
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(lambda s: run_source(s, demo_cache), sources))
    for sigs, report in results:
        out.signals.extend(sigs)
        out.reports.append(report)
    return out
