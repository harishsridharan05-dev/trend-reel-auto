# TrendReel Agent (MediSim VR)

> **Draft content for internal review.** The active brand is **MediSim VR** (IIT Madras–incubated VR medical training). Every reel carries a small watermark, no logo is ever generated, and nothing is posted automatically.

### Brands

Each brand is a profile in `brands/` that every agent reads: products, voice, audience, **key facts** (the only statistics content may state), **brand rules**, content pillars, story ideas, trend search terms, Reddit communities and competitors (never named).

- `brands/medisimvr.json`: the active brand (default). Built from the company profile PDF and public sources.
- `brands/zepto.json`: the original quick-commerce example.

Switch with `BRAND=zepto` in `.env` (or point `BRAND_BRAIN_PATH` at any JSON file). Trend sources also search the brand's own terms and communities, so MediSim scans look at medical-student life, NEET PG, nursing and healthcare-VR news as well as general Indian trends.

TrendReel finds what is trending in India today, pairs each trend with a brand's products, and decides whether each idea can be made as an **AI-generated reel** or should be **shot by the office team**. It then makes either a finished vertical MP4 or a shoot-ready call sheet (PDF). A person approves everything; **nothing is ever posted automatically.**

It runs on the free Gemini API, YouTube, Google News/Trends and Pixabay. With an **ElevenLabs** key (optional, paid) the reels get an ElevenLabs voice and custom music, and AI video clips on plans that allow them through the API. Without it, everything still works on free, open-source tools at ₹0.

![Trend Radar](samples/screenshots/1_trend_radar.jpg)

**Want to see results before installing anything?** Open [`samples/`](samples/): two finished reels, three call-sheet PDFs and screenshots of every screen.

---

## Setup (about 10 minutes)

### 1. Install (5 min)

