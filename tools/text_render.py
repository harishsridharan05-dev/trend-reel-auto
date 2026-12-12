"""Render text to transparent PNG-style RGBA images with Pillow.

Used for hook text, on-screen text, the watermark and the end card. Text is
drawn with the bundled Poppins font and a dark outline so it stays legible on
any background. Characters the font lacks (emoji) are dropped.
"""
from __future__ import annotations

from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

import config

_FONT_FILES = {"regular": "Poppins-Regular.ttf", "semibold": "Poppins-SemiBold.ttf", "bold": "Poppins-Bold.ttf"}


@lru_cache(maxsize=32)
def font(size: int, weight: str = "bold") -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    path = config.FONTS_DIR / _FONT_FILES.get(weight, _FONT_FILES["bold"])
    try:
        return ImageFont.truetype(str(path), size)
    except OSError:
        return ImageFont.load_default(size=size)


@lru_cache(maxsize=1)
def _charset() -> frozenset[int] | None:
    try:
        from fontTools.ttLib import TTFont
        return frozenset(TTFont(str(config.FONTS_DIR / _FONT_FILES["regular"])).getBestCmap())
    except Exception:  # noqa: BLE001 - no font → keep text as is
        return None


def clean(text: str) -> str:
    cs = _charset()
    s = (text or "").replace("‍", "").replace("️", "")
    if cs is None:
        return s
    return " ".join("".join(ch for ch in s if ord(ch) in cs).split())


def wrap(text: str, fnt, max_width: int) -> list[str]:
    words, lines, cur = clean(text).split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if fnt.getlength(trial) <= max_width or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def text_image(text: str, size: int, max_width: int, *, weight: str = "bold",
               fill: tuple[int, ...] = (255, 255, 255, 255), stroke: int = 0,
               stroke_fill: tuple[int, ...] = (0, 0, 0, 255), align: str = "center",
               box: tuple[int, ...] | None = None, pad: int = 0, line_gap: float = 1.15) -> Image.Image:
    """Return an RGBA image containing ``text`` wrapped to ``max_width`` pixels.

    ``box`` draws a rounded background (RGBA) behind the text with ``pad`` pixels.
    """
    fnt = font(size, weight)
    lines = wrap(text, fnt, max_width - 2 * pad) or [""]
    line_h = int(size * line_gap)
    widths = [int(fnt.getlength(l)) for l in lines]
    w = max(widths) + 2 * pad + 2 * stroke
    h = line_h * len(lines) + 2 * pad + 2 * stroke + int(size * 0.25)
    img = Image.new("RGBA", (max(w, 1), max(h, 1)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if box:
        d.rounded_rectangle([0, 0, w - 1, h - 1], radius=min(36, h // 3), fill=box)
    for i, (line, lw) in enumerate(zip(lines, widths)):
        x = {"left": pad + stroke, "right": w - pad - stroke - lw}.get(align, (w - lw) // 2)
        d.text((x, pad + stroke + i * line_h), line, font=fnt, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
    return img


def caption_image(words: list[str], active: int, size: int, max_width: int, *,
                  fill=(255, 255, 255, 255), highlight=(255, 50, 105, 255), stroke: int = 9,
                  stroke_fill=(0, 0, 0, 255)) -> Image.Image:
    """A caption chunk with word ``active`` drawn in the highlight colour (bold, outlined, centred)."""
    fnt = font(size, "bold")
    words = [clean(w) for w in words]
    space = fnt.getlength(" ")
    lines: list[list[int]] = [[]]
    width = 0.0
    for i, w in enumerate(words):
        wl = fnt.getlength(w)
        if lines[-1] and width + space + wl > max_width:
            lines.append([])
            width = 0.0
        width += (space if lines[-1] else 0) + wl
        lines[-1].append(i)
    line_h = int(size * 1.18)
    line_w = [sum(fnt.getlength(words[i]) for i in ln) + space * (len(ln) - 1) for ln in lines]
    w_img = int(max(line_w)) + 2 * stroke + 4
    h_img = line_h * len(lines) + 2 * stroke + int(size * 0.25)
    img = Image.new("RGBA", (w_img, h_img), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for li, (ln, lw) in enumerate(zip(lines, line_w)):
        x = (w_img - lw) / 2
        for i in ln:
            d.text((x, stroke + li * line_h), words[i], font=fnt, fill=highlight if i == active else fill,
                   stroke_width=stroke, stroke_fill=stroke_fill)
            x += fnt.getlength(words[i]) + space
    return img
