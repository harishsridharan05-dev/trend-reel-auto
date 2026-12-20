"""② Content Writer: turn trends into reel concepts with a natural product tie-in.

One batched Gemini call for all trends. Code then enforces what must not be
left to the LLM: every offer comes from ``dummy_offers``, brand-safety
keywords, one concept per trend and stable ids.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

from agents.schemas import ContentConcept, NoFit, Trend, WriterOutput
from core.brand import BrandBrain, load_brand, load_prompt
from core.gemini_client import GeminiClient
from core.logging_setup import get_logger
from tools.safety import match_no_go, sanitize_text, strip_invented_offers, validate_offer, wrap_untrusted

log = get_logger(__name__)
Emit = Callable[[str], None]


@dataclass
class WriterResult:
    concepts: list[ContentConcept] = field(default_factory=list)
    no_fit: list[NoFit] = field(default_factory=list)
    offers_removed: list[str] = field(default_factory=list)


def brand_summary(brand: BrandBrain) -> str:
    """The parts of the Brand Brain the writer needs (trusted: we own this file)."""
    return json.dumps({
        "company": brand.company, "category": brand.category, "core_promise": brand.core_promise,
        "products": brand.products, "usp": brand.usp, "target_audience": brand.target_audience,
        "brand_voice": brand.brand_voice, "dummy_offers": brand.dummy_offers, "no_go_topics": brand.no_go_topics,
    }, ensure_ascii=False, indent=1)


def trends_block(trends: list[Trend]) -> str:
    """Trends originate from scraped text, so they are sanitised and fenced as data."""
    lines = []
    for t in trends:
        lines.append(json.dumps({
            "id": t.id, "name": sanitize_text(t.name, 100), "description": sanitize_text(t.description, 300),
            "format": sanitize_text(t.format_or_mechanic, 250), "audio": sanitize_text(t.audio_hint, 100),
            "momentum": t.momentum, "urgency_hours": t.urgency_hours,
        }, ensure_ascii=False))
    return wrap_untrusted(lines, label="today's trends")


def build_prompt(brand: BrandBrain, trends: list[Trend]) -> str:
    return (f"Brand profile:\n{brand_summary(brand)}\n\n{trends_block(trends)}\n\n"
            f"Write concepts for the {len(trends)} trends above. Every trend id must appear exactly once, "
            "in concepts or in no_fit.")


_BEAT_PREFIX = re.compile(r"^\s*(beat|scene|shot)?\s*\d+\s*[:.)\-–]\s*", re.IGNORECASE)


def _clean_concept(c: ContentConcept, brand: BrandBrain, removed: list[str]) -> ContentConcept:
    """Strip invented offers from every text field and canonicalise the offer."""
    def clean(text: str) -> str:
        out, gone = strip_invented_offers(text, brand.dummy_offers)
        removed.extend(gone)
        return out

    offer = validate_offer(c.offer, brand.dummy_offers)
    if c.offer and not offer:
        removed.append(c.offer)
    return c.model_copy(update={
        "title": clean(c.title), "one_line_pitch": clean(c.one_line_pitch),
        "product_tie_in": clean(c.product_tie_in),
        "scene_outline": [s for s in (clean(_BEAT_PREFIX.sub("", b)) for b in c.scene_outline) if s],
        "offer": offer,
    })


def postprocess(raw: WriterOutput, trends: list[Trend], brand: BrandBrain) -> WriterResult:
    """Validate the writer's output against the trends and brand rules."""
    res = WriterResult()
    trend_ids = [t.id for t in trends]
    used: set[str] = set()

    for c in raw.concepts:
        if c.trend_id not in trend_ids:
            log.warning("Content Writer: dropped concept '%s' for unknown trend %s", c.title, c.trend_id)
            continue
        if c.trend_id in used:
            continue  # one concept per trend
        c = _clean_concept(c, brand, res.offers_removed)
        text = " ".join([c.title, c.one_line_pitch, c.product_tie_in, *c.scene_outline])
        hit = match_no_go(text, brand.no_go_topics)
        if hit:
            res.no_fit.append(NoFit(trend_id=c.trend_id,
                                    reason=f"Brand-safety check: concept touched '{hit[0]}' ('{hit[1]}')"))
            used.add(c.trend_id)
            continue
        if len(c.scene_outline) < 2:
            res.no_fit.append(NoFit(trend_id=c.trend_id, reason="Concept came back without a usable scene outline"))
            used.add(c.trend_id)
            continue
        used.add(c.trend_id)
        res.concepts.append(c)

    for nf in raw.no_fit:
        if nf.trend_id in trend_ids and nf.trend_id not in used:
            res.no_fit.append(nf)
            used.add(nf.trend_id)
    for tid in trend_ids:
        if tid not in used:
            res.no_fit.append(NoFit(trend_id=tid, reason="The writer returned nothing for this trend"))

    order = {tid: i for i, tid in enumerate(trend_ids)}
    res.concepts.sort(key=lambda c: order[c.trend_id])
    res.no_fit.sort(key=lambda n: order[n.trend_id])
    res.concepts = [c.model_copy(update={"concept_id": f"c{i:02d}"}) for i, c in enumerate(res.concepts, start=1)]
    for o in res.offers_removed:
        log.warning("Content Writer: removed invented offer: %s", o[:120])
    return res


def write_concepts(trends: list[Trend], brand: BrandBrain | None = None, client: GeminiClient | None = None,
                   emit: Emit | None = None) -> WriterResult:
    """Run the Content Writer step (one Gemini call)."""
    brand = brand or load_brand()
    client = client or GeminiClient()
    emit = emit or (lambda m: log.info(m))
    if not trends:
        emit("✍️ Content Writer: no trends to write for")
        return WriterResult()
    emit(f"✍️ Content Writer: pairing {len(trends)} trends with {brand.company} products…")
    r = client.generate_structured(WriterOutput, build_prompt(brand, trends), system=load_prompt("content_writer") + "\n\n" + load_prompt("reel_playbook"),
                                   temperature=0.8, cache_namespace="content_writer")
    res = postprocess(r.data, trends, brand)
    emit(f"✍️ Content Writer: {len(res.concepts)} concepts, {len(res.no_fit)} trends with no natural fit")
    return res
