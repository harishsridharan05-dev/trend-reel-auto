"""Thin wrapper around the ``google-genai`` SDK.

Features
--------
* Structured output: pass a Pydantic model, get a validated instance back.
* Google Search grounding (optional). Older models cannot combine grounding
  with ``response_schema``, so in that case the schema is put in the prompt
  and the reply is parsed and validated in Python.
* Retry with backoff on 429 / RESOURCE_EXHAUSTED / 5xx (see ``core.retry``).
* SQLite cache: an identical request on the same day is answered from the
  database without spending quota.
* ``DEMO_CACHE`` mode: never call the API; serve the newest cached answer
  regardless of date, or fail with a clear message.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Type, TypeVar

from pydantic import BaseModel, ValidationError

import config
from core import db
from core.logging_setup import get_logger
from core.retry import QuotaExhausted, with_retry

log = get_logger(__name__)
M = TypeVar("M", bound=BaseModel)


class GeminiNotConfigured(RuntimeError):
    """Raised when GEMINI_API_KEY is missing."""


class CacheMiss(RuntimeError):
    """Raised in DEMO_CACHE mode when there is nothing cached to replay."""


@dataclass
class GeminiResult:
    """What a structured call returns: the parsed model plus metadata."""

    data: BaseModel
    from_cache: bool = False
    grounding_sources: list[dict[str, str]] = field(default_factory=list)
    model: str = ""


_JSON_BLOCK = re.compile(r"```(?:json)?\s*(\{.*\}|\[.*\])\s*```", re.DOTALL)


def extract_json(text: str) -> Any:
    """Pull the first JSON object/array out of free text (fenced or bare)."""
    m = _JSON_BLOCK.search(text)
    if m:
        return json.loads(m.group(1))
    start = min((i for i in (text.find("{"), text.find("[")) if i != -1), default=-1)
    if start == -1:
        raise ValueError("no JSON found in model reply")
    end = max(text.rfind("}"), text.rfind("]"))
    return json.loads(text[start : end + 1])


def safety_settings() -> list:
    """Gemini's own content filters on every call (brand safety layer, on top of our keyword checks)."""
    from google.genai import types

    cats = ("HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT",
            "HARM_CATEGORY_DANGEROUS_CONTENT")
    return [types.SafetySetting(category=c, threshold="BLOCK_MEDIUM_AND_ABOVE") for c in cats]


