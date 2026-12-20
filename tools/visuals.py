"""Scene visuals: try each provider in ``config.VISUAL_PROVIDERS`` order.

* ``elevenlabs`` – AI video clip (only for ``ai_video`` scenes; paid, needs ELEVENLABS_API_KEY and a plan
  that allows video through the API). A refusal is remembered for the day.
* ``gemini``  – AI image (only for ``ai_image`` scenes); quota exhaustion is
  remembered for the day so later scenes skip it instantly.
* ``pixabay`` – stock video (vertical preferred), then photo. Needs PIXABAY_API_KEY.
* ``pexels``  – stock video/photo, portrait. Needs PEXELS_API_KEY (optional).
* ``graphic`` – built-in brand-colour scene. Needs nothing; always works.

Every download or generated image is cached in ``cache/media`` by query.
"""
from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import Path
from typing import Callable

import requests
from PIL import Image, ImageDraw, ImageFilter

import config
from agents.schemas import Scene, VisualAsset
from core import db
from core.brand import BrandBrain
from core.gemini_client import GeminiClient
from core.logging_setup import get_logger
from core.retry import with_retry

log = get_logger(__name__)
TIMEOUT = 30
NO_TEXT = ("Vertical 9:16 photo. Absolutely no text, letters, numbers, captions, logos, brand names, "
           "watermarks or readable labels anywhere in the image.")


class ProviderUnavailable(RuntimeError):
    """The provider cannot be used right now (no key, quota, blocked); try the next one."""


def _cache_path(kind: str, query: str, ext: str) -> Path:
    h = hashlib.sha256(f"{kind}:{query}".encode()).hexdigest()[:20]
    return config.MEDIA_CACHE_DIR / f"{kind}_{h}.{ext}"


def _download(url: str, dest: Path) -> Path:
    def call() -> Path:
        with requests.get(url, timeout=TIMEOUT, stream=True) as r:
            r.raise_for_status()
            tmp = dest.with_suffix(dest.suffix + ".part")
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    f.write(chunk)
            tmp.replace(dest)
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    return with_retry(call, what="media download", max_attempts=3)


# ── Gemini ────────────────────────────────────────────────

def _gemini_flag_key() -> str:
    return f"image_gen_status:{date.today().isoformat()}"


def gemini_image(scene: Scene, client: GeminiClient) -> VisualAsset:
    if db.cache_get(_gemini_flag_key()) == "unavailable":
        raise ProviderUnavailable("Gemini image quota used up today")
    prompt = f"{scene.image_prompt.strip()}\n\n{NO_TEXT}"
    dest = _cache_path("gemini", prompt, "png")
    if not dest.exists():
        try:
            data = client.generate_image(prompt)
        except Exception as exc:  # noqa: BLE001
            low = str(exc).lower()
            if "quota" in low or "429" in low or "resource_exhausted" in low or "not found" in low:
                db.cache_put(_gemini_flag_key(), "unavailable")
            raise ProviderUnavailable(f"Gemini image failed: {str(exc)[:120]}") from exc
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return VisualAsset(scene_no=scene.scene_no, path=str(dest), kind="image", source="gemini")


# ── Pixabay ───────────────────────────────────────────────

def _pixabay(path: str, params: dict) -> dict:
    if not config.PIXABAY_API_KEY:
        raise ProviderUnavailable("PIXABAY_API_KEY not set")
    def call() -> dict:
        r = requests.get(f"https://pixabay.com/{path}", timeout=TIMEOUT,
                         params={"key": config.PIXABAY_API_KEY, "safesearch": "true", "per_page": 20, **params})
        r.raise_for_status()
        return r.json()
    try:
        return with_retry(call, what="Pixabay search", max_attempts=2)
    except requests.RequestException as exc:  # key/URL never logged: requests errors are redacted
        raise ProviderUnavailable(f"Pixabay unavailable: {type(exc).__name__}") from exc


_STOP = {"a", "an", "the", "and", "or", "of", "in", "on", "with", "for", "to", "at", "by", "up",
         "close", "closeup", "shot", "view", "background", "vertical", "portrait", "photo", "video"}


def _stem(w: str) -> str:
    w = w.lower()
    return w[:-1] if len(w) > 3 and w.endswith("s") else w


def relevance(hit: dict, query: str) -> int:
    """How many meaningful query words appear in a Pixabay hit's tags (0 = off-topic)."""
    tags = {_stem(t) for tag in hit.get("tags", "").split(",") for t in tag.split()}
    words = {_stem(w) for w in re.findall(r"[a-zA-Z]+", query) if w.lower() not in _STOP and len(w) > 2}
    return len(words & tags)


