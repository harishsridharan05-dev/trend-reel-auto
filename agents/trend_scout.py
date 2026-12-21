"""① Trend Scout: collect raw signals, consolidate them with Gemini, filter for safety.

Run on its own:  python -m agents.trend_scout
"""
from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

import config
from agents.schemas import RawSignal, RejectedTrend, SourceReport, Trend, TrendList
from core import db
from core.brand import BrandBrain, load_brand, load_prompt
from core.gemini_client import GeminiClient
from core.logging_setup import get_logger
from tools.safety import match_no_go, sanitize_text, wrap_untrusted
from tools.sources import Source, all_sources, run_sources

log = get_logger(__name__)

MIN_TRENDS, MAX_TRENDS = 8, 15
MAX_SIGNALS_PER_SOURCE = 30
VALID_SOURCES = {"youtube", "google_news", "google_trends", "reddit", "instagram", "web_search"}

Emit = Callable[[str], None]


@dataclass
class ScoutResult:
    """Everything the Trend Scout produced in one scan."""

    trends: list[Trend] = field(default_factory=list)
    rejected: list[RejectedTrend] = field(default_factory=list)
    source_reports: list[SourceReport] = field(default_factory=list)
    grounding_used: bool = False
    grounding_sources: list[dict[str, str]] = field(default_factory=list)
    signal_count: int = 0
    warnings: list[str] = field(default_factory=list)


# ── Prompt building ─────────────────────────────────────────

def build_signal_block(signals: list[RawSignal]) -> str:
    """Sanitise signals and wrap each source's batch in untrusted-data tags.

    URLs are dropped entirely; titles and details are cleaned and truncated.
    """
    by_source: dict[str, list[RawSignal]] = {}
    for s in signals:
        by_source.setdefault(s.source, []).append(s)
    blocks = []
    for source, items in by_source.items():
        lines = []
        for s in items[:MAX_SIGNALS_PER_SOURCE]:
            parts = [sanitize_text(s.title, 160), sanitize_text(s.detail, 120), sanitize_text(s.metric, 60)]
            lines.append(" | ".join(p for p in parts if p))
        blocks.append(wrap_untrusted(lines, label=f"source: {source}"))
    return "\n\n".join(blocks)


def build_prompt(brand: BrandBrain, signals: list[RawSignal], grounding: bool) -> str:
    today = date.today().strftime("%A %d %B %Y")
    if signals:
        data = build_signal_block(signals)
    else:
        data = "(No scraped signals are available today.)"
    search_note = (
        "You may also use Google Search to find what is trending on Indian Instagram Reels, YouTube Shorts and X "
        "right now; label those trends with source `web_search`."
        if grounding else
        "Web search is not available. Use only the signals below plus well-known recurring moments for this "
        "date in India (festivals, sports fixtures, seasons). Do not invent viral moments."
    )
    return (
        f"Today is {today}.\n\n"
        f"Audience to watch (use it only to choose which trends matter; never shape a trend around a brand): "
        f"{brand.target_audience}. Their field: {brand.category}.\n"
        f"No-go topics to flag: {', '.join(brand.no_go_topics)}.\n\n"
        f"Report what is actually trending: India-wide moments and meme formats, plus what this audience is "
        f"posting and joking about. Describe each trend as creators are doing it, with evidence quoted from the "
        f"signals.\n"
        f"{search_note}\n\n"
        f"Raw signals from today's scan:\n\n{data}\n\n"
        f"Return {MIN_TRENDS + 2}-{MAX_TRENDS} trends."
    )


# ── Post-processing (enforced in Python, not left to the LLM) ──

def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def _tokens(text: str) -> list[str]:
    return [t for t in _norm(text).split() if len(t) > 2]


def evidence_found(quote: str, signal_texts: list[str]) -> bool:
    """True if a quoted piece of evidence really appears in today's signals (allowing light paraphrase)."""
    q = _tokens(quote)
    if len(q) < 2:
        return False
    qs = set(q)
    for text in signal_texts:
        words = set(_tokens(text))
        if len(qs & words) >= max(2, int(len(qs) * 0.6)):
            return True
    return False


