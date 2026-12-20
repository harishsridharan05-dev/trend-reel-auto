"""Check that everything is ready, and say in plain English how to fix what isn't.

Run:  python -m scripts.check_setup            # includes one tiny call to each service with a key
      python -m scripts.check_setup --offline  # no network calls

Never prints keys. Exits with 1 if something required is missing.
"""
from __future__ import annotations

import argparse
import importlib
import shutil
import sys
from dataclasses import dataclass

import config

OK, WARN, FAIL = "✅", "⚠️ ", "❌"


@dataclass
class Check:
    status: str
    name: str
    detail: str = ""
    fix: str = ""


def check_python() -> Check:
    v = sys.version_info
    ver = f"{v.major}.{v.minor}.{v.micro}"
    if v < (3, 11):
        return Check(FAIL, "Python", ver, "Install Python 3.11 or 3.12 from python.org.")
    if v >= (3, 13):
        return Check(WARN, "Python", f"{ver}: works, but the Kokoro voice needs 3.10–3.12",
                     "Optional: use Python 3.12 for the nicer offline voice; otherwise edge-tts is used (needs internet).")
    return Check(OK, "Python", ver)


PACKAGES = [("google.genai", "google-genai"), ("langgraph", "langgraph"), ("streamlit", "streamlit"),
            ("plotly", "plotly"), ("moviepy", "moviepy"), ("PIL", "pillow"), ("fpdf", "fpdf2"),
            ("faster_whisper", "faster-whisper"), ("onnxruntime", "onnxruntime"), ("feedparser", "feedparser"),
            ("edge_tts", "edge-tts"), ("imageio_ffmpeg", "imageio-ffmpeg")]


def check_packages() -> list[Check]:
    missing = []
    for mod, pkg in PACKAGES:
        try:
            importlib.import_module(mod)
        except Exception:  # noqa: BLE001
            missing.append(pkg)
    out = [Check(OK, "Python packages") if not missing else
           Check(FAIL, "Python packages", "missing: " + ", ".join(missing), "Run: pip install -r requirements.txt")]
    try:
        import kokoro  # noqa: F401
        out.append(Check(OK, "Voice", "Kokoro (offline) with edge-tts as backup"))
    except Exception:  # noqa: BLE001
        out.append(Check(WARN, "Voice", "Kokoro not installed: using edge-tts (needs internet)",
                         "Optional, Python 3.10–3.12 only: pip install kokoro"))
    return out


def check_video_tool() -> Check:
    try:
        import imageio_ffmpeg
        imageio_ffmpeg.get_ffmpeg_exe()
        return Check(OK, "Video tool (FFmpeg)", "bundled with MoviePy")
    except Exception:  # noqa: BLE001
        return Check(FAIL, "Video tool (FFmpeg)", "not found", "Run: pip install imageio-ffmpeg")


def check_keys() -> list[Check]:
    env = config.ROOT / ".env"
    out = [Check(OK, ".env file") if env.exists() else
           Check(WARN, ".env file", "not found (keys may come from the environment instead)",
                 "Copy .env.example to .env and paste your keys into it.")]
    out.append(Check(OK, "GEMINI_API_KEY", "set") if config.GEMINI_API_KEY else
               Check(FAIL, "GEMINI_API_KEY", "missing", "Required. Free key: aistudio.google.com/apikey"))
    for name, val, why in (("YOUTUBE_API_KEY", config.YOUTUBE_API_KEY, "trending YouTube videos (recommended)"),
                           ("PIXABAY_API_KEY", config.PIXABAY_API_KEY, "stock photos and videos (recommended)")):
        out.append(Check(OK, name, "set") if val else
                   Check(WARN, name, f"missing: {why}", "See the README section 'Free keys'."))
    optional = [n for n, v in (("REDDIT_CLIENT_ID", config.REDDIT_CLIENT_ID), ("APIFY_TOKEN", config.APIFY_TOKEN),
                                ("PEXELS_API_KEY", config.PEXELS_API_KEY), ("TELEGRAM_BOT_TOKEN", config.TELEGRAM_BOT_TOKEN))
                if not v]
    if optional:
        out.append(Check(OK, "Optional keys", "not set (skipped automatically): " + ", ".join(optional)))
    return out


def check_gemini() -> list[Check]:
    from core.errors import friendly_error
    from core.gemini_client import GeminiClient

    if not config.GEMINI_API_KEY:
        return []
    try:
        models = set(GeminiClient().list_models())
    except Exception as exc:  # noqa: BLE001
        return [Check(FAIL, "Gemini", friendly_error(exc))]
    out = []
    for role, name in (("reasoning", config.MODEL_REASONING), ("cheap", config.MODEL_CHEAP)):
        if name in models:
            out.append(Check(OK, f"Gemini {role} model", name))
        else:
            flash = sorted(m for m in models if "flash" in m and "image" not in m and "tts" not in m)
            out.append(Check(FAIL, f"Gemini {role} model", f"{name} isn't available to this key",
                             f"Set MODEL_{'REASONING' if role == 'reasoning' else 'CHEAP'} in .env to one of: "
                             + ", ".join(flash[:6])))
    return out


def check_youtube() -> Check | None:
    import requests

    from core.errors import friendly_error

    if not config.YOUTUBE_API_KEY:
        return None
    try:
        r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=15,
                         params={"part": "id", "chart": "mostPopular", "regionCode": "IN", "maxResults": 1},
                         headers={"X-Goog-Api-Key": config.YOUTUBE_API_KEY})
        if r.status_code in (400, 403):
            return Check(FAIL, "YouTube key", "rejected by YouTube",
                         "Check the key, and that 'YouTube Data API v3' is enabled for it in Google Cloud Console.")
        r.raise_for_status()
        return Check(OK, "YouTube key", "works")
    except Exception as exc:  # noqa: BLE001
        return Check(WARN, "YouTube key", friendly_error(exc))


