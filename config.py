"""Central configuration for TrendReel Agent.

Everything tunable lives here: model names, paths and feature flags.
Secrets are read from ``.env`` and never logged.
"""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")

# ── Models (change freely) ────────────────────────────────
# Probed against the free tier on 2026-12-12: the 2.5 models return 404 for
# new keys. 3.6-flash is the newest Flash with demo-friendly latency (~5-8s;
# 3.7/3.8-flash work but take 30-50s per call). 3.5-flash-lite answers in <1s.
MODEL_REASONING = os.getenv("MODEL_REASONING", "gemini-3.6-flash")
# When the reasoning model's free daily quota is used up, try these (Flash only: Flash-Lite judges too loosely).
REASONING_FALLBACKS = [m.strip() for m in os.getenv("REASONING_FALLBACKS", "gemini-3.7-flash,gemini-3.8-flash").split(",") if m.strip()]
MODEL_CHEAP = os.getenv("MODEL_CHEAP", "gemini-3.5-flash-lite")
# Free-tier image quota can be zero; the AI Reel Producer falls back to Pexels.
MODEL_IMAGE = os.getenv("MODEL_IMAGE", "gemini-3.1-flash-image")

# ── Paths ─────────────────────────────────────────────────
BRANDS_DIR = ROOT / "brands"
# The active brand: BRAND=medisimvr (default) → brands/medisimvr.json. BRAND_BRAIN_PATH overrides it.
BRAND = os.getenv("BRAND", "medisimvr").strip().lower()
BRAND_BRAIN_PATH = Path(os.getenv("BRAND_BRAIN_PATH") or BRANDS_DIR / f"{BRAND}.json")
PROMPTS_DIR = ROOT / "prompts"
ASSETS_DIR = ROOT / "assets"
PRODUCTS_DIR = ASSETS_DIR / "products"
MUSIC_DIR = ASSETS_DIR / "music"
OUTPUTS_DIR = ROOT / "outputs"
REELS_DIR = OUTPUTS_DIR / "reels"
SCRIPTS_DIR = OUTPUTS_DIR / "scripts"
DB_PATH = Path(os.getenv("DB_PATH", ROOT / "db" / "content.db"))
MEDIA_CACHE_DIR = ROOT / "cache" / "media"                         # downloaded / generated visuals
FONTS_DIR = ASSETS_DIR / "fonts"

# ── Keys (None when missing → source is skipped) ──────────
def _key(name: str) -> str | None:
    """Read a secret; a lower-case variable name (e.g. ``youtube_api_key``) also works."""
    value = (os.getenv(name) or os.getenv(name.lower()) or "").strip()
    return value or None

GEMINI_API_KEY = _key("GEMINI_API_KEY")
YOUTUBE_API_KEY = _key("YOUTUBE_API_KEY")
REDDIT_CLIENT_ID = _key("REDDIT_CLIENT_ID")
REDDIT_CLIENT_SECRET = _key("REDDIT_CLIENT_SECRET")
REDDIT_USER_AGENT = os.getenv("REDDIT_USER_AGENT", "trendreel-demo/0.1")
PEXELS_API_KEY = _key("PEXELS_API_KEY")
PIXABAY_API_KEY = _key("PIXABAY_API_KEY")
APIFY_TOKEN = _key("APIFY_TOKEN")
ELEVENLABS_API_KEY = _key("ELEVENLABS_API_KEY")
TELEGRAM_BOT_TOKEN = _key("TELEGRAM_BOT_TOKEN")
TELEGRAM_ALLOWED_CHAT_IDS = {
    int(x) for x in os.getenv("TELEGRAM_ALLOWED_CHAT_IDS", "").split(",") if x.strip().lstrip("-").isdigit()
}

