"""Milestone 1 smoke test: one structured Gemini call, then the same call from cache.

Run:  python -m scripts.hello_gemini
"""
from __future__ import annotations

import sys
import time

from pydantic import BaseModel, Field

import config
from core.brand import load_brand, load_prompt
from core.gemini_client import GeminiClient, GeminiNotConfigured
from core.logging_setup import get_logger
from core.retry import QuotaExhausted

log = get_logger("hello")


class Hello(BaseModel):
    greeting: str = Field(description="One-line greeting in the brand voice")
    brand: str
    structured_output_ok: bool
    fun_fact: str = Field(description="A one-sentence fun fact about the brand's industry in India")


def main() -> int:
    config.ensure_dirs()
    brand = load_brand()
    client = GeminiClient()
    try:
        print("Models available to this key:")
        names = client.list_models()
        flash = [n for n in names if "flash" in n]
        print("  " + "\n  ".join(flash or names[:20]))
        print(f"Configured: reasoning={config.MODEL_REASONING} cheap={config.MODEL_CHEAP}\n")

        prompt = f"Brand: {brand.company}. Brand voice: {brand.brand_voice}."
        for label in ("live", "repeat"):
            t0 = time.perf_counter()
            res = client.generate_structured(Hello, prompt, system=load_prompt("hello"),
                                             model=config.MODEL_CHEAP, cache_namespace="hello")
            dt = time.perf_counter() - t0
            print(f"[{label}] from_cache={res.from_cache} in {dt:.2f}s")
            print("  " + res.data.model_dump_json(indent=2).replace("\n", "\n  "))
    except GeminiNotConfigured as e:
        print(f"❌ {e}")
        return 1
    except QuotaExhausted as e:
        print(f"⏳ {e}")
        return 2
    except Exception as e:  # noqa: BLE001 - show a readable reason instead of a traceback
        msg = str(e)
        if "NOT_FOUND" in msg or "no longer available" in msg:
            print("❌ A configured model is not available to this key. "
                  f"Pick one from the list above and set it in config.py or .env.\n   Details: {msg[:200]}")
        else:
            print(f"❌ Gemini call failed: {msg[:300]}")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
