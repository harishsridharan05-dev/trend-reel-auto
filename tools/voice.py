"""Voiceover: ElevenLabs (paid, best quality, gives word timings), then Kokoro TTS (local CPU), then edge-tts.

Each scene's line is synthesised separately so scene lengths can be fitted to
the real audio. The clips are joined into one WAV with short pauses.
If every provider fails, a silent track is returned and the reel still renders.

Kokoro needs Python 3.10-3.12 and downloads its weights once from the official
``hexgrad/Kokoro-82M`` Hugging Face repo. edge-tts needs internet.
"""
from __future__ import annotations

import asyncio
import hashlib
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

import config
from core.logging_setup import get_logger

log = get_logger(__name__)
SAMPLE_RATE = 24_000
GAP_S = 0.18          # pause after each line
KOKORO_REPO = "hexgrad/Kokoro-82M"


@dataclass
class VoiceTrack:
    path: str
    line_durations: list[float]       # seconds of speech per line, including the gap
    provider: str                     # elevenlabs | kokoro | edge | silent
    warnings: list[str] = field(default_factory=list)
    words: list[tuple[str, float, float, int]] = field(default_factory=list)   # (word, start, end, line) on this track

    @property
    def total(self) -> float:
        return sum(self.line_durations)


# ── providers: each returns mono float32 audio at SAMPLE_RATE ──

@lru_cache(maxsize=1)
def _kokoro_pipeline():
    from kokoro import KPipeline  # needs Python < 3.13

    from tools.hf_guard import check_repo

    return KPipeline(lang_code=config.KOKORO_LANG, repo_id=check_repo(KOKORO_REPO))


def kokoro_tts(text: str) -> np.ndarray:
    pipe = _kokoro_pipeline()
    chunks = [np.asarray(audio, dtype=np.float32) for _, _, audio in pipe(text, voice=config.KOKORO_VOICE, speed=1.05)
              if audio is not None]
    if not chunks:
        raise RuntimeError("Kokoro produced no audio")
    return np.concatenate(chunks)


def _ffmpeg() -> str:
    """The FFmpeg that ships with imageio-ffmpeg (installed with MoviePy): no separate install needed."""
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def edge_tts(text: str, tmp_dir: Path) -> np.ndarray:
    import edge_tts as et

    mp3 = tmp_dir / f"edge_{hashlib.md5(text.encode()).hexdigest()[:10]}.mp3"
    asyncio.run(et.Communicate(text, config.EDGE_VOICE, rate="+6%").save(str(mp3)))
    wav = mp3.with_suffix(".wav")
    subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-i", str(mp3), "-ac", "1", "-ar", str(SAMPLE_RATE),
                    str(wav)], check=True)
    audio, _ = sf.read(wav, dtype="float32")
    return audio


def _trim_span(audio: np.ndarray, thresh: float = 0.01) -> tuple[int, int]:
    """Sample range without leading/trailing silence."""
    idx = np.where(np.abs(audio) > thresh)[0]
    if len(idx) == 0:
        return 0, len(audio)
    pad = int(0.04 * SAMPLE_RATE)
    return max(0, idx[0] - pad), min(len(audio), idx[-1] + pad)


def _trim(audio: np.ndarray, thresh: float = 0.01) -> np.ndarray:
    """Cut leading/trailing silence so pacing stays snappy."""
    a, b = _trim_span(audio, thresh)
    return audio[a:b]


def _decode_mp3(data: bytes, tmp_dir: Path) -> np.ndarray:
    mp3 = tmp_dir / f"el_{hashlib.md5(data).hexdigest()[:12]}.mp3"
    mp3.write_bytes(data)
    wav = mp3.with_suffix(".wav")
    subprocess.run([_ffmpeg(), "-y", "-loglevel", "error", "-i", str(mp3), "-ac", "1", "-ar", str(SAMPLE_RATE),
                    str(wav)], check=True)
    audio, _ = sf.read(wav, dtype="float32")
    return audio


def elevenlabs_tts(text: str, tmp_dir: Path) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    """Audio (trimmed) and word timings relative to the trimmed audio."""
    from tools import elevenlabs as el

    data, words = el.speech(text)
    audio = _decode_mp3(data, tmp_dir)
    a, b = _trim_span(audio)
    shift = a / SAMPLE_RATE
    end = (b - a) / SAMPLE_RATE
    timed = [(w.text, max(0.0, w.start - shift), min(end, max(0.0, w.end - shift))) for w in words]
    return audio[a:b], timed


def synthesize_lines(lines: list[str], out_path: Path, provider: str | None = None,
                     min_line_s: float = 1.5) -> VoiceTrack:
    """Voice every line, join them, write ``out_path`` (WAV). Never raises."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    first = (provider or config.VOICE_PROVIDER).lower()
    order = [first] + [p for p in ("elevenlabs", "kokoro", "edge") if p != first]
    from tools import elevenlabs as el
    if not el.configured():
        order = [p for p in order if p != "elevenlabs"]
    warnings: list[str] = []
    tmp_dir = config.MEDIA_CACHE_DIR / "voice"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    for name in order:
        try:
            clips, line_words = [], []
            for line in lines:
                text = line.strip()
                if not text:
                    clips.append(np.zeros(int(min_line_s * SAMPLE_RATE), dtype=np.float32))
                    line_words.append([])
                    continue
                if name == "elevenlabs":
                    audio, timed = elevenlabs_tts(text, tmp_dir)
                    clips.append(audio)
                    line_words.append(timed)
                    continue
                audio = kokoro_tts(text) if name == "kokoro" else edge_tts(text, tmp_dir)
                clips.append(_trim(audio))
                line_words.append([])
            break
        except Exception as exc:  # noqa: BLE001 - fall through to the next provider
            from core.errors import friendly_error
            msg = f"{name} voice unavailable: {friendly_error(exc)[:140]}"
            log.warning("Voiceover: %s", msg)
            warnings.append(msg)
    else:
        name = "silent"
        warnings.append("No voice provider worked; the reel has no voiceover.")
        clips = [np.zeros(int(2.5 * SAMPLE_RATE), dtype=np.float32) for _ in lines]
        line_words = [[] for _ in lines]

    gap = np.zeros(int(GAP_S * SAMPLE_RATE), dtype=np.float32)
    durations, parts = [], []
    for clip in clips:
        seg = np.concatenate([clip, gap])
        if len(seg) < min_line_s * SAMPLE_RATE:      # scenes never shorter than min_line_s
            seg = np.concatenate([seg, np.zeros(int(min_line_s * SAMPLE_RATE) - len(seg), dtype=np.float32)])
        durations.append(len(seg) / SAMPLE_RATE)
        parts.append(seg)
    audio = np.concatenate(parts) if parts else np.zeros(SAMPLE_RATE, dtype=np.float32)
    words, t = [], 0.0
    for i, (lw, dur) in enumerate(zip(line_words, durations)):
        words.extend((w, round(t + s, 3), round(t + e, 3), i) for w, s, e in lw)
        t += dur
    peak = float(np.max(np.abs(audio))) or 1.0
    sf.write(out_path, (audio / peak * 0.89).astype(np.float32), SAMPLE_RATE)
    log.info("Voiceover: %s, %.1fs", name, len(audio) / SAMPLE_RATE)
    return VoiceTrack(path=str(out_path), line_durations=durations, provider=name, warnings=warnings, words=words)