def proof_problem(t: Trend, brand: BrandBrain, signal_texts: list[str] | None, grounded: bool) -> str:
    """Why a trend lacks real-world proof, or '' if it is fine.

    A trend must be something people are doing, not an idea written around the
    brand: no brand names in it, a recognisable hook, and evidence that appears in
    today's scan (or, for web-search trends, at least a quoted headline).
    """
    brand_words = {w for w in _tokens(brand.company)} | {_norm(p) for p in brand.products}
    shaped = " ".join([t.name, t.format_or_mechanic, t.recognisable_hook]).lower()
    if any(w and w in _norm(shaped).split() or (" " in w and w in _norm(shaped)) for w in brand_words):
        return "Written around the brand instead of describing what creators are doing"
    if not t.recognisable_hook.strip():
        return "No recognisable hook (format, line, event or sound) a viewer would spot in 2 seconds"
    if signal_texts is None:          # model-knowledge mode: nothing to check against
        return ""
    verified = [e for e in t.evidence if evidence_found(e, signal_texts)]
    if verified:
        return ""
    if grounded and "web_search" in t.sources and any(len(_tokens(e)) >= 3 for e in t.evidence):
        return ""
    return "No proof in today's scan: none of its quoted evidence matches a real post, video or headline"


def filter_trends(trends: list[Trend], brand: BrandBrain, allowed_sources: set[str],
                  signal_texts: list[str] | None = None, grounded: bool = False
                  ) -> tuple[list[Trend], list[RejectedTrend]]:
    """Drop sensitive / no-go / unproven / duplicate trends, fix sources and re-number ids."""
    kept: list[Trend] = []
    rejected: list[RejectedTrend] = []
    seen: set[str] = set()
    for t in trends:
        key = _norm(t.name)
        if key in seen:
            log.info("Trend Scout: dropped duplicate '%s'", t.name)
            continue
        seen.add(key)
        if t.sensitivity_flag:
            reason = f"Flagged sensitive: {t.sensitivity_reason or 'touches a no-go area'}"
            rejected.append(RejectedTrend(trend=t, reason=reason))
            continue
        hit = match_no_go(f"{t.name}. {t.description}", brand.no_go_topics)
        if hit:
            rejected.append(RejectedTrend(trend=t, reason=f"Matches no-go topic '{hit[0]}' (keyword: '{hit[1]}')"))
            continue
        problem = proof_problem(t, brand, signal_texts, grounded)
        if problem:
            rejected.append(RejectedTrend(trend=t, reason=problem))
            continue
        srcs = [s for s in dict.fromkeys(t.sources) if s in allowed_sources]
        t = t.model_copy(update={"sources": srcs or ["model_knowledge"]})
        kept.append(t)
    kept = kept[:MAX_TRENDS]
    kept = [t.model_copy(update={"id": f"t{i:02d}"}) for i, t in enumerate(kept, start=1)]
    for r in rejected:
        log.info("Trend Scout: rejected '%s': %s", r.trend.name, r.reason)
    return kept, rejected


# ── Grounding availability (remembered for the day) ─────────

def _grounding_key() -> str:
    return f"grounding_status:{date.today().isoformat()}"


def grounding_known_unavailable() -> bool:
    return db.cache_get(_grounding_key()) == "unavailable"


def _mark_grounding_unavailable() -> None:
    db.cache_put(_grounding_key(), "unavailable")


# ── Main entry point ────────────────────────────────────────

