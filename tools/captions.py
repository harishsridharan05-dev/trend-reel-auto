"""Word-level caption timings for the voiceover.

The script is known, so we only need *when* each word is spoken:
1. faster-whisper (small, CPU, int8) transcribes the voice with word
   timestamps; its words are aligned to the script words so spelling always
   matches the script (brand names stay correct).
2. If Whisper is unavailable, each line's known time span is split between
   its words in proportion to their length. Captions never fail.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from functools import lru_cache

import config
from core.logging_setup import get_logger

log = get_logger(__name__)
WHISPER_MODEL = "Systran/faster-whisper-small"   # official repo, downloaded once


@dataclass
class Word:
    text: str
    start: float
    end: float
    line: int


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())


def proportional_words(lines: list[str], line_durations: list[float], gap_s: float = 0.18) -> list[Word]:
    """Estimate word timings from each line's span (speech fills the span minus the trailing gap)."""
    out, t = [], 0.0
    for i, (line, dur) in enumerate(zip(lines, line_durations)):
        words = line.split()
        speech = max(0.3, dur - gap_s)
        weights = [len(_norm(w)) + 2 for w in words]
        total = sum(weights) or 1
        cur = t
        for w, wt in zip(words, weights):
            d = speech * wt / total
            out.append(Word(w, round(cur, 3), round(cur + d, 3), i))
            cur += d
        t += dur
    return out


def dialogue_words(lines: list[str], shot_durations: list[float], lead_s: float = 0.4,
                   word_s: float = 0.36) -> list[Word]:
    """Estimated timings for story reels: each shot's line starts shortly after the cut, at speaking pace."""
    out, offset = [], 0.0
    for i, (line, dur) in enumerate(zip(lines, shot_durations)):
        n = len(line.split())
        if n:
            span = max(0.4, min(dur - lead_s - 0.2, n * word_s))
            for w in proportional_words([line], [span + 0.18]):
                out.append(Word(w.text, round(w.start + offset + lead_s, 3), round(w.end + offset + lead_s, 3), i))
        offset += dur
    return out


def story_word_timings(lines: list[str], shot_durations: list[float], audio_path: str | None) -> tuple[list[Word], str]:
    """Word timings for dialogue spoken inside AI clips: Whisper on the joined audio, else estimates."""
    est = dialogue_words(lines, shot_durations)
    if not audio_path or not est:
        return est, "estimated"
    try:
        heard = whisper_per_shot(audio_path, shot_durations)
    except Exception as exc:  # noqa: BLE001 - captions must not stop the reel
        log.warning("Captions: Whisper unavailable for dialogue, using estimated timings (%s)", str(exc)[:120])
        return est, "estimated"
    return follow_audio(lines, shot_durations, heard, est), "whisper"


def whisper_per_shot(audio_path: str, shot_durations: list[float]) -> list[tuple[str, float, float]]:
    """Transcribe each shot's slice of the joined dialogue on its own.

    Whisper's timings drift on the joined track, so a word near a cut can land in the
    neighbouring shot ("...surgeon now. Wait!"). Per-shot slices keep every word in its shot.
    """
    import tempfile

    import soundfile as sf

    audio, sr = _load_16k(audio_path), 16_000
    out: list[tuple[str, float, float]] = []
    offset = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        for n, dur in enumerate(shot_durations):
            piece = audio[int(offset * sr): int((offset + dur) * sr)]
            if len(piece) > sr // 4:
                path = f"{tmp}/shot{n}.wav"
                sf.write(path, piece, sr)
                end = max(offset, offset + dur - 0.05)
                out += [(t, min(offset + s, end), min(offset + e, offset + dur)) for t, s, e in whisper_words(path)]
            offset += dur
    return out