def check_pixabay() -> Check | None:
    import requests

    from core.errors import friendly_error

    if not config.PIXABAY_API_KEY:
        return None
    try:
        r = requests.get("https://pixabay.com/api/", timeout=15,
                         params={"key": config.PIXABAY_API_KEY, "q": "coffee", "per_page": 3})
        if r.status_code in (400, 401, 403):
            return Check(FAIL, "Pixabay key", "rejected by Pixabay", "Copy the key again from pixabay.com/api/docs/.")
        r.raise_for_status()
        return Check(OK, "Pixabay key", "works")
    except Exception as exc:  # noqa: BLE001
        return Check(WARN, "Pixabay key", friendly_error(exc).replace(config.PIXABAY_API_KEY or "\0", "***"))


def check_elevenlabs() -> Check:
    """Plan, credits and what the plan allows. One free API call."""
    from tools import elevenlabs as el

    if not el.configured():
        return Check(WARN, "ElevenLabs", "no ELEVENLABS_API_KEY: AI reels use free voices, music files and stock visuals",
                     "Optional (paid): add ELEVENLABS_API_KEY for natural voice, AI music and AI video clips.")
    try:
        sub = el.subscription()
    except el.ElevenLabsUnavailable as exc:
        return Check(FAIL, "ElevenLabs", str(exc), "Create a new key at elevenlabs.io → Developers → API keys.")
    except Exception as exc:  # noqa: BLE001
        from core.errors import friendly_error
        return Check(WARN, "ElevenLabs", friendly_error(exc))
    tier = str(sub.get("tier", "?"))
    left = int(sub.get("character_limit", 0)) - int(sub.get("character_count", 0))
    detail = f"{tier} plan, {left:,} credits left this month"
    if tier.lower() in {"free", "starter", "creator", "go"}:
        return Check(WARN, "ElevenLabs", detail + "; AI video through the API needs Pro or above",
                     "Voice and music work now; AI video clips fall back to stock footage until the plan allows it.")
    return Check(OK, "ElevenLabs", detail + " (voice, music and AI video)")


def check_assets() -> list[Check]:
    from core.brand import load_brand
    from tools.products import PHOTO_EXT, product_key

    out = []
    music = [p for p in config.MUSIC_DIR.glob("*") if p.suffix.lower() in (".mp3", ".wav", ".m4a", ".ogg")]
    if config.ELEVENLABS_API_KEY and config.ELEVEN_MUSIC:
        out.append(Check(OK, "Music", "made by ElevenLabs for each reel"
                         + (f" ({len(music)} library track(s) as backup)" if music else "")))
    else:
        out.append(Check(OK, "Music", f"{len(music)} track(s)") if music else
               Check(WARN, "Music", "no tracks: reels will have voice only",
                     "Add royalty-free tracks from pixabay.com/music to assets/music/, named by mood "
                     "(upbeat_1.mp3, dramatic_1.mp3, chill_1.mp3, funny_1.mp3)."))
    try:
        brand = load_brand()
        real = sum(any((config.PRODUCTS_DIR / f"{product_key(p)}{e}").exists() for e in PHOTO_EXT)
                   for p in brand.products)
        out.append(Check(OK if real else WARN, "Product photos", f"{real} of {len(brand.products)} real photos",
                         "" if real else "Optional: upload photos on the Brand Setup screen (placeholders are used)."))
    except Exception as exc:  # noqa: BLE001
        out.append(Check(FAIL, "brand profile", f"can't be read: {exc}", "Restore it from git (brands/*.json) or fix the JSON."))
    free_gb = shutil.disk_usage(config.ROOT).free / 1e9
    out.append(Check(OK if free_gb >= 2 else WARN, "Disk space", f"{free_gb:.1f} GB free",
                     "" if free_gb >= 2 else "Free at least 2 GB (models ~600 MB, each reel ~5 MB)."))
    return out


def check_demo() -> Check:
    from core import db

    db.init_db()
    rid = db.last_successful_run_id()
    if rid:
        return Check(OK, "Demo Cache Mode", f"ready (replays run {rid})")
    return Check(WARN, "Demo Cache Mode", "no saved run yet",
                 "Run `python -m scripts.sample_data load` to load the included sample run, or do one live scan.")


def run(offline: bool = False) -> list[Check]:
    config.ensure_dirs()
    checks = [check_python(), *check_packages(), check_video_tool(), *check_keys()]
    if not offline:
        checks += check_gemini()
        checks += [c for c in (check_youtube(), check_pixabay()) if c]
        checks.append(check_elevenlabs())
    checks += check_assets()
    checks.append(check_demo())
    return checks


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Check the TrendReel setup.")
    p.add_argument("--offline", action="store_true", help="skip the tiny test calls to Gemini, YouTube and Pixabay")
    args = p.parse_args(argv)
    print("TrendReel setup check\n")
    checks = run(offline=args.offline)
    for c in checks:
        print(f"{c.status} {c.name}" + (f": {c.detail}" if c.detail else ""))
        if c.fix and c.status != OK:
            print(f"     → {c.fix}")
    fails = sum(c.status == FAIL for c in checks)
    warns = sum(c.status == WARN for c in checks)
    print("\n" + ("All set. Start the app with:  streamlit run app.py" if not fails and not warns else
                  f"{fails} problem(s) to fix, {warns} optional improvement(s)." if fails else
                  f"Ready to go ({warns} optional improvement(s)). Start the app with:  streamlit run app.py"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