You need **Python 3.12** (3.10–3.12 all work; on 3.13 the main voice, Kokoro, isn't available yet, so the app uses a backup voice). Check with `python --version`. Get Python from python.org if needed. You do **not** need to install FFmpeg; it comes with the packages.

```bash
python -m venv .venv
```
```bash
source .venv/bin/activate
```
(On Windows: `.venv\Scripts\activate`.)
```bash
pip install -r requirements.txt
```
```bash
cp .env.example .env
```
(On Windows: `copy .env.example .env`.)

### 2. Get the free keys (5 min)

Open `.env` in any text editor and paste each key after the `=`. Keys stay on your computer; never share them or commit `.env`.

| Key | Needed? | How to get it (all free) |
|---|---|---|
| `GEMINI_API_KEY` | **Required** | Go to https://aistudio.google.com/apikey, sign in with a Google account, click **Create API key**, copy it. |
| `YOUTUBE_API_KEY` | Recommended | Go to https://console.cloud.google.com, create a project, open **APIs & Services → Library**, enable **YouTube Data API v3**, then **Credentials → Create credentials → API key**. |
| `PIXABAY_API_KEY` | Recommended | Sign up at https://pixabay.com, then open https://pixabay.com/api/docs/. Your key is shown in green under "key". |
| `REDDIT_CLIENT_ID` / `_SECRET` | Optional | https://www.reddit.com/prefs/apps → create a "script" app. |
| `APIFY_TOKEN` | Optional | https://console.apify.com → Settings → Integrations (Instagram hashtags). |
| `PEXELS_API_KEY` | Optional | Pexels paused new keys in 2026; only fill it in if you already have one. |
| `ELEVENLABS_API_KEY` | Optional (paid) | https://elevenlabs.io → profile → **API Keys** → create a key with Text to Speech, Music and Video access. Voice and music work on every paid plan. **AI video through the API needs the Pro plan or higher**; on Starter the video scenes use Pixabay stock or Gemini images instead. |
| `TELEGRAM_BOT_TOKEN` | Optional | Only for phone approvals; see [Telegram approvals](#telegram-approvals-optional). |

Any optional key you leave empty is simply skipped with a warning; the app still works.

### 3. Check everything

```bash
python -m scripts.check_setup
```

It checks Python, packages, the video tool, your keys (with one tiny test call each), the Gemini models, music, product photos and disk space. Each line is ✅ fine, ⚠️ works but could be better, or ❌ must fix, with the fix written underneath.

### 4. Run it

```bash
streamlit run app.py
```

Your browser opens the app. On the **📡 Trend Radar** screen, either click **🔍 Scan Trends Now** (a real scan, about 10 minutes) or **📦 Load the sample run** to explore ready-made results straight away.

### Make it look like your brand (optional)

- **Product photos:** put real photos in `assets/products/`, named after the product in lower case with dashes (MediSim: `clinical-skills-vr`, `virtual-patients`, `3d-anatomy`, `ai-competency-analytics`, `vr-simulation-lab`, already taken from the company brochure), as `.png`, `.jpg` or `.webp`, or upload them on the 🏷️ Brand Setup screen. With the profile's `product_photo_style` set to `cutout` the background is removed; with `card` (MediSim) the whole photo is shown in a rounded card. Until a photo exists, reels show a "PRODUCT PHOTO HERE" placeholder card.
- **Music:** download 3–5 royalty-free tracks from https://pixabay.com/music/ into `assets/music/`, named by mood: `upbeat_1.mp3`, `dramatic_1.mp3`, `chill_1.mp3`, `funny_1.mp3`. Without them, reels have voice only.
- **Brand details, team roster, colours:** edit them on the 🏷️ Brand Setup screen (saved to the active `brands/<name>.json`).

---

## Demo script for presenting (about 8 minutes)

**The day before:** run one real scan (`python graph.py --scan` or the button) so today's results are saved. If quota runs out, run `python -m scripts.sample_data load` instead. Then turn on **Demo Cache Mode** in the sidebar: the demo now replays saved results and can't fail because of quota or Wi-Fi.

1. **The problem (30 s).** "Trends live for 2–3 days. By the time a team notices, briefs, shoots and edits, the trend is dead. TrendReel does the noticing and the first draft in minutes."
2. **📡 Trend Radar (1.5 min).** Click **Scan Trends Now** and let the live feed run: "Five agents are working: scouting YouTube, Google News and Trends, then Gemini consolidates." Point at the momentum badges (🔥 rising / ⚡ peaking / 📉 dying) and the countdown. Open **Rejected trends & why**: "Politics and tragedies are dropped automatically. Brand safety comes first."
3. **💡 Concepts & Routing (2 min).** Open a concept: "The product is part of the joke, not stuck on at the end." Show the radar chart: "A strict judge scores whether our free AI tools can make this well. If not, it goes to the team, because a mediocre AI reel hurts more than no reel." Show one 🤖 and one 🎬 concept, and the override button.
4. **🎞️ AI Reel Studio (2 min).** Play the reel. Point out the hook in the first 2 seconds, word-by-word captions, end card with the demo offer, the watermark, and the **AI label required** badge. Open the self-review: "Gemini watched its own video, found problems, fixed the scenes and re-rendered."
5. **🎬 Team Shoot Briefs (1 min).** Show the call sheet: cast picked from the real team by personality, shot list with timings, props, caption with a copy button. Download the PDF: "The team can shoot this in 20 minutes."
6. **✅ Approve and 🗓️ Calendar (1 min).** Approve one reel and one brief, pick a date, open the calendar. "Nothing is posted automatically. A person always decides."
7. **Close (30 s).** "All of this ran on free tools for ₹0. Next steps: voice cloning, Hindi and Tamil voiceovers, performance feedback."

**If something goes wrong live:** keep Demo Cache Mode on; every screen still works from saved results. The sample reels and PDFs in `samples/` are a last-resort backup you can open directly.

---

## The app, screen by screen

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


## Running from the terminal

| Command | What it does |
|---|---|
| `python graph.py --scan` | The whole pipeline in one go (about 10 min); prints a summary |
| `python graph.py --replay` | Replays the last successful run, no API calls |
| `python -m scripts.check_setup` | Checks your setup (`--offline` skips the test calls) |
| `python -m scripts.sample_data load` | Loads the sample run from `samples/` into the app |
| `python -m scripts.sample_data export --run N` | Saves run N as the new sample |
| `python -m agents.trend_scout` | Just today's trends |
| `python -m scripts.concepts` | Trends → concepts → judge scores → route |
| `python -m scripts.team_briefs` | Call sheets + PDFs (`outputs/scripts/`) |
| `python -m scripts.ai_reel --concept c04` | One AI reel + self-review (`outputs/reels/`) |
| `python -m scripts.hello_gemini` | Tiny Gemini test |
| `python -m pytest -q` | Automated tests |

Results of each day's API calls are cached, so running a step again the same day costs no quota.

---

## Troubleshooting

Errors are shown in plain English with what to do. The common ones:

| You see | What to do |
|---|---|
| "The free Gemini quota is used up for now" | Wait (per-minute limits clear in a minute, daily limits overnight) or turn on **Demo Cache Mode**. |
| "Gemini rejected the API key" | Check `GEMINI_API_KEY` in `.env`, with no spaces or quotes. |
| "The Gemini model named in config.py isn't available to your key" | Run `python -m scripts.check_setup`; it lists models that work. Set `MODEL_REASONING` / `MODEL_CHEAP` in `.env`. |
| "Couldn't reach the internet" | Check Wi-Fi, then try again. |
| "The database is busy" | Wait for it to finish, or restart the app. |
| A source says "skipped" | Its optional key is empty. That's fine. |
| No voice, or a different voice | On Python 3.13 the backup voice (edge-tts) is used; it needs internet. Use Python 3.12 for Kokoro. |
| First reel is slow | The first run downloads the voice, caption and cut-out models (about 0.8 GB, once). |
| The scan takes longer than 10 minutes | Set `MAX_AI_REELS_PER_RUN=1` in `.env`; other AI concepts are saved and can be rendered later from the AI Reel Studio. |

---

## Good to know

- **Free-tier limits.** A full scan uses roughly 15–25 Gemini calls. Calls are batched, cached for the day and retried politely after "too many requests". Google Search grounding and image generation are often not available on the free tier; the app detects that and uses other sources.
- **Speed.** About 1–2 minutes for trends and concepts, plus 1.5–3 minutes per AI reel (2 by default).
- **Licences.** The cut-out model (BRIA RMBG-1.4) allows non-commercial use only, which fits an internal demo; review it before commercial use. Pixabay media is free to use under the Pixabay licence. The PDF font (Poppins) is under the SIL Open Font License.
- **AI label.** Every AI reel is marked `ai_generated` and should be labelled as AI content when posted.

### Demo Cache Mode

Turn it on in the sidebar, set `DEMO_CACHE=1` in `.env`, or run `python graph.py --replay`. It replays the last successful run (its live feed and its results) with no API calls, so a demo still works when the free quota has run out or the Wi-Fi drops. Buttons that would call the APIs are disabled while it's on. With no saved run yet, load the sample first: `python -m scripts.sample_data load`.

### Telegram approvals (optional)

Not needed for the demo: every approval can be done in the app. To approve from a phone:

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

### Daily scan (optional)

`python -m scripts.daily_scan --at 09:00` runs the full scan every day (APScheduler) and sends the Telegram summary.

## How it works

### The pipeline (`graph.py`)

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

- **Story reels (default, `REEL_STYLE=story`)**: Gemini writes one mini-story for the trend (format: character vlog, POV skit, talking object, mini-drama or cinematic reveal) in 2-3 shots of about 8 s: hook → problem → payoff. Characters speak on camera; the AI video model voices and lip-syncs the lines. The same character and setting description is repeated in every shot's prompt, and a shot that continues the previous one starts from its last frame. Captions follow the dialogue, music plays quietly underneath, and code adds the hook text, product card, end card and watermark. Budget about 2,424 ElevenLabs credits per 8 s shot (Veo 3.1 Lite with sound, 720p; some generations were charged half that, but plan on the full price), plus about 800 for the character keyframes: about 8,100 credits for a 3-shot reel.
- **How the agents know how to make a reel**: `prompts/reel_playbook.md` is the shared craft guide (start from the trend's mechanic, story shape, casting, dialogue and delivery, scene sound and music mood, continuity, what ruins an AI reel). The Content Writer and the story writer both read it, and the self-review checks story reels against it. Edit it to change the house style.
- **No dead air between shots**: each shot prompt tells the video model to start the line in the first half second and finish by about second 6. When joining, Whisper finds the speech in each clip and the dead air before and after it is cut (a short reaction is kept on the last shot), with tiny audio fades at each cut. Turn it off with `STORY_TRIM=0`.
- **Where story clips come from**: the AI clip inbox first (`assets/ai_clips/`), then the ElevenLabs API (Pro plan). On Starter, make them through the ElevenLabs connection in a Claude chat: `python -m scripts.clip_jobs --concept c07` lists each shot's exact prompt and job id; save each finished clip as `assets/ai_clips/<job id>.mp4` (or `--add <job id> <file>`), then render with `python -m scripts.ai_reel --concept c07`. Tip for continuity: generate one picture of the characters first, edit it into a start frame for each shot, and start each video from its frame. If any shot is missing, the app makes a narrated montage instead and says which clips are needed.
- **Montage reels (`REEL_STYLE=montage`)**: 4-6 short scenes with one narrator; scene types `ai_video` (a 4 s live-action clip from ElevenLabs, at most `MAX_AI_CLIPS_PER_REEL` per reel), `ai_image` (Gemini still with Ken Burns motion) and `stock` (Pixabay).
- **Visuals**, per scene, in `VISUAL_PROVIDERS` order: ElevenLabs video (only for `ai_video` scenes; Pro plan for API video) → Gemini image → Pixabay (`PIXABAY_API_KEY`) → Pexels (optional) → built-in brand-colour graphic (always works). If ElevenLabs refuses video for the plan, that is remembered for the day and later scenes skip it.
- **Voice**: ElevenLabs (`ELEVENLABS_API_KEY`, Indian English voice "Rhea" by default, set `ELEVEN_VOICE_ID` to change; word timings come back with the audio, so captions need no Whisper) → Kokoro (local CPU, needs Python 3.10–3.12; first run downloads ~330 MB from the official `hexgrad/Kokoro-82M` repo) → edge-tts (`en-IN-NeerjaNeural`, needs internet) → silent.
- **Product photos**: put real ones in `assets/products/<key>.png` (e.g. `snacks-beverages.png`); placeholders are generated until then.

- **Captions**: faster-whisper (small, CPU, official `Systran/faster-whisper-small`) gives word timings; words are highlighted one by one in the brand pink. If Whisper isn't available, timings are estimated from each line's length.
- **Music**: with an ElevenLabs key, an instrumental track is composed for each reel's mood and length (`ELEVEN_MUSIC=0` turns that off). Otherwise drop royalty-free tracks in `assets/music/`, named by mood: `upbeat_1.mp3`, `dramatic_1.mp3`, `chill_1.mp3`, `funny_1.mp3`. The storyboard picks a mood and the track is ducked to about 15% under the voice. No tracks → voice only, with a warning.
- **Product cut-outs**: real product photos get their background removed once with BRIA RMBG-1.4 (official `briaai/RMBG-1.4` ONNX weights, run with onnxruntime) and cached in `cache/media/cutouts/`. Its licence allows non-commercial use, which fits an internal demo; review it before any commercial use. Photos that already have transparency are used as they are, and a simple colour-key cut-out is the fallback.
- **Self-review**: each MP4 is uploaded to Gemini, which returns a JSON critique (hook, product, captions, pacing, tone, third-party logos, quality 0–10, per-scene fixes). A reel passes only if the reviewer passes it, quality ≥ 6 and no other company's branding is visible. Failing reels get the named scenes fixed and re-rendered, at most 2 retries; still failing → a team call sheet is written instead, with the reason. Every attempt and report is stored in `ai_reels`.
- Pixabay results are only used when their tags share a word with the scene's keywords, because its video search often returns unrelated clips.

If every source is down, trends come from the model's general knowledge and are labelled `model_knowledge`.

### Code layout

| Path | What |
|---|---|
| `config.py` | Model names, paths, flags (`DEMO_CACHE`, `VOICE_PROVIDER`) |
| `brands/*.json` | Brand profiles read by every agent (`BRAND` picks one) |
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
| `tools/visuals.py`, `tools/voice.py`, `tools/assembly.py` | Visual fallback chain, ElevenLabs/Kokoro/edge-tts voice, MoviePy render with watermark and end card |
| `tools/elevenlabs.py` | ElevenLabs client: voice with word timings, music, AI video clips with a per-reel clip budget, all cached |
| `tools/captions.py`, `tools/music.py`, `tools/cutout.py` | Word-timed captions, mood-picked ducked music, product background removal |
| `tools/review.py` | ⑤ Gemini video self-review and the pass rule |
| `app.py`, `ui/` | Streamlit UI: `ui/data.py` (DB reads/updates), `ui/actions.py` (button jobs), `ui/jobs.py` (background threads), `ui/screens/` (one file per screen) |
| `bot/telegram_bot.py`, `tools/telegram_approvals.py` | Telegram approval bot (allow-listed chats only) and sending from the UI |
| `tools/hf_guard.py` | Official Hugging Face repos allow-list |
| `scripts/daily_scan.py` | Optional daily schedule |
| `scripts/check_setup.py` | Setup checker with plain-English fixes |
| `scripts/sample_data.py` | Export / load the sample run in `samples/` |
| `core/errors.py` | Turns technical errors into plain-English messages |
| `graph.py` | ⑦ LangGraph state graph, conditional routing, CLI (`--scan`) |
| `agents/schemas.py` | Pydantic models passed between agents |
| `tools/sources/` | One module per trend source |
| `tools/safety.py` | Injection guard (`<untrusted_data>`), no-go keyword filter |