def scout_trends(
    brand: BrandBrain | None = None,
    client: GeminiClient | None = None,
    sources: list[Source] | None = None,
    emit: Emit | None = None,
    use_grounding: bool = True,
) -> ScoutResult:
    """Run the full Trend Scout step. Never crashes on a missing source."""
    brand = brand or load_brand()
    client = client or GeminiClient()
    emit = emit or (lambda m: log.info(m))
    res = ScoutResult()

    emit("🔎 Trend Scout: collecting signals…")
    run = run_sources(sources if sources is not None else all_sources(), demo_cache=client.demo_cache)
    res.source_reports = run.reports
    res.signal_count = len(run.signals)
    for r in run.reports:
        if r.status == "ok":
            emit(f"   ✓ {r.name}: {r.count} signals{' (cached)' if r.from_cache else ''}")
        else:
            emit(f"   – {r.name}: {r.message}")
    live_sources = {s.source for s in run.signals}

    system = load_prompt("trend_scout")
    trend_list: TrendList | None = None

    want_grounding = use_grounding and not grounding_known_unavailable()
    if want_grounding:
        emit("🌐 Trend Scout: analysing with Google Search grounding…")
        try:
            r = client.generate_structured(TrendList, build_prompt(brand, run.signals, grounding=True),
                                           system=system, grounding=True, temperature=0.4,
                                           cache_namespace="trend_scout", max_attempts=1)
            trend_list, res.grounding_used, res.grounding_sources = r.data, True, r.grounding_sources
        except Exception as exc:  # noqa: BLE001 - grounding is optional
            if not client.demo_cache:
                _mark_grounding_unavailable()
            msg = "Google Search grounding is not available on this key right now; using scraped signals only."
            log.warning("%s (%s)", msg, str(exc)[:120])
            res.warnings.append(msg)
            emit(f"   ⚠️ {msg}")

    if trend_list is None:
        if not run.signals:
            msg = ("No trend sources returned data and web search is unavailable, so trends come from the "
                   "model's general knowledge and are marked 'model_knowledge'. Add a YouTube key or check "
                   "the internet connection for real trends.")
            res.warnings.append(msg)
            emit(f"   ⚠️ {msg}")
        emit("🧠 Trend Scout: analysing signals…")
        r = client.generate_structured(TrendList, build_prompt(brand, run.signals, grounding=False),
                                       system=system, temperature=0.4, cache_namespace="trend_scout")
        trend_list = r.data

    allowed = live_sources | ({"web_search"} if res.grounding_used else set())
    texts = [f"{s.title} {s.detail}" for s in run.signals] or None
    res.trends, res.rejected = filter_trends(trend_list.trends, brand, allowed & VALID_SOURCES,
                                             signal_texts=texts, grounded=res.grounding_used)
    if len(res.trends) < MIN_TRENDS:
        msg = f"Only {len(res.trends)} usable trends today (target is {MIN_TRENDS}-{MAX_TRENDS})."
        res.warnings.append(msg)
        log.warning(msg)
    emit(f"🔎 Trend Scout: found {len(res.trends)} trends ({len(res.rejected)} rejected: unsafe or unproven)")
    return res


# ── CLI ─────────────────────────────────────────────────────

_BADGE = {"rising": "🔥 rising", "peaking": "⚡ peaking", "dying": "📉 dying"}


def print_result(res: ScoutResult) -> None:
    print("\nSources")
    for r in res.source_reports:
        mark = {"ok": "✅", "skipped": "⏭️ ", "failed": "⚠️ "}[r.status]
        extra = f"{r.count} signals" + (" (cached)" if r.from_cache else "") if r.status == "ok" else r.message
        print(f"  {mark} {r.name:14s} {extra}")
    print(f"  {'✅' if res.grounding_used else '⏭️ '} {'web_search':14s} "
          f"{'Google Search grounding used' if res.grounding_used else 'not available'}")

    print(f"\nTrends ({len(res.trends)})")
    for t in res.trends:
        print(f"\n  [{t.id}] {t.name}   {_BADGE[t.momentum]} · post within {t.urgency_hours}h")
        print(f"       {t.description}")
        print(f"       format: {t.format_or_mechanic}")
        if t.recognisable_hook:
            print(f"       hook:   {t.recognisable_hook}")
        for e in t.evidence[:3]:
            print(f"       proof:  “{e}”")
        print(f"       origin: {t.platform_origin} · audio: {t.audio_hint} · sources: {', '.join(t.sources)}")
    if res.rejected:
        print(f"\nRejected trends & why ({len(res.rejected)})")
        for r in res.rejected:
            print(f"  ✗ {r.trend.name}: {r.reason}")
    for w in res.warnings:
        print(f"\n⚠️  {w}")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Run the Trend Scout and print today's trends.")
    p.add_argument("--no-grounding", action="store_true", help="skip Google Search grounding")
    p.add_argument("--no-save", action="store_true", help="do not write trends to the database")
    args = p.parse_args(argv)

    config.ensure_dirs()
    try:
        res = scout_trends(use_grounding=not args.no_grounding, emit=print)
    except Exception as exc:  # noqa: BLE001 - plain-English failure for the CLI
        from core.errors import friendly_error
        print(f"\n❌ Trend Scout could not finish: {friendly_error(exc)}")
        return 1
    print_result(res)
    if not args.no_save:
        run_id = db.start_run()
        db.save_trends(run_id, res.trends, res.rejected)
        db.finish_run(run_id, "scout_only", {"trends": len(res.trends), "rejected": len(res.rejected),
                                             "grounding": res.grounding_used}, [])
        print(f"\nSaved to {config.DB_PATH} (run {run_id}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
