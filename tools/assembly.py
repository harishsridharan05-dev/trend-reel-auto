"""Reel assembly with MoviePy 2.x: 1080×1920, 30 fps, H.264 (preset veryfast).

Layers, bottom to top:
  scene visual (Ken Burns on stills, centre-cropped stock video)
  → product image (if the scene shows one)
  → on-screen text (upper third)
  → hook text (first 2 s)
  → end card (brand name as plain text + CTA + demo offer)
  → word-by-word captions (lower third, spoken word in the brand colour)
  → disclaimer watermark on every frame (top corner)
Audio: voiceover + optional music ducked to ~15% under the voice.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image

import config
from agents.schemas import Storyboard, VisualAsset
from core.brand import BrandBrain
from core.logging_setup import get_logger
from tools.products import product_image
from tools.text_render import caption_image, text_image

log = get_logger(__name__)
W, H = config.VIDEO_SIZE
FPS = config.VIDEO_FPS
HOOK_S = 2.0
END_CARD_S = 2.6
SOFT_END_CARD_S = 1.8          # story reels: a quiet sign-off, not an ad slate
KB_ZOOM = 1.14          # Ken Burns: how far stills zoom / pan


@dataclass
class AssemblyInput:
    storyboard: Storyboard
    visuals: dict[int, VisualAsset]       # scene_no → asset
    durations: list[float]                # final seconds per scene (fitted to the voice)
    voice_path: str | None
    offer: str = ""
    words: list = field(default_factory=list)          # captions.Word list for word-by-word captions
    music_path: str | None = None
    native_audio: bool = False        # story reels: keep each AI clip's own sound (dialogue)
    clip_offsets: dict = field(default_factory=dict)   # scene_no → second to start the clip at (speech trim)


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def _similar(a: str, b: str) -> bool:
    """True when two short texts share most of their words (e.g. hook vs first on-screen text)."""
    wa, wb = (set(re.findall(r"[a-z0-9]+", x.lower())) for x in (a, b))
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= 0.6


def _ease(p: float) -> float:
    return p * p * (3 - 2 * p)  # smoothstep


def cover(img: Image.Image, w: int, h: int) -> Image.Image:
    """Scale to cover (w, h) and centre-crop."""
    s = max(w / img.width, h / img.height)
    img = img.resize((max(w, round(img.width * s)), max(h, round(img.height * s))), Image.LANCZOS)
    x, y = (img.width - w) // 2, (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def ken_burns_frames(path: str, duration: float, motion: str):
    """Return a frame function t → HxWx3 uint8 with smooth zoom or pan on a still."""
    bw, bh = round(W * KB_ZOOM), round(H * KB_ZOOM)
    base = cover(Image.open(path).convert("RGB"), bw, bh)

    def frame(t: float) -> np.ndarray:
        p = _ease(min(1.0, max(0.0, t / max(duration, 1e-3))))
        if motion in ("zoom_in", "zoom_out"):
            z = p if motion == "zoom_in" else 1 - p
            cw, ch = bw - (bw - W) * z, bh - (bh - H) * z
            x0, y0 = (bw - cw) / 2, (bh - ch) / 2
        else:  # pan: fixed window slightly larger than the frame, sliding horizontally
            cw, ch = W * 1.04, H * 1.04
            span = bw - cw
            x0 = span * (1 - p) if motion == "pan_left" else span * p
            y0 = (bh - ch) / 2
        return np.asarray(base.resize((W, H), Image.BILINEAR, box=(x0, y0, x0 + cw, y0 + ch)))
    return frame


def _scene_clip(asset: VisualAsset, duration: float, motion: str, keep_audio: bool = False,
                offset: float | None = None):
    from moviepy import VideoClip, VideoFileClip, vfx

    if asset.kind == "video":
        try:
            clip = VideoFileClip(asset.path, audio=keep_audio)
            s = max(W / clip.w, H / clip.h)
            clip = clip.resized(s).cropped(x_center=clip.w * s / 2, y_center=clip.h * s / 2, width=W, height=H)
            if clip.duration < duration:
                ratio = clip.duration / duration
                # slightly longer than the clip: slow it down (looks natural); much longer: loop it
                clip = (clip.with_effects([vfx.MultiplySpeed(ratio)]) if ratio >= 0.6
                        else clip.with_effects([vfx.Loop(duration=duration)]))
            if offset is not None:        # story reels: exact cut chosen around the spoken line
                start = max(0.0, min(offset, clip.duration - duration))
            else:
                start = 0.0 if clip.duration <= duration + 1 else min(1.0, clip.duration - duration)
            clip = clip.subclipped(start, start + duration)
            if keep_audio and clip.audio is not None:
                from moviepy import afx     # tiny fades so hard cuts between shots don't click
                clip = clip.with_audio(clip.audio.with_effects([afx.AudioFadeIn(0.03), afx.AudioFadeOut(0.05)]))
            return clip
        except Exception as exc:  # noqa: BLE001 - unreadable video → still frame from first frame not possible; fail up
            raise RuntimeError(f"could not read video for scene {asset.scene_no}: {exc}") from exc
    return VideoClip(ken_burns_frames(asset.path, duration, motion), duration=duration)


def _overlay(img: Image.Image, start: float, duration: float, pos, fade: float = 0.12):
    from moviepy import ImageClip, vfx

    clip = ImageClip(np.asarray(img), transparent=True).with_start(start).with_duration(duration).with_position(pos)
    return clip.with_effects([vfx.CrossFadeIn(fade)]) if fade else clip


def _product_layer(key: str, start: float, duration: float, corner: bool = False):
    """Product photo card: centred for montage reels; small, bottom-right for story reels (faces stay clear)."""
    path = product_image(key)
    if not path:
        return None
    img = Image.open(path).convert("RGBA")
    img.thumbnail((300, 300) if corner else (540, 540), Image.LANCZOS)
    # soft shadow
    shadow = Image.new("RGBA", (img.width + 40, img.height + 40), (0, 0, 0, 0))
    alpha = img.split()[-1].point(lambda a: int(a * 0.35))
    shadow.paste(Image.new("RGBA", img.size, (0, 0, 0, 255)), (28, 34), alpha)
    shadow.alpha_composite(img, (0, 0))
    pos = (W - shadow.width - 40, int(H * 0.79)) if corner else ((W - shadow.width) // 2, int(H * 0.36))
    return _overlay(shadow, start, duration, pos, fade=0.18)


def _end_card(brand: BrandBrain, cta: str, offer: str):
    from moviepy import ImageClip

    colors = [_hex(c) for c in (brand.brand_colors or ["#5B2D90", "#FFFFFF", "#FF3269"])]
    primary, accent = colors[0], colors[-1]
    grad = Image.new("RGB", (1, 256))
    for y in range(256):
        t = y / 255
        grad.putpixel((0, y), tuple(int(primary[i] * (1 - t * 0.5) + accent[i] * t * 0.5) for i in range(3)))
    card = grad.resize((W, H)).convert("RGBA")
    name = text_image(brand.company, 190, W - 160, weight="bold")                 # plain text, never a logo
    if name.height > 260:                                                         # long names: keep them on one line
        name = text_image(brand.company, 130, W - 120, weight="bold")
    top = int(H * 0.30)
    card.alpha_composite(name, ((W - name.width) // 2, top))
    tagline = text_image(brand.core_promise, 46, W - 220, weight="semibold", fill=(255, 255, 255, 230))
    card.alpha_composite(tagline, ((W - tagline.width) // 2, top + name.height + 10))
    y = max(int(H * 0.55), top + name.height + 10 + tagline.height + 70)          # never overlap the tagline
    if cta:
        pill = text_image(cta, 64, W - 200, weight="bold", fill=(*primary, 255), box=(255, 255, 255, 255), pad=36)
        card.alpha_composite(pill, ((W - pill.width) // 2, y))
        y += pill.height + 40
    if offer and offer.strip().lower() != (cta or "").strip().lower():
        off = text_image(offer, 44, W - 220, weight="semibold", fill=(255, 255, 255, 255),
                         box=(0, 0, 0, 90), pad=24)
        card.alpha_composite(off, ((W - off.width) // 2, y))
    return ImageClip(np.asarray(card.convert("RGB"))).with_duration(END_CARD_S)


def _soft_end_card(brand: BrandBrain, handle: str):
    """Story reels: brand name and handle only, so the reel ends like a creator's post, not a commercial."""
    from moviepy import ImageClip

    primary = _hex((brand.brand_colors or ["#5B2D90"])[0])
    card = Image.new("RGBA", (W, H), (*[int(c * 0.35) for c in primary], 255))
    name = text_image(brand.company, 120, W - 160, weight="bold")
    card.alpha_composite(name, ((W - name.width) // 2, int(H * 0.42)))
    if handle.strip():
        h = text_image(handle.strip(), 50, W - 220, weight="semibold", fill=(255, 255, 255, 200))
        card.alpha_composite(h, ((W - h.width) // 2, int(H * 0.42) + name.height + 24))
    return ImageClip(np.asarray(card.convert("RGB"))).with_duration(SOFT_END_CARD_S)


def caption_clips(words: list, accent: tuple[int, int, int], until: float) -> list:
    """Bold lower-third captions, 1-3 words at a time, the spoken word highlighted in the brand colour."""
    from tools.captions import chunk_words

    clips = []
    chunks = [c for c in chunk_words(words) if c and c[0].start < until]
    for ci, chunk in enumerate(chunks):
        chunk_end = min(until, chunks[ci + 1][0].start if ci + 1 < len(chunks) else chunk[-1].end + 0.35)
        texts = [w.text for w in chunk]
        for wi, w in enumerate(chunk):
            start = w.start if wi else chunk[0].start
            end = chunk[wi + 1].start if wi + 1 < len(chunk) else chunk_end
            if end - start < 0.02:
                continue
            img = caption_image(texts, wi, 84, W - 140, highlight=(*accent, 255))
            clips.append(_overlay(img, start, end - start, ("center", int(H * 0.70) - img.height // 2), fade=0))
    return clips


def _watermark(brand: BrandBrain, duration: float):
    wm = text_image(brand.disclaimer, 30, 700, weight="semibold", fill=(255, 255, 255, 215), stroke=3,
                    stroke_fill=(0, 0, 0, 150))
    return _overlay(wm, 0, duration, (W - wm.width - 34, 46), fade=0)


def _speech_spans(words: list) -> list[tuple[float, float]]:
    """One (start, end) span per voiceover line, for ducking the music."""
    spans: dict[int, list[float]] = {}
    for w in words:
        s = spans.setdefault(w.line, [w.start, w.end])
        s[0], s[1] = min(s[0], w.start), max(s[1], w.end)
    return [tuple(v) for v in spans.values()]


def assemble_reel(inp: AssemblyInput, brand: BrandBrain, out_path: Path) -> float:
    """Render the reel to ``out_path``. Returns the final duration in seconds."""
    from moviepy import AudioFileClip, CompositeAudioClip, CompositeVideoClip, concatenate_videoclips

    sb = inp.storyboard
    accent = _hex(brand.brand_colors[-1]) if brand.brand_colors else (255, 50, 105)
    scene_clips = []
    for scene, dur in zip(sb.scenes, inp.durations):
        base = _scene_clip(inp.visuals[scene.scene_no], dur, scene.camera_motion,
                           keep_audio=inp.native_audio and inp.visuals[scene.scene_no].kind == "video",
                           offset=inp.clip_offsets.get(scene.scene_no))
        if inp.native_audio and base.audio is None:
            from moviepy import AudioClip
            base = base.with_audio(AudioClip(lambda t: np.zeros((len(np.atleast_1d(t)), 2)),
                                             duration=dur, fps=44100))
        layers = [base]
        if scene.show_product and scene.product_image_key:
            prod = _product_layer(scene.product_image_key, 0, dur, corner=sb.style == "story")
            if prod is not None:
                layers.append(prod)
        text = scene.on_screen_text.strip()
        if text and scene.scene_no == sb.scenes[0].scene_no and _similar(text, sb.hook_text):
            text = ""  # don't repeat the hook straight after it
        if text:
            # first scene: wait for the hook to finish so the two never overlap
            start = HOOK_S if scene.scene_no == sb.scenes[0].scene_no and sb.hook_text else 0.0
            if dur - start >= 0.8:
                img = text_image(text, 74, W - 160, weight="bold", stroke=6, stroke_fill=(0, 0, 0, 230))
                layers.append(_overlay(img, start, dur - start, ("center", int(H * 0.17))))
        comp = CompositeVideoClip(layers, size=(W, H)).with_duration(dur)
        if inp.native_audio and base.audio is not None:
            comp = comp.with_audio(base.audio.with_duration(dur))
        scene_clips.append(comp)

    body = concatenate_videoclips(scene_clips, method="chain")
    end = (_soft_end_card(brand, sb.end_card_cta) if sb.style == "story"
           else _end_card(brand, sb.end_card_cta, inp.offer))
    video = concatenate_videoclips([body, end], method="chain")
    total = video.duration

    top = [video]
    if sb.hook_text.strip():
        if sb.style == "story":     # creator-caption look, not an ad banner
            hook = text_image(sb.hook_text, 78, W - 160, weight="bold", fill=(255, 255, 255, 255),
                              stroke=6, stroke_fill=(0, 0, 0, 200))
        else:
            hook = text_image(sb.hook_text, 92, W - 140, weight="bold", fill=(255, 255, 255, 255),
                              box=(*accent, 235), pad=34)
        hook_y = int(H * 0.13) if sb.style == "story" else int(H * 0.36)     # story: keep faces visible
        top.append(_overlay(hook, 0, min(HOOK_S, body.duration), ("center", hook_y), fade=0.1))
    if inp.words:
        top.extend(caption_clips(inp.words, accent, until=body.duration))
    top.append(_watermark(brand, total))
    final = CompositeVideoClip(top, size=(W, H)).with_duration(total)

    audio_tracks = []
    if inp.native_audio and body.audio is not None:
        audio_tracks.append(body.audio)
    if inp.voice_path and Path(inp.voice_path).exists():
        voice = AudioFileClip(inp.voice_path)
        audio_tracks.append(voice.subclipped(0, min(voice.duration, total)))
    if inp.music_path:
        from tools.music import music_clip
        speech = _speech_spans(inp.words)
        audio_tracks.append(music_clip(Path(inp.music_path), total, speech))
    if audio_tracks:
        final = final.with_audio(CompositeAudioClip(audio_tracks).with_duration(total))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    final.write_videofile(str(out_path), fps=FPS, codec="libx264", audio_codec="aac", preset="veryfast",
                          threads=4, ffmpeg_params=["-pix_fmt", "yuv420p", "-movflags", "+faststart"],
                          logger=None)
    final.close()
    log.info("Assembly: wrote %s (%.1fs)", out_path, total)
    return total
