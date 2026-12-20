"""AI clip inbox: AI video clips made outside the app (e.g. through the ElevenLabs
connection in a Claude chat, or the ElevenLabs web app) and dropped into a folder.

The app writes a job list per reel (``outputs/clip_jobs/<concept>.json``) with the
exact prompt and settings for every ``ai_video`` scene. Whoever makes a clip saves it
as ``assets/ai_clips/<job_id>.mp4``; the next render picks it up. The job id contains a
hash of the prompt, so a changed scene never reuses a clip made for an old prompt.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path

import config
from agents.schemas import Scene, Storyboard

CLIPS_DIR = config.ASSETS_DIR / "ai_clips"
JOBS_DIR = config.OUTPUTS_DIR / "clip_jobs"

NO_TEXT = ("No on-screen text, captions, letters, numbers, watermarks, logos or brand names. "
           "Plain clothes with no names, numbers, crests or emblems. No recognisable real people or celebrities.")
NEGATIVE = ("text, numbers, aspect-ratio labels, jersey names, crests, team emblems, captions, subtitles, watermark, logo, brand name, letters, "
            "distorted hands, extra fingers")


def full_prompt(prompt: str) -> str:
    """The prompt actually sent to the video model (shared with the ElevenLabs API path)."""
    return f"{prompt.strip()}\n\nVertical portrait framing for a phone screen. {NO_TEXT}"


def scene_prompt(scene: Scene) -> str:
    return (scene.video_prompt or scene.image_prompt).strip()


def job_id(concept_id: str, scene: Scene) -> str:
    digest = hashlib.sha256(scene_prompt(scene).encode()).hexdigest()[:8]
    return f"{concept_id}_s{scene.scene_no}_{digest}"


def clip_path(concept_id: str, scene: Scene) -> Path:
    return CLIPS_DIR / f"{job_id(concept_id, scene)}.mp4"


def find(concept_id: str, scene: Scene, avoid: set[str] | None = None) -> Path | None:
    """The dropped-in clip for this scene, if there is one (and it wasn't rejected)."""
    p = clip_path(concept_id, scene)
    if p.exists() and p.stat().st_size > 1000 and not (avoid and str(p) in avoid):
        return p
    return None


@dataclass
class ClipJob:
    job_id: str
    scene_no: int
    save_as: str
    prompt: str
    negative_prompt: str
    aspect_ratio: str
    duration_secs: int
    resolution: str
    generate_audio: bool
    status: str          # "ready" (clip present) | "missing"
    start_from: str = ""  # job id whose last frame this clip should start from (story continuity)


def jobs_for(concept_id: str, storyboard: Storyboard) -> list[ClipJob]:
    out: list[ClipJob] = []
    story = storyboard.style == "story"
    for s in storyboard.scenes:
        if s.visual_source != "ai_video" or not scene_prompt(s):
            continue
        p = clip_path(concept_id, s)
        prev = out[-1].job_id if (story and s.continues_previous and out) else ""
        out.append(ClipJob(job_id=job_id(concept_id, s), scene_no=s.scene_no, save_as=str(p),
                           prompt=full_prompt(scene_prompt(s)), negative_prompt=NEGATIVE, aspect_ratio="9:16",
                           duration_secs=s.clip_seconds or config.ELEVEN_CLIP_SECONDS,
                           resolution=config.ELEVEN_VIDEO_RESOLUTION, generate_audio=story,
                           status="ready" if find(concept_id, s) else "missing", start_from=prev))
    return out


def last_frame(video: Path, dest: Path | None = None) -> Path:
    """Save the last frame of ``video`` as a PNG (the start frame for the next story shot)."""
    import subprocess

    import imageio_ffmpeg

    dest = dest or video.with_suffix(".last.png")
    if not dest.exists():
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y", "-sseof", "-0.15", "-i",
                        str(video), "-frames:v", "1", str(dest)], check=True)
    return dest


def export_jobs(concept_id: str, storyboard: Storyboard) -> tuple[Path, list[ClipJob]]:
    """Write ``outputs/clip_jobs/<concept>.json`` and return it with the jobs."""
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    jobs = jobs_for(concept_id, storyboard)
    path = JOBS_DIR / f"{concept_id}.json"
    path.write_text(json.dumps({"concept_id": concept_id, "clips_dir": str(CLIPS_DIR),
                                "jobs": [asdict(j) for j in jobs]}, indent=2, ensure_ascii=False))
    return path, jobs


def add_clip(job: str, source: Path) -> Path:
    """Copy a finished MP4 into the inbox under its job id."""
    if not source.exists() or source.stat().st_size < 1000:
        raise FileNotFoundError(f"{source} is missing or empty")
    if source.suffix.lower() != ".mp4":
        raise ValueError("clips must be MP4 files")
    CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    dest = CLIPS_DIR / f"{job}.mp4"
    shutil.copyfile(source, dest)
    return dest
