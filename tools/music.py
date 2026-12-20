"""Background music: pick a royalty-free track from ``assets/music`` by mood and duck it under the voice.

Name files by mood, e.g. ``upbeat_1.mp3``, ``dramatic-2.wav``. If no track
matches the mood, any track is used; if the folder is empty, the reel has
voice only (logged, never an error).
"""
from __future__ import annotations

import random
from pathlib import Path

import numpy as np

import config
from core.logging_setup import get_logger

log = get_logger(__name__)
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".ogg", ".aac", ".flac"}
DUCK_LEVEL = 0.15        # music volume while someone is speaking
OPEN_LEVEL = 0.45        # music volume with no voice (end card, pauses)
FADE_S = 0.25


def pick_track(mood: str, music_dir: Path | None = None, seed: str = "") -> Path | None:
    folder = Path(music_dir or config.MUSIC_DIR)
    tracks = sorted(p for p in folder.glob("*") if p.suffix.lower() in AUDIO_EXT) if folder.exists() else []
    if not tracks:
        return None
    matching = [p for p in tracks if mood.lower() in p.stem.lower()] or tracks
    return random.Random(seed or mood).choice(matching)


def duck_envelope(t: np.ndarray, speech: list[tuple[float, float]], total: float) -> np.ndarray:
    """Volume per timestamp: DUCK_LEVEL inside speech spans, OPEN_LEVEL elsewhere, short ramps, fade-out."""
    t = np.asarray(t, dtype=float)
    vol = np.full_like(t, OPEN_LEVEL)
    for s, e in speech:
        inside = np.clip(np.minimum((t - (s - FADE_S)) / FADE_S, ((e + FADE_S) - t) / FADE_S), 0, 1)
        vol = np.minimum(vol, OPEN_LEVEL - (OPEN_LEVEL - DUCK_LEVEL) * inside)
    fade_out = np.clip((total - t) / 0.8, 0, 1)
    fade_in = np.clip(t / 0.3, 0, 1)
    return vol * fade_out * fade_in


def music_clip(path: Path, total: float, speech: list[tuple[float, float]]):
    """A MoviePy AudioClip of ``path`` looped/cut to ``total`` seconds with ducking applied."""
    from moviepy import AudioFileClip, afx

    clip = AudioFileClip(str(path))
    if clip.duration < total:
        clip = clip.with_effects([afx.AudioLoop(duration=total)])
    clip = clip.subclipped(0, total)

    def apply(get_frame, t):
        frame = get_frame(t)
        env = duck_envelope(np.atleast_1d(t), speech, total)
        return frame * (env[:, None] if frame.ndim == 2 else env)
    return clip.transform(apply, keep_duration=True)
