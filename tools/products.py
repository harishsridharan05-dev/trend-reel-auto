"""Product images for compositing.

Real product photos go in ``assets/products/<key>.png`` (key = slug of the
product name in the Brand Brain, e.g. ``snacks-beverages``). When a photo is
missing, a clean placeholder card is generated so the pipeline still runs.
"""
from __future__ import annotations

import re
from pathlib import Path

from PIL import Image, ImageDraw

import config
from core.brand import BrandBrain
from core.logging_setup import get_logger
from tools.text_render import text_image

log = get_logger(__name__)
PLACEHOLDER_TAG = "placeholder"


def product_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def product_keys(brand: BrandBrain) -> dict[str, str]:
    """key → product name, for every product in the Brand Brain."""
    return {product_key(p): p for p in brand.products}


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def make_placeholder(name: str, color: str, path: Path) -> Path:
    """A transparent 800×800 'product card': rounded shopping bag shape + label."""
    size = 800
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    rgb = _hex(color)
    # handle
    d.rounded_rectangle([290, 90, 510, 250], radius=90, outline=(*rgb, 255), width=34)
    # bag body with shadow
    d.rounded_rectangle([140, 200, 670, 720], radius=60, fill=(0, 0, 0, 70))
    d.rounded_rectangle([120, 180, 650, 700], radius=60, fill=(255, 255, 255, 255), outline=(*rgb, 255), width=10)
    d.rectangle([120, 560, 650, 640], fill=(*rgb, 255))
    label = text_image(name, 54, 460, weight="bold", fill=(*rgb, 255))
    img.alpha_composite(label, ((size - label.width) // 2, max(220, 420 - label.height // 2)))
    tag = text_image("PRODUCT PHOTO HERE", 30, 460, weight="semibold", fill=(255, 255, 255, 255))
    img.alpha_composite(tag, ((size - tag.width) // 2, 600 - tag.height // 2))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path)
    return path


def ensure_product_images(brand: BrandBrain) -> list[str]:
    """Create placeholders for products without a photo. Returns the keys that were created."""
    created = []
    color = brand.brand_colors[0] if brand.brand_colors else "#5B2D90"
    for key, name in product_keys(brand).items():
        has_real = any((config.PRODUCTS_DIR / f"{key}{ext}").exists() for ext in PHOTO_EXT)
        ph = config.PRODUCTS_DIR / f"{key}.{PLACEHOLDER_TAG}.png"
        if not has_real and not ph.exists():
            make_placeholder(name, color, ph)
            created.append(key)
    if created:
        log.warning("No product photos for %d products; created placeholders in %s (replace with <key>.png)",
                    len(created), config.PRODUCTS_DIR)
    return created


PHOTO_EXT = (".png", ".jpg", ".jpeg", ".webp")


def photo_card(src: Path, color: str = "#FFFFFF") -> Path:
    """A rounded-corner card of a photo with a thin brand-colour border (cached).

    Used for brands whose "products" are screens, rooms or scenes (software,
    a VR lab) where cutting the background out would destroy the picture.
    """
    out = config.MEDIA_CACHE_DIR / "cards" / f"{src.stem}.card.png"
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return out
    im = Image.open(src).convert("RGBA")
    im.thumbnail((900, 900))
    border, radius = 10, 48
    w, h = im.width + 2 * border, im.height + 2 * border
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(card).rounded_rectangle([0, 0, w - 1, h - 1], radius=radius, fill=(*_hex(color), 255))
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, im.width - 1, im.height - 1], radius=radius - border, fill=255)
    card.paste(im, (border, border), mask)
    out.parent.mkdir(parents=True, exist_ok=True)
    card.save(out)
    return out


def product_image(key: str, style: str | None = None) -> Path | None:
    """Real photo if present (cut out, or as a rounded card for style "card"),
    else the placeholder, else None. ``style`` defaults to the active brand's."""
    if style is None:
        try:
            from core.brand import load_brand
            brand = load_brand()
            style = brand.product_photo_style
            color = brand.brand_colors[-1] if brand.brand_colors else "#FFFFFF"
        except Exception:  # noqa: BLE001 - a broken profile must not stop assembly
            style, color = "cutout", "#FFFFFF"
    else:
        color = "#FFFFFF"
    for ext in PHOTO_EXT:
        real = config.PRODUCTS_DIR / f"{key}{ext}"
        if real.exists() and style == "card":
            return photo_card(real, color)
        if real.exists():
            from tools.cutout import cutout
            try:
                return cutout(real)[0]
            except Exception as exc:  # noqa: BLE001 - fall back to the raw photo
                log.warning("Cut-out failed for %s: %s", real.name, str(exc)[:120])
                return real
    ph = config.PRODUCTS_DIR / f"{key}.{PLACEHOLDER_TAG}.png"
    return ph if ph.exists() else None
