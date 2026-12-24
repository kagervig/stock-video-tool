"""Background workers so ffmpeg work never blocks the UI thread."""

from __future__ import annotations

import hashlib
import os
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal

from .core import ffmpeg
from .core.models import QueueOp, VideoItem
from .core.presentation import is_video

CACHE_DIR = Path.home() / "Library" / "Caches" / "StockVideoTool"


def cache_dir_for(path: Path) -> Path:
    """A stable per-file cache dir keyed on path + size + mtime."""
    try:
        stat = path.stat()
        key = f"{path}:{stat.st_size}:{int(stat.st_mtime)}"
    except OSError:
        key = str(path)
    digest = hashlib.sha1(key.encode()).hexdigest()[:16]
    return CACHE_DIR / digest


def output_path_for(item: VideoItem) -> Path:
    """Where a processed clip is written (convert -> .mov, strip -> same ext)."""
    return _output_path(item.path, item.queue_op)


def existing_output(item: VideoItem) -> Path | None:
    """The clip's processed file from an earlier session, if still up to date."""
    if item.planned_op is QueueOp.NONE:
        return None
    out = _output_path(item.path, item.planned_op)
    try:
        is_current = out.stat().st_mtime >= item.path.stat().st_mtime
    except OSError:
        return None
    return out if is_current else None


def _output_path(source: Path, op: QueueOp) -> Path:
    out_dir = source.parent / "converted"
    if op is not QueueOp.CONVERT:
        return out_dir / source.name
    if source.suffix.lower() != ".mov" and _has_same_stem_sibling(source):
        # clip.mp4 beside clip.mov would otherwise share converted/clip.mov.
        return out_dir / f"{source.stem}_{source.suffix[1:]}.mov"
    return out_dir / f"{source.stem}.mov"


def _has_same_stem_sibling(source: Path) -> bool:
    if not source.parent.is_dir():
        return False
    return any(
        path.name != source.name
        and path.stem.lower() == source.stem.lower()
        and is_video(path)
        for path in source.parent.iterdir()
    )


def process_item(item: VideoItem, monitor: ffmpeg.Monitor | None = None) -> Path:
    """Run the queued operation for one clip and return the output path."""
    out = output_path_for(item)
    if item.queue_op is QueueOp.CONVERT:
        ffmpeg.convert_to_h264(item.path, out, monitor)
    elif item.queue_op is QueueOp.STRIP_AUDIO:
        ffmpeg.strip_audio(item.path, out, monitor)
    else:
        raise ValueError(f"no queue operation set for {item.filename}")
    return out


class QueueSignals(QObject):
    item_started = Signal(object)        # item
    item_done = Signal(object, object)   # item, output path
    item_failed = Signal(object, str)    # item, error message
    item_progress = Signal(object, float)  # item, fraction complete
    item_cancelled = Signal(object)      # item
    finished = Signal()                  # whole queue processed


class QueueWorker(QRunnable):
    """Process the convert/strip queue sequentially on one background thread."""

    def __init__(self, items: list[VideoItem]) -> None:
        super().__init__()
        self.items = items
        self.signals = QueueSignals()
        self._cancelled = threading.Event()

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled.is_set()

    def cancel(self) -> None:
        """Stop the running conversion and leave the remaining clips alone."""
        self._cancelled.set()

    def run(self) -> None:
        for item in self.items:
            if self._cancelled.is_set():
                break
            self.signals.item_started.emit(item)
            try:
                out = process_item(item, self._monitor(item))
                self.signals.item_done.emit(item, out)
            except ffmpeg.FfmpegCancelled:
                self.signals.item_cancelled.emit(item)
            except Exception as exc:  # surfaced per-item, queue continues
                self.signals.item_failed.emit(item, str(exc))
        self.signals.finished.emit()

    def _monitor(self, item: VideoItem) -> ffmpeg.Monitor:
        return ffmpeg.Monitor(
            duration=item.duration,
            on_progress=lambda done: self.signals.item_progress.emit(item, done),
            cancelled=self._cancelled,
        )


class CallSignals(QObject):
    finished = Signal(object, object)  # item, return value
    failed = Signal(object, str)       # item, error message


class CallWorker(QRunnable):
    """Run an arbitrary callable off the UI thread (e.g. an OpenRouter call)."""

    def __init__(self, item: VideoItem, fn) -> None:
        super().__init__()
        self.item = item
        self.fn = fn
        self.signals = CallSignals()

    def run(self) -> None:
        try:
            self.signals.finished.emit(self.item, self.fn())
        except Exception as exc:  # surfaced to the user, not swallowed
            self.signals.failed.emit(self.item, str(exc))


class ProbeSignals(QObject):
    finished = Signal(object, object, object)  # item, ProbeResult, list[Path]
    failed = Signal(object, str)               # item, error message


class ProbeWorker(QRunnable):
    """Probe a clip for stats and generate its 4 thumbnails."""

    def __init__(self, item: VideoItem) -> None:
        super().__init__()
        self.item = item
        self.signals = ProbeSignals()

    def run(self) -> None:
        path = self.item.path
        if not path.exists():
            self.signals.failed.emit(
                self.item,
                "File not found — if it's on an external drive, make sure the "
                "volume is still mounted.",
            )
            return
        if not os.access(path, os.R_OK):
            self.signals.failed.emit(
                self.item,
                "Permission denied reading this file. On an external volume, "
                "grant the app access (System Settings → Privacy & Security → "
                "Files and Folders / Full Disk Access) and re-add the file.",
            )
            return
        try:
            result = ffmpeg.probe(path)
            out_dir = cache_dir_for(path)
            expected = ffmpeg.thumbnail_paths(self.item.path, out_dir)
            if all(p.exists() for p in expected):
                thumbs = expected
            else:
                thumbs = ffmpeg.generate_thumbnails(
                    self.item.path, result.duration or 0.0, out_dir
                )
            self.signals.finished.emit(self.item, result, thumbs)
        except Exception as exc:  # surfaced to the user, not swallowed
            message = str(exc)
            if "permission denied" in message.lower():
                message = (
                    "Permission denied reading this file. On an external volume, "
                    "grant the app access in System Settings → Privacy & Security "
                    "→ Full Disk Access, then re-add the file."
                )
            self.signals.failed.emit(self.item, message)
