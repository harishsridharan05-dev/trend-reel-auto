# TrendReel Agent (Zepto concept demo)

> **Internal concept demo · Not affiliated with Zepto.**

A multi-agent system that scans current trends, pairs them with a brand's products, decides whether each idea should be an **AI-generated reel** or a **team shoot**, and produces either a finished MP4 or a shoot-ready call sheet. Runs on free tools only (Gemini free tier).

Status: **Milestone 1 (scaffold)**. A full setup guide arrives in Milestone 10.

## Quick start (so far)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add GEMINI_API_KEY
python -m scripts.hello_gemini
python -m pytest -q
```

## Layout

| Path | What |
|---|---|
| `config.py` | Model names, paths, flags (`DEMO_CACHE`, `VOICE_PROVIDER`) |
| `brand_brain.json` | Brand memory read by every agent |
| `core/gemini_client.py` | Structured output, Search grounding, retry and backoff, same-day SQLite cache, demo replay |
| `core/retry.py` | Exponential backoff for 429/RESOURCE_EXHAUSTED/5xx, with plain-English quota errors |
| `core/db.py` | SQLite schema (`db/content.db`) and API cache |
| `core/logging_setup.py` | Logging that redacts keys |
| `prompts/` | One system prompt per agent (`.md`) |
| `agents/`, `tools/` | Filled in from Milestone 2 onward |
