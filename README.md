# TrendReel Agent (Zepto concept demo)

> **Internal concept demo · Not affiliated with Zepto.**

A multi-agent system that scans current trends, pairs them with a brand's products, decides whether each idea should be an **AI-generated reel** or a **team shoot**, and produces either a finished MP4 or a shoot-ready call sheet. Runs on free tools only (Gemini free tier).

Status: **Milestone 5 (AI Reel Producer v1)**. A full setup guide arrives in Milestone 10.

## Quick start (so far)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add GEMINI_API_KEY
python -m scripts.hello_gemini
python -m pytest -q
python -m agents.trend_scout     # today's trends
python -m scripts.concepts       # trends → concepts → judge scores → AI / team route
python -m scripts.team_briefs    # call sheets + PDFs for team-routed concepts (outputs/scripts/)
python -m scripts.ai_reel        # one AI reel MP4 (outputs/reels/), --concept c04 to choose
```

### Trend sources

Every source is optional. A missing key or blocked site is skipped with a warning and the scan carries on.

| Source | Key | Notes |
|---|---|---|
| YouTube (India trending + recent Shorts) | `YOUTUBE_API_KEY` | ~200 of 10,000 free daily units per scan |
| Google News RSS | none | top stories, entertainment, viral searches |
| Google Trends | none | public daily-trends RSS; `pytrends` as fallback |
| Reddit | `REDDIT_CLIENT_ID` / `_SECRET` | skipped if unset |
| Instagram via Apify | `APIFY_TOKEN` | skipped if unset |
| Google Search grounding | (Gemini key) | tried once a day; skipped if the free tier refuses it |

### AI reel visuals and voice

- **Visuals**, per scene, in `VISUAL_PROVIDERS` order: Gemini image → Pixabay (`PIXABAY_API_KEY`) → Pexels (optional) → built-in brand-colour graphic (always works).
- **Voice**: Kokoro (local CPU, needs Python 3.10–3.12; first run downloads ~330 MB from the official `hexgrad/Kokoro-82M` repo) → edge-tts (`en-IN-NeerjaNeural`, needs internet) → silent.
- **Product photos**: put real ones in `assets/products/<key>.png` (e.g. `snacks-beverages.png`); placeholders are generated until then.

If every source is down, trends come from the model's general knowledge and are labelled `model_knowledge`.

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
| `agents/trend_scout.py` | ① Trend Scout: sources → Gemini → safety filter |
| `agents/content_writer.py` | ② Concepts with a natural product tie-in (or NO_FIT); offers checked against `dummy_offers` |
| `agents/feasibility_judge.py` | ③ Scores 5 criteria; route decided in Python: AI only if average ≥ 7 and every score ≥ 4; IP-dependent concepts rejected |
| `agents/team_script_agent.py` | ④A Call sheets: hook, shot list, cast from the roster, props, royalty-free audio, caption/hashtags (Flash-Lite), don'ts, AI alternative |
| `tools/pdf.py` | Branded call-sheet PDF (bundled Poppins font, OFL) |
| `agents/ai_reel_agent.py` | ④B Storyboard → visuals → voice → assembly; `ai_generated = true` |
| `tools/visuals.py`, `tools/voice.py`, `tools/assembly.py` | Visual fallback chain, Kokoro/edge-tts voice, MoviePy render with watermark and end card |
| `agents/schemas.py` | Pydantic models passed between agents |
| `tools/sources/` | One module per trend source |
| `tools/safety.py` | Injection guard (`<untrusted_data>`), no-go keyword filter |
