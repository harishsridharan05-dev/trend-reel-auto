"""Tighten story reels: cut the dead air that AI video clips have around the spoken line.

An AI video model asked for an 8-second shot often speaks for only 4-5 seconds and fills the rest
with a pause before the line or a long, silent hold after it. Joined as-is, the reel feels slow and
the cuts feel like gaps. This module finds where the speech is in each clip and keeps only that
window, plus a short lead-in, a short tail, and a longer reaction beat on the final shot.

Speech is located with Whisper word timings (room sound and TV noise defeat a loudness check).
If Whisper is unavailable, or what it heard doesn't match the script, the window is estimated
from the line's word count instead.
"""
from __future__ import annotations

import logging
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

LEAD_S = 0.15          # kept before the first word (the cut lands just before they speak)
TAIL_S = 0.45          # kept after the last word (a breath, then cut on to the next shot)
LAST_TAIL_S = 1.1      # payoff shot: keep the reaction / punchline beat
MIN_SHOT_S = 2.5       # never cut a shot shorter than this
WORDS_PER_S = 2.6      # natural Indian-English speaking rate, for the estimate
EST_START_S = 0.3      # estimate: speech starts this far in


@dataclass(frozen=True)
class Window:
    start: float
    end: float
    method: str          # whisper | estimate | full

    @property
    def duration(self) -> float:
        return round(self.end - self.start, 3)


def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) > 2}


def _fit(start: float, end: float, clip_dur: float, last: bool) -> tuple[float, float]:
    """Pad the speech window, keep it inside the clip and at least MIN_SHOT_S long."""
    s = max(0.0, start - LEAD_S)
    e = min(clip_dur, end + (LAST_TAIL_S if last else TAIL_S))
    if e - s < MIN_SHOT_S:
        e = min(clip_dur, s + MIN_SHOT_S)
        s = max(0.0, e - MIN_SHOT_S)
    return round(s, 3), round(e, 3)


def window_from_words(words: list[tuple[str, float, float]], dialogue: str, clip_dur: float,
                      last: bool = False) -> Window | None:
    """Window from Whisper words; None if nothing usable was heard or it doesn't match the line."""
    if not words:
        return None
    script = _tokens(dialogue)
    heard = _tokens(" ".join(w for w, _, _ in words))
    if script and len(script & heard) < max(1, len(script) // 3):
        return None          # heard something else (crowd chatter, a hallucination): don't trust it
    s, e = _fit(float(words[0][1]), float(words[-1][2]), clip_dur, last)
    return Window(s, e, "whisper")


def estimate_window(dialogue: str, clip_dur: float, last: bool = False) -> Window:
    """Window guessed from the word count: speech assumed to start just after the shot opens."""
    n = len(dialogue.split())
    if not n:
        return Window(0.0, round(clip_dur, 3), "full")
    s, e = _fit(EST_START_S, EST_START_S + n / WORDS_PER_S, clip_dur, last)
    return Window(s, e, "estimate")


def _extract_wav(clip: str, dest: Path) -> Path | None:
    try:
        import imageio_ffmpeg

        dest.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-y", "-i", clip, "-vn",
                        "-ac", "1", "-ar", "16000", str(dest)], check=True, timeout=60)
        return dest if dest.exists() and dest.stat().st_size > 1000 else None
    except Exception as exc:  # noqa: BLE001 - no audio track or ffmpeg trouble → estimate instead
        log.info("speech trim: could not read audio from %s (%s)", Path(clip).name, exc)
        return None


def clip_window(clip: str, dialogue: str, clip_dur: float, last: bool, work_dir: Path) -> Window:
    """Where to cut one story clip. Never raises."""
    if not dialogue.strip():
        return Window(0.0, round(clip_dur, 3), "full")       # wordless shot: it is all action
    wav = _extract_wav(clip, work_dir / f"{Path(clip).stem}_16k.wav")
    if wav is not None:
        try:
            from tools.captions import whisper_words

            win = window_from_words(whisper_words(str(wav)), dialogue, clip_dur, last)
            if win:
                return win
        except Exception as exc:  # noqa: BLE001 - Whisper missing or failed → estimate
            log.info("speech trim: Whisper unavailable for %s (%s)", Path(clip).name, exc)
    return estimate_window(dialogue, clip_dur, last)
