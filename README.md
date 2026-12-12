# TrendReel Agent (Zepto concept demo)

> **Internal concept demo · Not affiliated with Zepto.**

A multi-agent system that scans current trends, pairs them with a brand's products, decides whether each idea should be an **AI-generated reel** or a **team shoot**, and produces either a finished MP4 or a shoot-ready call sheet. Runs on free tools only (Gemini free tier).

Status: **Milestone 9 (Telegram approvals, safety layer, Demo Cache Mode)**. A full setup guide arrives in Milestone 10.

## Quick start (so far)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # add GEMINI_API_KEY
python -m scripts.hello_gemini
python -m pytest -q
streamlit run app.py              # ★ the UI: scan, review, approve, calendar
python graph.py --scan            # ★ the whole pipeline in one go (about 10 min), prints a summary
python -m agents.trend_scout     # today's trends
python -m scripts.concepts       # trends → concepts → judge scores → AI / team route
python -m scripts.team_briefs    # call sheets + PDFs for team-routed concepts (outputs/scripts/)
python -m scripts.ai_reel        # one AI reel MP4 + self-review (outputs/reels/); --concept c04, --no-review
```

### The UI (`streamlit run app.py`)

| Screen | What you can do |
|---|---|
| 📡 Trend Radar | **Scan Trends Now** with a live agent feed; trend cards with momentum and a countdown; rejected trends and why |
| 💡 Concepts & Routing | Pitch, product tie-in, radar chart of the 5 judge scores, route badge, reason, AI tip; switch a concept between AI and team; render or brief it |
| 🎞️ AI Reel Studio | 9:16 player, step tracker, self-review report, storyboard thumbnails with prompts, **Regenerate scene**, approve, download MP4, AI-label badge; render deferred reels |
| 🎬 Team Shoot Briefs | Call sheet, shot list, cast, props, caption with a copy button, PDF download, approve |
| 🗓️ Content Calendar | Week view of approved items (AI in purple, team in pink); mark items as shot or posted |
| 🏷️ Brand Setup | Edit the Brand Brain, team roster and colours; upload product photos |

- **Demo Cache Mode** (sidebar): *Scan* replays the last successful run's feed and shows its results, with no API calls. Use it when presenting.
- Approving asks for a posting date; the item then appears in the calendar. Nothing is ever posted by the app.
- Long jobs (scan, rendering) run in the background; their feed updates live at the top of the screen that started them.

### Telegram approvals

1. In Telegram, message **@BotFather** → `/newbot` → copy the token into `.env` as `TELEGRAM_BOT_TOKEN`.
2. Run `python -m bot.telegram_bot` and send your bot any message. The bot doesn't reply, but the terminal prints your chat id. Put it in `.env` as `TELEGRAM_ALLOWED_CHAT_IDS` (comma-separate several) and restart the bot.
3. In the bot: `/pending` lists items waiting for approval with ✅ Approve / ✖️ Reject buttons; `/calendar` shows this week. In the UI, **📨 Send to Telegram** sends a reel (video) or brief (PDF) with the same buttons. After each scan the approvers get a summary.

Approving in Telegram schedules the item for the next day in the Content Calendar. Chats that aren't on the allow-list get no reply and can't press buttons. Nothing is ever posted.

### Safety layer

- **Prompt injection:** scraped text is cleaned (links, HTML, "ignore previous instructions"…) and wrapped in `<untrusted_data>`; agents only pass structured JSON to each other.
- **Brand safety on every caption, script and voiceover:** no-go topics, alcohol/tobacco/gambling, named competitors, offers that aren't in `dummy_offers`, guaranteed-time claims. Problems show as "Check before posting" in the UI, PDF and Telegram. Gemini's own safety filters are on for every call.
- **Self-review** also fails a reel if alcohol, tobacco, weapons or gambling is visible, or another company's logo.
- **IP:** the Judge rejects concepts that depend on someone else's characters, songs or logos.
- **AI label:** every AI reel has `ai_generated = true` and an "AI label required when posting" badge.
- **Model weights** only from the official Hugging Face repos listed in `tools/hf_guard.py`.

### Demo Cache Mode

Turn it on in the UI sidebar, or set `DEMO_CACHE=1`, or run `python graph.py --replay`. It replays the last successful run (its feed and its results) with no API calls, so a demo still works when the free quota has run out. Buttons that would call the APIs are disabled while it's on.

### Daily scan (optional)

`python -m scripts.daily_scan --at 09:00` runs the full scan every day (APScheduler) and sends the Telegram summary.

### The full pipeline (`graph.py`)

```
trend_scout → content_writer → feasibility_judge
   [route_after_judge]     → ai_reel_agent | team_script_agent | approval_queue
