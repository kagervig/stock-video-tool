"""ffprobe/ffmpeg wrappers: probe stats, thumbnails, convert, strip audio.

Command builders are kept as pure functions so they can be tested without
running ffmpeg. The runner functions execute them and raise FfmpegError with
context on failure.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .models import THUMBNAIL_POSITIONS

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"

# Matches the reference to-mov script: near-lossless, muted, faststart .mov.
CONVERT_CRF = "18"
CONVERT_PRESET = "medium"


class FfmpegError(RuntimeError):
    """Raised when ffprobe/ffmpeg fails or returns unusable output."""


class FfmpegCancelled(FfmpegError):
    """Raised when a run is stopped on request rather than failing."""


@dataclass
class Monitor:
    """Lets a caller follow and stop one long ffmpeg run."""

    duration: float | None
    on_progress: Callable[[float], None]  # fraction complete, 0 to 1
    cancelled: threading.Event


@dataclass
class ProbeResult:
    codec: str
    duration: float | None
    width: int
    height: int
    has_audio: bool


# --- command builders (pure) ----------------------------------------------

def build_probe_command(src: Path) -> list[str]:
    return [
        FFPROBE, "-v", "error",
        "-print_format", "json",
        "-show_format", "-show_streams",
        str(src),
    ]


def build_thumbnail_command(src: Path, timestamp: float, out: Path) -> list[str]:
    # -ss before -i: fast input seek to the frame we want.
    return [
        FFMPEG, "-y",
        "-ss", f"{timestamp:.3f}",
        "-i", str(src),
        "-frames:v", "1",
        "-vf", "scale=-2:720",
        "-q:v", "2",
        str(out),
    ]


def build_convert_command(src: Path, out: Path) -> list[str]:
    return [
        FFMPEG, "-y",
        "-i", str(src),
        "-c:v", "libx264", "-preset", CONVERT_PRESET, "-crf", CONVERT_CRF,
        "-pix_fmt", "yuv420p",
        "-an",
        "-movflags", "+faststart",
        str(out),
    ]


def build_strip_audio_command(src: Path, out: Path) -> list[str]:
    # Lossless: copy the video stream untouched, drop audio.
    return [
        FFMPEG, "-y",
        "-i", str(src),
        "-c:v", "copy",
        "-an",
        "-movflags", "+faststart",
        str(out),
    ]


# --- parsing (pure) -------------------------------------------------------

def parse_probe(data: dict) -> ProbeResult:
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise FfmpegError("no video stream found")

    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    duration = _first_duration(data.get("format", {}).get("duration"),
                               video.get("duration"))

    return ProbeResult(
        codec=video.get("codec_name", ""),
        duration=duration,
        width=int(video.get("width", 0)),
        height=int(video.get("height", 0)),
        has_audio=has_audio,
    )


def parse_progress(line: str, duration: float | None) -> float | None:
    """The fraction complete from one line of `-progress` output, if it has one."""
    name, _, value = line.strip().partition("=")
    if name != "out_time_us" or not duration or not value.isdigit():
        return None
    return min(int(value) / 1_000_000 / duration, 1.0)


def _first_duration(*candidates: str | None) -> float | None:
    for value in candidates:
        if value:
            try:
                return float(value)
            except ValueError:
                continue
    return None


# --- runners --------------------------------------------------------------

def probe(src: Path) -> ProbeResult:
    result = _run(build_probe_command(src))
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise FfmpegError(f"could not parse ffprobe output for {src}") from exc
    return parse_probe(data)


def thumbnail_paths(
    src: Path, out_dir: Path,
    positions: tuple[float, ...] = THUMBNAIL_POSITIONS,
) -> list[Path]:
    """The paths generate_thumbnails would produce (for cache reuse checks)."""
    return [out_dir / f"{src.stem}_thumb{i}.png" for i in range(len(positions))]


def generate_thumbnails(
    src: Path, duration: float, out_dir: Path,
    positions: tuple[float, ...] = THUMBNAIL_POSITIONS,
) -> list[Path]:
    """Grab one 720p frame at each fraction of the clip duration."""
    out_dir.mkdir(parents=True, exist_ok=True)
    outs = thumbnail_paths(src, out_dir, positions)
    for fraction, out in zip(positions, outs):
        timestamp = duration * fraction
        _run_atomic(out, lambda tmp, t=timestamp: build_thumbnail_command(src, t, tmp))
    return outs


def convert_to_h264(src: Path, out: Path, monitor: Monitor | None = None) -> None:
    _run_atomic(out, lambda tmp: build_convert_command(src, tmp), monitor)


def strip_audio(src: Path, out: Path, monitor: Monitor | None = None) -> None:
    _run_atomic(out, lambda tmp: build_strip_audio_command(src, tmp), monitor)


def _run_atomic(out: Path, build, monitor: Monitor | None = None) -> None:
    """Write to a temp file (same extension so ffmpeg picks the format), then
    atomically move it into place, so a killed/failed run leaves no partial
    output behind."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(f".{out.stem}.part{out.suffix}")
    try:
        if monitor:
            _run_monitored(build(tmp), monitor)
        else:
            _run(build(tmp))
        os.replace(tmp, out)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# Child processes currently running, so shutdown can terminate them instead of
# leaving orphans.
_active: set[subprocess.Popen] = set()
_active_lock = threading.Lock()


def terminate_all() -> None:
    """Terminate any running ffmpeg/ffprobe children (called on app shutdown)."""
    with _active_lock:
        procs = list(_active)
    for proc in procs:
        proc.terminate()
    for proc in procs:
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()


@contextmanager
def _spawn(cmd: list[str], stderr) -> Iterator[subprocess.Popen]:
    """Start a child that terminate_all can reach for as long as it runs."""
    try:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=stderr, text=True)
    except FileNotFoundError as exc:
        raise FfmpegError(f"{cmd[0]} not found on PATH") from exc
    with _active_lock:
        _active.add(proc)
    try:
        yield proc
    finally:
        with _active_lock:
            _active.discard(proc)


def _run(cmd: list[str]) -> subprocess.CompletedProcess[str]:
    with _spawn(cmd, subprocess.PIPE) as proc:
        stdout, stderr = proc.communicate()
    _check_exit(cmd, proc.returncode, stderr)
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def _run_monitored(cmd: list[str], monitor: Monitor) -> None:
    cmd = [cmd[0], "-progress", "pipe:1", "-nostats", *cmd[1:]]
    # stderr goes to a file: an unread pipe would fill up and stall ffmpeg.
    with tempfile.TemporaryFile("w+", errors="replace") as errors:
        with _spawn(cmd, errors) as proc, proc.stdout:
            for line in proc.stdout:
                if monitor.cancelled.is_set():
                    # Not terminate(): ffmpeg would spend seconds finishing a
                    # file that is about to be deleted.
                    proc.kill()
                    break
                fraction = parse_progress(line, monitor.duration)
                if fraction is not None:
                    monitor.on_progress(fraction)
            proc.wait()
        if monitor.cancelled.is_set() and proc.returncode != 0:
            raise FfmpegCancelled("cancelled")
        errors.seek(0)
        _check_exit(cmd, proc.returncode, errors.read())


def _check_exit(cmd: list[str], returncode: int, stderr: str | None) -> None:
    if returncode != 0:
        tail = (stderr or "").strip().splitlines()[-3:]
        raise FfmpegError(f"{cmd[0]} failed ({returncode}): {' '.join(tail)}")
