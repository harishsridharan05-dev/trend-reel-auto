"""③ AI Feasibility Judge: can this concept be a high-quality AI reel with our free tools?

The LLM only scores. The route is decided here in Python:
``ai`` only if the average score is ≥ 7 AND the lowest score is ≥ 4,
otherwise ``human``. Concepts that depend on someone else's IP are rejected.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Callable

from agents.schemas import SCORE_FIELDS, ContentConcept, JudgeAssessment, JudgeOutput, JudgeScores, Verdict
from core.brand import load_prompt
from core.gemini_client import GeminiClient
from core.logging_setup import get_logger
from tools.safety import sanitize_text, wrap_untrusted

log = get_logger(__name__)
Emit = Callable[[str], None]

AI_MIN_AVERAGE = 7.0
AI_MIN_SCORE = 4


def route_for(scores: JudgeScores) -> tuple[str, float, int]:
    """Apply the routing rule. Returns ``(route, average, minimum)``."""
    values = [getattr(scores, f) for f in SCORE_FIELDS]
    avg = round(sum(values) / len(values), 2)
    low = min(values)
    route = "ai" if avg >= AI_MIN_AVERAGE and low >= AI_MIN_SCORE else "human"
    return route, avg, low


def _clamp(scores: JudgeScores) -> JudgeScores:
    return JudgeScores(**{f: max(0, min(10, int(getattr(scores, f)))) for f in SCORE_FIELDS})


TREND_CAP_NO_ELEMENT = 3


def to_verdict(a: JudgeAssessment, concept: ContentConcept | None = None) -> Verdict:
    scores = _clamp(a.scores)
    if concept is not None and not concept.trend_element.strip():
        # A concept that can't say how the trend shows up is only using the trend as a label.
        scores = scores.model_copy(update={"trend_format_match": min(scores.trend_format_match, TREND_CAP_NO_ELEMENT)})
        if a.blocking_issue.strip().lower() in ("", "none"):
            a = a.model_copy(update={"blocking_issue": "the trend is only a label: nothing in the reel makes it recognisable"})
    route, avg, low = route_for(scores)
    tip = a.ai_adaptation_tip.strip() if route == "human" else ""
    return Verdict(concept_id=a.concept_id, scores=scores, average=avg, minimum=low, route=route,
                   blocking_issue=a.blocking_issue, reason=a.reason, ai_adaptation_tip=tip,
                   ip_risk=a.ip_risk, ip_note=a.ip_note, rejected=a.ip_risk)


def missing_verdict(concept_id: str) -> Verdict:
    """Fail safe: if the judge skipped a concept, send it to the human team."""
    zero = JudgeScores(**{f: 0 for f in SCORE_FIELDS})
    return Verdict(concept_id=concept_id, scores=zero, average=0.0, minimum=0, route="human",
                   blocking_issue="not assessed", reason="The judge did not return a verdict, so the team "
                   "should shoot it (safe default).")


def concepts_block(concepts: list[ContentConcept]) -> str:
    lines = [json.dumps({
        "concept_id": c.concept_id, "title": sanitize_text(c.title, 120),
        "pitch": sanitize_text(c.one_line_pitch, 250), "product_tie_in": sanitize_text(c.product_tie_in, 200),
        "scenes": [sanitize_text(s, 200) for s in c.scene_outline], "tone": sanitize_text(c.tone, 60),
        "trend_element": sanitize_text(c.trend_element, 250),
    }, ensure_ascii=False) for c in concepts]
    return wrap_untrusted(lines, label="concepts to judge")


@dataclass
class JudgeResult:
    verdicts: list[Verdict] = field(default_factory=list)

    def by_id(self) -> dict[str, Verdict]:
        return {v.concept_id: v for v in self.verdicts}


def judge_concepts(concepts: list[ContentConcept], client: GeminiClient | None = None,
                   emit: Emit | None = None) -> JudgeResult:
    """Score all concepts in one Gemini call and route each one."""
    client = client or GeminiClient()
    emit = emit or (lambda m: log.info(m))
    if not concepts:
        return JudgeResult()
    emit(f"⚖️ Feasibility Judge: scoring {len(concepts)} concepts…")
    from core.brand import brand_context, load_brand
    prompt = (f"{brand_context(load_brand())}\n\n{concepts_block(concepts)}\n\n"
              f"Assess all {len(concepts)} concepts. Apply the brand rules above too: a concept that "
              f"breaks one (e.g. needs something they forbid in AI video) is not AI-feasible.")
    r = client.generate_structured(JudgeOutput, prompt, system=load_prompt("feasibility_judge"),
                                   temperature=0.2, cache_namespace="feasibility_judge")
    got = {a.concept_id: a for a in r.data.assessments}
    verdicts = []
    for c in concepts:
        if c.concept_id in got:
            verdicts.append(to_verdict(got[c.concept_id], c))
        else:
            log.warning("Feasibility Judge: no verdict for %s; defaulting to human", c.concept_id)
            verdicts.append(missing_verdict(c.concept_id))
    n_ai = sum(v.route == "ai" and not v.rejected for v in verdicts)
    n_rej = sum(v.rejected for v in verdicts)
    emit(f"⚖️ Feasibility Judge: {n_ai} → 🤖 AI reel, {len(verdicts) - n_ai - n_rej} → 🎬 team shoot"
         + (f", {n_rej} rejected (IP risk)" if n_rej else ""))
    return JudgeResult(verdicts=verdicts)