ai_reel_agent → ai_review
   [route_after_ai_review] → ai_reel_agent (fix + retry, max 2) | ai_done
ai_done
   [route_after_ai_done]   → next AI concept | team_script_agent | approval_queue
team_script_agent → approval_queue → end
```

- Options: `--max-reels N` (default `MAX_AI_REELS_PER_RUN=2`, best judge scores first; the rest are marked *deferred*), `--no-review`, `--no-grounding`, `--diagram` (prints the graph as Mermaid).
- AI reels that fail self-review, or fail to render, become team call sheets in the same batched call as the team concepts.
- Each step's progress lines are printed, kept in the run's log in the database, and can be streamed to the UI (`run_pipeline(events=queue)`).
- A step that fails (e.g. quota) ends the run as `failed` with a plain-English reason; nothing is ever posted.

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

- **Captions**: faster-whisper (small, CPU, official `Systran/faster-whisper-small`) gives word timings; words are highlighted one by one in the brand pink. If Whisper isn't available, timings are estimated from each line's length.
- **Music**: drop royalty-free tracks in `assets/music/`, named by mood: `upbeat_1.mp3`, `dramatic_1.mp3`, `chill_1.mp3`, `funny_1.mp3`. The storyboard picks a mood and the track is ducked to about 15% under the voice. No tracks → voice only, with a warning.
- **Product cut-outs**: real product photos get their background removed once with BRIA RMBG-1.4 (official `briaai/RMBG-1.4` ONNX weights, run with onnxruntime) and cached in `cache/media/cutouts/`. Its licence allows non-commercial use, which fits an internal demo; review it before any commercial use. Photos that already have transparency are used as they are, and a simple colour-key cut-out is the fallback.
- **Self-review**: each MP4 is uploaded to Gemini, which returns a JSON critique (hook, product, captions, pacing, tone, third-party logos, quality 0–10, per-scene fixes). A reel passes only if the reviewer passes it, quality ≥ 6 and no other company's branding is visible. Failing reels get the named scenes fixed and re-rendered, at most 2 retries; still failing → a team call sheet is written instead, with the reason. Every attempt and report is stored in `ai_reels`.
- Pixabay results are only used when their tags share a word with the scene's keywords, because its video search often returns unrelated clips.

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
| `tools/captions.py`, `tools/music.py`, `tools/cutout.py` | Word-timed captions, mood-picked ducked music, product background removal |
| `tools/review.py` | ⑤ Gemini video self-review and the pass rule |
| `app.py`, `ui/` | Streamlit UI: `ui/data.py` (DB reads/updates), `ui/actions.py` (button jobs), `ui/jobs.py` (background threads), `ui/screens/` (one file per screen) |
| `bot/telegram_bot.py`, `tools/telegram_approvals.py` | Telegram approval bot (allow-listed chats only) and sending from the UI |
| `tools/hf_guard.py` | Official Hugging Face repos allow-list |
| `scripts/daily_scan.py` | Optional daily schedule |
| `graph.py` | ⑦ LangGraph state graph, conditional routing, CLI (`--scan`) |
| `agents/schemas.py` | Pydantic models passed between agents |
| `tools/sources/` | One module per trend source |
| `tools/safety.py` | Injection guard (`<untrusted_data>`), no-go keyword filter |