class GeminiClient:
    """Structured-output Gemini client with retry and caching.

    ``sdk_client`` can be injected for tests; it must expose
    ``models.generate_content(model=..., contents=..., config=...)``.
    """

    def __init__(self, api_key: str | None = None, sdk_client: Any | None = None, demo_cache: bool | None = None):
        self.demo_cache = config.DEMO_CACHE if demo_cache is None else demo_cache
        self._sdk = sdk_client
        self._api_key = api_key or config.GEMINI_API_KEY
        db.init_db()

    # ── SDK access ────────────────────────────────────────
    @property
    def sdk(self) -> Any:
        if self._sdk is None:
            if not self._api_key:
                raise GeminiNotConfigured(
                    "No Gemini API key found. Add GEMINI_API_KEY to the .env file "
                    "(free key: https://aistudio.google.com/apikey)."
                )
            from google import genai

            self._sdk = genai.Client(api_key=self._api_key)
        return self._sdk

    def list_models(self) -> list[str]:
        """Names of models this key can call with generateContent."""
        names = []
        for m in with_retry(lambda: list(self.sdk.models.list()), what="Gemini list models"):
            actions = getattr(m, "supported_actions", None) or []
            if not actions or "generateContent" in actions:
                names.append(m.name.removeprefix("models/"))
        return sorted(names)

    def generate_image(self, prompt: str, *, model: str | None = None, aspect_ratio: str = "9:16",
                       max_attempts: int = 1) -> bytes:
        """Generate one image and return its bytes (PNG/JPEG). Raises on failure or quota."""
        from google.genai import types

        model = model or config.MODEL_IMAGE
        if self.demo_cache:
            raise CacheMiss("Demo Cache Mode: image generation is off.")
        cfg = types.GenerateContentConfig(response_modalities=["IMAGE"], safety_settings=safety_settings(),
                                          image_config=types.ImageConfig(aspect_ratio=aspect_ratio))
        resp = with_retry(lambda: self.sdk.models.generate_content(model=model, contents=prompt, config=cfg),
                          what="Gemini image", max_attempts=max_attempts)
        for cand in resp.candidates or []:
            for part in (cand.content.parts if cand.content else []) or []:
                data = getattr(getattr(part, "inline_data", None), "data", None)
                if data:
                    log.info("Gemini image (%s): ok", model)
                    return data
        raise RuntimeError("Gemini returned no image (it may have been blocked by safety filters).")

    # ── Main entry point ──────────────────────────────────
    def generate_structured(
        self,
        schema: Type[M],
        prompt: str,
        *,
        system: str | None = None,
        model: str | None = None,
        grounding: bool = False,
        temperature: float = 0.7,
        cache_namespace: str = "gemini",
        use_cache: bool = True,
        max_attempts: int | None = None,
    ) -> GeminiResult:
        """Ask Gemini for JSON matching ``schema`` and return it validated.

        ``max_attempts`` overrides the retry count (e.g. 1 for an optional
        feature such as Search grounding that should fail fast).
        """
        if model is None:
            return self._with_fallbacks(schema, prompt, system=system, grounding=grounding, temperature=temperature,
                                        cache_namespace=cache_namespace, use_cache=use_cache,
                                        max_attempts=max_attempts)
        key = db.cache_key(
            cache_namespace,
            {"model": model, "system": system, "prompt": prompt, "schema": schema.model_json_schema(),
             "grounding": grounding, "temperature": temperature},
        )

        if use_cache or self.demo_cache:
            cached = db.cache_get(key, same_day_only=not self.demo_cache)
            if cached is not None:
                log.info("Gemini %s (%s): served from cache", schema.__name__, model)
                return GeminiResult(
                    data=schema.model_validate(cached["data"]), from_cache=True,
                    grounding_sources=cached.get("sources", []), model=model,
                )
        if self.demo_cache:
            raise CacheMiss(
                f"Demo Cache Mode is on but there is no saved answer for this {schema.__name__} step. "
                "Run one live scan first (with Demo Cache Mode off)."
            )

        data, sources = self._call(schema, prompt, system=system, model=model, grounding=grounding,
                                   temperature=temperature, max_attempts=max_attempts)
        db.cache_put(key, {"data": data.model_dump(mode="json"), "sources": sources})
        return GeminiResult(data=data, from_cache=False, grounding_sources=sources, model=model)

    def _with_fallbacks(self, schema: Type[M], prompt: str, **kw) -> GeminiResult:
        """Reasoning call on MODEL_REASONING; on a used-up daily quota, the next Flash model in REASONING_FALLBACKS."""
        models = list(dict.fromkeys([config.MODEL_REASONING, *config.REASONING_FALLBACKS]))
        last: Exception | None = None
        for i, m in enumerate(models):
            try:
                return self.generate_structured(schema, prompt, model=m, **kw)
            except QuotaExhausted as exc:
                last = exc
                if "today's free-tier limit" not in str(exc) or i == len(models) - 1:
                    raise
                log.warning("Gemini %s: daily quota used up on %s, trying %s", schema.__name__, m, models[i + 1])
        raise last  # pragma: no cover - loop always returns or raises

    # ── Internals ─────────────────────────────────────────
    def _call(self, schema: Type[M], prompt: str, *, system: str | None, model: str,
              grounding: bool, temperature: float,
              max_attempts: int | None = None) -> tuple[M, list[dict[str, str]]]:
        from google.genai import types

        cfg: dict[str, Any] = {"temperature": temperature, "safety_settings": safety_settings()}
        if system:
            cfg["system_instruction"] = system
        contents = prompt
        if grounding:
            # Schema in the prompt; parse ourselves (grounding + response_schema
            # is not supported on every model).
            cfg["tools"] = [types.Tool(google_search=types.GoogleSearch())]
            contents = (
                f"{prompt}\n\nReturn ONLY a JSON object (no prose, no markdown) that matches this JSON Schema:\n"
                f"{json.dumps(schema.model_json_schema(), ensure_ascii=False)}"
            )
        else:
            cfg["response_mime_type"] = "application/json"
            cfg["response_schema"] = schema

        def do_call() -> Any:
            return self.sdk.models.generate_content(
                model=model, contents=contents, config=types.GenerateContentConfig(**cfg)
            )

        last_err: Exception | None = None
        for parse_attempt in range(2):  # one re-ask if the JSON is malformed
            resp = with_retry(do_call, what=f"Gemini {schema.__name__}", max_attempts=max_attempts)
            try:
                parsed = getattr(resp, "parsed", None)
                if isinstance(parsed, schema):
                    data = parsed
                else:
                    data = schema.model_validate(extract_json(resp.text or ""))
                log.info("Gemini %s (%s): ok", schema.__name__, model)
                return data, _grounding_sources(resp)
            except (ValidationError, ValueError, json.JSONDecodeError) as exc:
                last_err = exc
                log.warning("Gemini %s: reply did not match schema (attempt %d): %s",
                            schema.__name__, parse_attempt + 1, str(exc)[:200])
        raise RuntimeError(f"Gemini returned data in the wrong shape for {schema.__name__}.") from last_err


def _grounding_sources(resp: Any) -> list[dict[str, str]]:
    """Extract web sources from grounding metadata, if any."""
    out: list[dict[str, str]] = []
    try:
        meta = resp.candidates[0].grounding_metadata
        for chunk in (meta.grounding_chunks or []) if meta else []:
            web = getattr(chunk, "web", None)
            if web and web.uri:
                out.append({"title": web.title or "", "uri": web.uri})
    except (AttributeError, IndexError, TypeError):
        pass
    return out
