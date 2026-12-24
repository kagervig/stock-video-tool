"""Tests for the convert/strip-audio queue processing."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from stock_video_tool import workers
from stock_video_tool.core import ffmpeg
from stock_video_tool.core.models import QueueOp, VideoItem
from tests.conftest import requires_ffmpeg


def test_output_path_for_convert_is_mov():
    item = VideoItem(path=Path("/videos/clip.mp4"))
    item.queue_op = QueueOp.CONVERT
    out = workers.output_path_for(item)
    assert out == Path("/videos/converted/clip.mov")


def test_output_path_for_strip_keeps_original_extension():
    item = VideoItem(path=Path("/videos/clip.mkv"))
    item.queue_op = QueueOp.STRIP_AUDIO
    out = workers.output_path_for(item)
    assert out == Path("/videos/converted/clip.mkv")


def test_process_item_without_op_raises():
    item = VideoItem(path=Path("/videos/clip.mp4"))  # queue_op defaults to NONE
    with pytest.raises(ValueError):
        workers.process_item(item)


@requires_ffmpeg
def test_process_item_converts_hevc_to_h264_muted(hevc_no_audio, tmp_path):
    src = tmp_path / "clip.mp4"
    src.write_bytes(hevc_no_audio.read_bytes())
    item = VideoItem(path=src)
    item.queue_op = QueueOp.CONVERT
    out = workers.process_item(item)
    assert out.exists()
    result = ffmpeg.probe(out)
    assert result.codec == "h264"
    assert result.has_audio is False


@requires_ffmpeg
def test_process_item_strips_audio_from_h264(h264_with_audio, tmp_path):
    src = tmp_path / "clip.mp4"
    src.write_bytes(h264_with_audio.read_bytes())
    item = VideoItem(path=src)
    item.queue_op = QueueOp.STRIP_AUDIO
    out = workers.process_item(item)
    assert out.exists()
    assert ffmpeg.probe(out).has_audio is False


def test_output_path_avoids_a_sibling_clip_with_the_same_stem(tmp_path):
    for name in ("clip.mp4", "clip.mov"):
        (tmp_path / name).touch()
    item = VideoItem(path=tmp_path / "clip.mp4", queue_op=QueueOp.CONVERT)
    assert workers.output_path_for(item) == tmp_path / "converted" / "clip_mp4.mov"


def _hevc_clip_with_output(folder: Path) -> VideoItem:
    source = folder / "clip.mp4"
    source.touch()
    output = folder / "converted" / "clip.mov"
    output.parent.mkdir()
    output.touch()
    return VideoItem(path=source, codec="hevc")


def test_existing_output_finds_a_previous_conversion(tmp_path):
    item = _hevc_clip_with_output(tmp_path)
    assert workers.existing_output(item) == tmp_path / "converted" / "clip.mov"


def test_existing_output_ignores_one_older_than_the_source(tmp_path):
    item = _hevc_clip_with_output(tmp_path)
    os.utime(tmp_path / "converted" / "clip.mov", (0, 0))
    assert workers.existing_output(item) is None


def test_existing_output_none_when_clip_needs_no_processing(tmp_path):
    item = _hevc_clip_with_output(tmp_path)
    item.codec = "h264"
    assert workers.existing_output(item) is None


@requires_ffmpeg
def test_cancelled_queue_does_not_start_the_remaining_clips(h264_with_audio, tmp_path):
    items = []
    for name in ("a.mp4", "b.mp4"):
        source = tmp_path / name
        source.write_bytes(h264_with_audio.read_bytes())
        items.append(VideoItem(path=source, queue_op=QueueOp.STRIP_AUDIO))
    worker = workers.QueueWorker(items)
    worker.signals.item_done.connect(lambda *_: worker.cancel())

    worker.run()

    assert not (tmp_path / "converted" / "b.mp4").exists()