def pixabay_media(scene: Scene, want_video: bool = True, avoid: set[str] | None = None) -> VisualAsset:
    q = scene.stock_keywords.strip() or scene.image_prompt[:60]
    avoid = avoid or set()
    if want_video:
        hits = _pixabay("api/videos/", {"q": q, "video_type": "film"}).get("hits", [])
        def score(h: dict) -> tuple:
            v = h["videos"].get("medium") or h["videos"]["small"]
            return (relevance(h, q), v["height"] > v["width"], h.get("duration", 0) >= 3, h.get("downloads", 0))
        # Pixabay's video search is loose (e.g. horses for "soda cans"): keep only on-topic clips
        hits = [h for h in hits if h.get("duration", 0) >= 2 and relevance(h, q) >= 1
                and str(_cache_path("pixabay_v", str(h["id"]), "mp4")) not in avoid]
        if hits:
            best = max(hits, key=score)
            vids = best["videos"]
            # vertical: 'small' is already ≥1080 high; landscape: 'medium' keeps detail after the 9:16 crop
            pick = vids["small"] if vids["small"]["height"] > vids["small"]["width"] else (vids.get("medium") or vids["small"])
            dest = _cache_path("pixabay_v", str(best["id"]), "mp4")
            if not dest.exists():
                _download(pick["url"], dest)
            return VisualAsset(scene_no=scene.scene_no, path=str(dest), kind="video", source="pixabay",
                               note=f"video {best['id']} ({pick['width']}x{pick['height']})")
    hits = _pixabay("api/", {"q": q, "image_type": "photo", "orientation": "vertical"}).get("hits", [])
    if not hits:
        hits = _pixabay("api/", {"q": q, "image_type": "photo"}).get("hits", [])
    hits = [h for h in hits if relevance(h, q) >= 1
            and str(_cache_path("pixabay_p", str(h["id"]), "jpg")) not in avoid]
    if not hits:
        raise ProviderUnavailable(f"Pixabay: nothing on-topic for '{q}'")
    best = max(hits, key=lambda h: relevance(h, q))  # stable: ties keep Pixabay's order
    dest = _cache_path("pixabay_p", str(best["id"]), "jpg")
    if not dest.exists():
        _download(best["largeImageURL"], dest)
    return VisualAsset(scene_no=scene.scene_no, path=str(dest), kind="image", source="pixabay",
                       note=f"photo {best['id']}")


# ── Pexels (optional) ─────────────────────────────────────

def pexels_media(scene: Scene) -> VisualAsset:
    if not config.PEXELS_API_KEY:
        raise ProviderUnavailable("PEXELS_API_KEY not set")
    q = scene.stock_keywords.strip() or scene.image_prompt[:60]
    headers = {"Authorization": config.PEXELS_API_KEY}
    try:
        r = requests.get("https://api.pexels.com/videos/search", headers=headers, timeout=TIMEOUT,
                         params={"query": q, "orientation": "portrait", "per_page": 10})
        r.raise_for_status()
        for v in r.json().get("videos", []):
            files = sorted((f for f in v.get("video_files", []) if f.get("height", 0) >= 1280),
                           key=lambda f: f.get("height", 0))
            if files:
                dest = _cache_path("pexels_v", str(v["id"]), "mp4")
                if not dest.exists():
                    _download(files[0]["link"], dest)
                return VisualAsset(scene_no=scene.scene_no, path=str(dest), kind="video", source="pexels")
        r = requests.get("https://api.pexels.com/v1/search", headers=headers, timeout=TIMEOUT,
                         params={"query": q, "orientation": "portrait", "per_page": 5})
        r.raise_for_status()
        photos = r.json().get("photos", [])
    except requests.RequestException as exc:
        raise ProviderUnavailable(f"Pexels unavailable: {type(exc).__name__}") from exc
    if not photos:
        raise ProviderUnavailable(f"Pexels: nothing found for '{q}'")
    dest = _cache_path("pexels_p", str(photos[0]["id"]), "jpg")
    if not dest.exists():
        _download(photos[0]["src"]["portrait"], dest)
    return VisualAsset(scene_no=scene.scene_no, path=str(dest), kind="image", source="pexels")


# ── Built-in graphic (always works) ───────────────────────

