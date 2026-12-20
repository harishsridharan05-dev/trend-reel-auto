"""Product background removal, cached once per photo.

Uses BRIA's official RMBG-1.4 ONNX model from Hugging Face (``briaai/RMBG-1.4``,
free for non-commercial use; set ``CUTOUT_MODEL_REPO`` / ``CUTOUT_MODEL_FILE``
to swap it). Photos that already have transparency are used as they are.
If the model can't be loaded, a simple "remove the flat background colour"
method is used instead, so compositing never fails.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

import config
from core.logging_setup import get_logger

log = get_logger(__name__)
MODEL_REPO = os.getenv("CUTOUT_MODEL_REPO", "briaai/RMBG-1.4")
MODEL_FILE = os.getenv("CUTOUT_MODEL_FILE", "onnx/model_quantized.onnx")
SIZE = 1024


def has_transparency(img: Image.Image) -> bool:
    if img.mode not in ("RGBA", "LA", "P"):
        return False
    alpha = np.asarray(img.convert("RGBA"))[..., 3]
    return bool((alpha < 250).mean() > 0.02)


@lru_cache(maxsize=1)
def _session():
    import onnxruntime as ort
    from huggingface_hub import hf_hub_download

    from tools.hf_guard import check_repo

    path = hf_hub_download(check_repo(MODEL_REPO), MODEL_FILE)
    return ort.InferenceSession(path, providers=["CPUExecutionProvider"])


def model_mask(img: Image.Image) -> np.ndarray:
    """Foreground probability 0..1 at the image's size (RMBG-1.4 preprocessing)."""
    sess = _session()
    x = np.asarray(img.convert("RGB").resize((SIZE, SIZE), Image.BILINEAR), dtype=np.float32) / 255.0
    x = (x - 0.5) / 1.0
    out = sess.run(None, {sess.get_inputs()[0].name: x.transpose(2, 0, 1)[None]})[0][0, 0]
    out = (out - out.min()) / max(1e-6, out.max() - out.min())
    return np.asarray(Image.fromarray((out * 255).astype(np.uint8)).resize(img.size, Image.BILINEAR)) / 255.0


def colour_key_mask(img: Image.Image, tol: float = 38.0) -> np.ndarray:
    """Fallback: treat pixels close to the average border colour as background."""
    rgb = np.asarray(img.convert("RGB"), dtype=np.float32)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(rgb - bg, axis=2)
    return np.clip((dist - tol * 0.5) / tol, 0, 1)


def cutout(src: Path, cache_dir: Path | None = None) -> tuple[Path, str]:
    """Return (path to RGBA cut-out, method). Cached next to the media cache."""
    img = Image.open(src)
    if has_transparency(img):
        return src, "already transparent"
    cache_dir = Path(cache_dir or config.MEDIA_CACHE_DIR / "cutouts")
    dest = cache_dir / f"{src.stem}_{int(src.stat().st_mtime)}.png"
    if dest.exists():
        return dest, "cached"
    try:
        mask, method = model_mask(img), "rmbg-1.4"
    except Exception as exc:  # noqa: BLE001 - never block compositing
        log.warning("Cut-out model unavailable (%s); using simple background removal", str(exc)[:120])
        mask, method = colour_key_mask(img), "colour key"
    alpha = Image.fromarray((mask * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1))
    rgba = img.convert("RGB").convert("RGBA")
    rgba.putalpha(alpha)
    bbox = rgba.getbbox()
    if bbox:
        rgba = rgba.crop(bbox)
    cache_dir.mkdir(parents=True, exist_ok=True)
    rgba.save(dest)
    log.info("Cut-out: %s → %s (%s)", src.name, dest.name, method)
    return dest, method
