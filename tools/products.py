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


def product_image(key: str) -> Path | None:
    """Real photo (background removed, cached) if present, else the placeholder, else None."""
    for ext in PHOTO_EXT:
        real = config.PRODUCTS_DIR / f"{key}{ext}"
        if real.exists():
            from tools.cutout import cutout
            try:
                return cutout(real)[0]
            except Exception as exc:  # noqa: BLE001 - fall back to the raw photo
                log.warning("Cut-out failed for %s: %s", real.name, str(exc)[:120])
                return real
    ph = config.PRODUCTS_DIR / f"{key}.{PLACEHOLDER_TAG}.png"
    return ph if ph.exists() else None