def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def graphic_scene(scene: Scene, brand: BrandBrain) -> VisualAsset:
    """A 1080×1920 brand-colour background with soft shapes. Products and text are added at assembly."""
    colors = [_hex(c) for c in (brand.brand_colors or ["#5B2D90", "#FFFFFF", "#FF3269"])]
    top, bottom = colors[0], colors[-1] if len(colors) > 1 else colors[0]
    variant = scene.scene_no % 3
    dest = _cache_path("graphic", f"{brand.brand_colors}-{variant}", "png")
    if dest.exists():
        return VisualAsset(scene_no=scene.scene_no, path=str(dest), kind="image", source="graphic")
    w, h = config.VIDEO_SIZE
    # vertical gradient top→bottom, darkened so white text pops
    grad = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        c = tuple(int((top[i] * (1 - t) + bottom[i] * t) * (0.75 if variant == 1 else 0.9)) for i in range(3))
        grad.putpixel((0, y), c)
    img = grad.resize((w, h)).convert("RGBA")
    shapes = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(shapes)
    spots = [((-200, 200), 620), ((700, 1300), 760), ((850, -150), 420)] if variant != 2 else \
            [((600, 250), 560), ((-250, 1100), 700), ((300, 1700), 380)]
    for (x, y), r in spots:
        d.ellipse([x, y, x + r, y + r], fill=(255, 255, 255, 38))
    img.alpha_composite(shapes.filter(ImageFilter.GaussianBlur(40)))
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(dest)
    return VisualAsset(scene_no=scene.scene_no, path=str(dest), kind="image", source="graphic")


# ── ElevenLabs AI video ───────────────────────────────────

def inbox_clip(scene: Scene, reel_key: str, avoid: set[str] | None = None) -> VisualAsset:
    """A clip someone made outside the app and dropped into assets/ai_clips/ (see tools/clip_inbox.py)."""
    from tools import clip_inbox

    path = clip_inbox.find(reel_key, scene, avoid) if reel_key else None
    if not path:
        raise ProviderUnavailable(f"no clip in the inbox yet (job {clip_inbox.job_id(reel_key, scene)})")
    return VisualAsset(scene_no=scene.scene_no, path=str(path), kind="video", source="elevenlabs",
                       note="AI clip from the inbox")


def elevenlabs_video(scene: Scene, reel_key: str, avoid: set[str] | None = None) -> VisualAsset:
    from tools import elevenlabs as el

    prompt = (scene.video_prompt or scene.image_prompt).strip()
    if not prompt:
        raise ProviderUnavailable("scene has no video prompt")
    try:
        path = el.video_clip(prompt, reel_key=reel_key, avoid=avoid)
    except el.ElevenLabsUnavailable as exc:
        raise ProviderUnavailable(str(exc)) from exc
    return VisualAsset(scene_no=scene.scene_no, path=str(path), kind="video", source="elevenlabs",
                       note=config.ELEVEN_VIDEO_MODEL)


# ── Orchestration ─────────────────────────────────────────

def get_visual(scene: Scene, brand: BrandBrain, client: GeminiClient,
               providers: list[str] | None = None, avoid: set[str] | None = None,
               reel_key: str = "") -> VisualAsset:
    """Return a visual for ``scene``, trying providers in order. Never raises.

    ElevenLabs video (paid) is only used for ``ai_video`` scenes; other scenes skip it.
    """
    order = list(providers or config.VISUAL_PROVIDERS)
    if "graphic" not in order:
        order.append("graphic")
    if scene.visual_source != "ai_video" and "elevenlabs" in order:
        order.remove("elevenlabs")
    if scene.visual_source == "ai_video":
        order = ["inbox"] + [p for p in order if p != "inbox"]     # free, local: always try first
    else:
        order = [p for p in order if p != "inbox"]
    if scene.visual_source == "ai_video" and not scene.image_prompt.strip():
        scene = scene.model_copy(update={"image_prompt": scene.video_prompt})   # still-image fallback
    if scene.visual_source == "stock" and "gemini" in order:
        order.remove("gemini")          # stock scenes: real footage first, AI image as late fallback
        order.insert(max(0, order.index("graphic")), "gemini")
    attempts: dict[str, Callable[[], VisualAsset]] = {
        "inbox": lambda: inbox_clip(scene, reel_key, avoid),
        "elevenlabs": lambda: elevenlabs_video(scene, reel_key, avoid),
        "gemini": lambda: gemini_image(scene, client),
        "pixabay": lambda: pixabay_media(scene, want_video=scene.visual_source in ("stock", "ai_video"), avoid=avoid),
        "pexels": lambda: pexels_media(scene),
        "graphic": lambda: graphic_scene(scene, brand),
    }
    notes = []
    for name in order:
        fn = attempts.get(name)
        if fn is None:
            continue
        try:
            asset = fn()
            if notes:
                asset.note = (asset.note + " | " if asset.note else "") + "fell back after: " + "; ".join(notes)
            return asset
        except ProviderUnavailable as exc:
            notes.append(f"{name}: {exc}")
        except Exception as exc:  # noqa: BLE001 - a broken provider must not stop the reel
            from core.errors import friendly_error
            notes.append(f"{name}: {friendly_error(exc)[:110]}")
    raise AssertionError("graphic provider cannot fail")  # pragma: no cover