# ── Behaviour ─────────────────────────────────────────────
DEMO_CACHE = os.getenv("DEMO_CACHE", "0").strip().lower() in {"1", "true", "yes"}
VOICE_PROVIDER = os.getenv("VOICE_PROVIDER", "elevenlabs")      # elevenlabs | kokoro | edge (others are fallbacks)
KOKORO_VOICE = os.getenv("KOKORO_VOICE", "af_heart")
KOKORO_LANG = os.getenv("KOKORO_LANG", "a")                       # a = American, b = British English
EDGE_VOICE = os.getenv("EDGE_VOICE", "en-IN-NeerjaNeural")
# Visual sources tried in order for each scene; "graphic" (built-in, no key) always works.
VISUAL_PROVIDERS = [p.strip() for p in os.getenv("VISUAL_PROVIDERS", "elevenlabs,gemini,pixabay,pexels,graphic").split(",")
                    if p.strip()]
# AI reels rendered per full run (best judge scores first); the rest wait as "deferred" for the UI.
# Each reel takes ~1.5 min to render (up to 3 versions with self-review), so 2 keeps a run near 10 minutes.
MAX_AI_REELS_PER_RUN = int(os.getenv("MAX_AI_REELS_PER_RUN", "2"))

# ── ElevenLabs (paid: spends credits) ─────────────────────
ELEVENLABS_BASE_URL = os.getenv("ELEVENLABS_BASE_URL", "https://api.elevenlabs.io")
ELEVEN_VOICE_ID = os.getenv("ELEVEN_VOICE_ID", "txr788pXFXPLmGDWSPwy")       # "Rhea", Indian English reels voice
ELEVEN_TTS_MODEL = os.getenv("ELEVEN_TTS_MODEL", "eleven_multilingual_v2")
ELEVEN_MUSIC = os.getenv("ELEVEN_MUSIC", "1").strip().lower() in {"1", "true", "yes"}
ELEVEN_MUSIC_MODEL = os.getenv("ELEVEN_MUSIC_MODEL", "music_v1")
# Video through the API needs an ElevenLabs Pro plan or above; on lower plans the producer uses stock visuals.
ELEVEN_VIDEO_MODEL = os.getenv("ELEVEN_VIDEO_MODEL", "veo-3.1-fast-generate-001")
ELEVEN_VIDEO_RESOLUTION = os.getenv("ELEVEN_VIDEO_RESOLUTION", "720p")
ELEVEN_CLIP_SECONDS = int(os.getenv("ELEVEN_CLIP_SECONDS", "4"))              # Veo accepts 4, 6 or 8
MAX_AI_CLIPS_PER_REEL = int(os.getenv("MAX_AI_CLIPS_PER_REEL", "5"))          # incl. clips regenerated after review
ELEVEN_VIDEO_TIMEOUT_S = int(os.getenv("ELEVEN_VIDEO_TIMEOUT_S", "420"))

# Reel style: "story" = one mini-story in 2-3 connected ~8 s AI shots where characters speak
# (needs AI video: ElevenLabs Pro API, or clips dropped into assets/ai_clips/);
# "montage" = 4-6 short scenes with a narrator. Story reels fall back to montage when clips are missing.
REEL_STYLE = os.getenv("REEL_STYLE", "story").strip().lower()
STORY_SHOT_SECONDS = int(os.getenv("STORY_SHOT_SECONDS", "8"))                # Veo accepts 4, 6 or 8
STORY_TRIM = os.getenv("STORY_TRIM", "1").strip().lower() not in ("0", "false", "no", "off")   # cut dead air around each line
MAX_STORY_SHOTS = int(os.getenv("MAX_STORY_SHOTS", "3"))
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")

# Retry / backoff for every external call
RETRY_MAX_ATTEMPTS = int(os.getenv("RETRY_MAX_ATTEMPTS", "5"))
RETRY_BASE_DELAY_S = float(os.getenv("RETRY_BASE_DELAY_S", "2"))
RETRY_MAX_DELAY_S = float(os.getenv("RETRY_MAX_DELAY_S", "60"))

# Cache entries are reused within the same calendar day
CACHE_SCOPE = "day"

# Video
VIDEO_SIZE = (1080, 1920)
VIDEO_FPS = 30


def ensure_dirs() -> None:
    """Create runtime folders that are git-ignored."""
    for d in (REELS_DIR, SCRIPTS_DIR, DB_PATH.parent, PRODUCTS_DIR, MUSIC_DIR, MEDIA_CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)
