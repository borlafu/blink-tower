"""Pulls still frames out of a clip with ffmpeg."""

from __future__ import annotations

import asyncio
import tempfile
from dataclasses import dataclass
from pathlib import Path

VISION_WIDTH = 960
FACE_FRAMES_PER_SECOND = 2
MAX_FACE_FRAMES = 60
TIMEOUT_SECONDS = 90


class FrameError(RuntimeError):
    """The clip could not be decoded."""


@dataclass(frozen=True)
class ClipFrames:
    scene: list[bytes]  # A few downscaled frames spread over the whole clip.
    faces: list[bytes]  # Many full-size frames; these never leave the machine.


async def _run(*args: str) -> bytes:
    try:
        proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError as exc:
        raise FrameError(f"{args[0]} not found on PATH; install ffmpeg.") from exc
    try:
        out, err = await asyncio.wait_for(proc.communicate(), TIMEOUT_SECONDS)
    except asyncio.TimeoutError as exc:
        raise FrameError("Decoding the clip took too long.") from exc
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    if proc.returncode != 0:
        detail = err.decode(errors="replace").strip().splitlines()
        raise FrameError(f"Could not decode the clip: {detail[-1] if detail else ''}")
    return out


async def _duration(clip: Path) -> float:
    out = await _run(
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(clip),
    )
    try:
        seconds = float(out.decode().strip())
    except ValueError as exc:
        raise FrameError("The clip has no readable duration.") from exc
    if not seconds > 0:
        raise FrameError("The clip is empty.")
    return seconds


async def _extract(clip: Path, filters: str, limit: int) -> list[bytes]:
    with tempfile.TemporaryDirectory(prefix="blink-tower-") as tmp:
        await _run(
            "ffmpeg", "-v", "error", "-i", str(clip), "-an", "-vf", filters,
            "-frames:v", str(limit), "-q:v", "3", str(Path(tmp) / "%04d.jpg"),
        )
        return [path.read_bytes() for path in sorted(Path(tmp).glob("*.jpg"))]


async def extract_frames(clip: Path, scene_count: int, with_faces: bool) -> ClipFrames:
    clip = clip.resolve()
    duration = await _duration(clip)
    scene = await _extract(
        clip,
        f"fps={scene_count / duration:.6f},scale='min({VISION_WIDTH},iw)':-2",
        scene_count,
    )
    if not scene:
        raise FrameError("The clip has no video frames.")
    faces: list[bytes] = []
    if with_faces:
        rate = min(FACE_FRAMES_PER_SECOND, MAX_FACE_FRAMES / duration)
        faces = await _extract(clip, f"fps={rate:.6f}", MAX_FACE_FRAMES)
    return ClipFrames(scene=scene, faces=faces)