def follow_audio(lines: list[str], shot_durations: list[float], heard: list[tuple[str, float, float]],
                 est: list[Word]) -> list[Word]:
    """Captions that follow what the AI clip actually *says*, shot by shot.

    AI video models (and people editing a prompt by hand) often reword a line, so
    the script is only used for spelling: heard words that match the script take
    the script's spelling, other heard words are shown as heard. A shot where
    Whisper heard little of the script (crowd noise, a hallucination) keeps the
    script line with estimated timings instead.
    """
    out: list[Word] = []
    offset = 0.0
    for i, (line, dur) in enumerate(zip(lines, shot_durations)):
        script = [w for w in est if w.line == i]
        said = [h for h in heard if offset <= h[1] < offset + dur and h[0].strip()]
        offset += dur
        if not script:
            continue
        a = [_norm(w.text) for w in script]
        b = [_norm(h[0]) for h in said]
        blocks = difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_matching_blocks()
        matched = {blk.b + k: blk.a + k for blk in blocks for k in range(blk.size)}
        if len(said) < 3 or len(matched) < max(2, len(script) // 3):
            try:
                out.extend(align(script, said))
            except ValueError:
                out.extend(script)
            continue
        for j, (text, s, e) in enumerate(said):
            shown = script[matched[j]].text if j in matched else text
            out.append(Word(shown, round(s, 3), round(max(e, s + 0.08), 3), i))
    return out


@lru_cache(maxsize=1)
def _whisper():
    from faster_whisper import WhisperModel

    from tools.hf_guard import check_repo

    return WhisperModel(check_repo(WHISPER_MODEL), device="cpu", compute_type="int8")


def _load_16k(audio_path: str):
    """Read a WAV as mono float32 at 16 kHz (avoids faster-whisper's PyAV decoder)."""
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(audio_path, dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if sr != 16_000:
        n = int(len(audio) * 16_000 / sr)
        audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
    return audio


def whisper_words(audio_path: str) -> list[tuple[str, float, float]]:
    # No initial_prompt: Whisper treats it as text *already spoken* and skips matching audio.
    # Spelling comes from the script during alignment instead.
    segments, _ = _whisper().transcribe(_load_16k(audio_path), language="en", word_timestamps=True,
                                        vad_filter=False, beam_size=1)
    return [(w.word.strip(), w.start, w.end) for seg in segments for w in (seg.words or [])]


def align(script: list[Word], heard: list[tuple[str, float, float]]) -> list[Word]:
    """Copy Whisper timings onto matching script words; interpolate the rest within their line."""
    a = [_norm(w.text) for w in script]
    b = [_norm(h[0]) for h in heard]
    timed: dict[int, tuple[float, float]] = {}
    for blk in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_matching_blocks():
        for k in range(blk.size):
            timed[blk.a + k] = (heard[blk.b + k][1], heard[blk.b + k][2])
    if len(timed) < max(2, len(script) // 3):
        raise ValueError(f"Whisper matched only {len(timed)}/{len(script)} words")
    out = []
    for i, w in enumerate(script):
        if i in timed:
            s, e = timed[i]
            out.append(Word(w.text, round(s, 3), round(max(e, s + 0.08), 3), w.line))
        else:
            out.append(w)  # keep the proportional estimate for unmatched words
    # keep times monotonic
    for i in range(1, len(out)):
        if out[i].start < out[i - 1].start:
            out[i].start = out[i - 1].end
            out[i].end = max(out[i].end, out[i].start + 0.08)
    return out


def word_timings(lines: list[str], line_durations: list[float], audio_path: str | None) -> tuple[list[Word], str]:
    """Return (words, method) where method is 'whisper' or 'estimated'."""
    est = proportional_words(lines, line_durations)
    if not audio_path or not est:
        return est, "estimated"
    try:
        heard = whisper_words(audio_path)
        return align(est, heard), "whisper"
    except Exception as exc:  # noqa: BLE001 - captions must not stop the reel
        log.warning("Captions: Whisper unavailable, using estimated timings (%s)", str(exc)[:120])
        return est, "estimated"


def chunk_words(words: list[Word], max_words: int = 3, max_chars: int = 18) -> list[list[Word]]:
    """Group words into short caption chunks that never cross a line boundary."""
    chunks: list[list[Word]] = []
    cur: list[Word] = []
    for w in words:
        too_long = len(" ".join(x.text for x in cur + [w])) > max_chars
        if cur and (w.line != cur[-1].line or len(cur) >= max_words or too_long):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks
