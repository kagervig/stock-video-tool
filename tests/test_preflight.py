"""Tests for core.preflight — problems reported before an export."""

from __future__ import annotations

from pathlib import Path

from stock_video_tool.core import csv_export, preflight
from stock_video_tool.core.models import VideoItem


def _clip(name="a.mp4", **changes) -> VideoItem:
    """A clip that is ready for either marketplace, plus `changes`."""
    ready = dict(
        codec="h264", duration=10.0, description="d", title="Forest Stream",
        tags="forest, stream", category="Nature",
    )
    return VideoItem(path=Path("/videos") / name, **{**ready, **changes})


def _envato(*clips) -> list[str]:
    return [i.message for i in preflight.check_clips(list(clips), csv_export.ENVATO)]


def _shutterstock(*clips) -> list[str]:
    return [i.message for i in preflight.check_clips(list(clips), csv_export.SHUTTERSTOCK)]


def test_ready_clip_has_no_envato_problems():
    assert _envato(_clip()) == []


def test_ready_clip_has_no_shutterstock_problems():
    assert _shutterstock(_clip()) == []


def test_too_many_keywords_blocks_the_export():
    clip = _clip(tags=", ".join(f"k{n}" for n in range(52)))
    issues = preflight.check_clips([clip], csv_export.ENVATO)
    assert [(i.message, i.is_blocking) for i in issues] == [
        ("remove 2 keyword(s) (max 50)", True),
    ]


def test_missing_metadata_is_listed():
    assert _envato(_clip(title=None, tags=None)) == ["missing Title, Keywords"]


def test_missing_metadata_does_not_block_the_export():
    issues = preflight.check_clips([_clip(title=None)], csv_export.ENVATO)
    assert not issues[0].is_blocking


def test_envato_flags_an_unconverted_h265_clip():
    assert _envato(_clip(codec="hevc")) == ["still H265: run the convert queue first"]


def test_envato_accepts_a_converted_h265_clip():
    clip = _clip(codec="hevc", output_path=Path("/videos/converted/a.mov"))
    assert _envato(clip) == []


def test_shutterstock_accepts_h265():
    assert _shutterstock(_clip(codec="hevc")) == []


def test_envato_flags_audio_that_was_not_stripped():
    assert _envato(_clip(has_audio=True)) == [
        "still has audio: run the convert queue first",
    ]


def test_envato_flags_a_clip_that_is_too_short():
    assert _envato(_clip(duration=3.2)) == ["only 3.2s long (Envato needs 5s)"]


def test_envato_flags_an_unsupported_container():
    assert _envato(_clip("a.mkv")) == [".mkv file (Envato takes .mov or .mp4)"]


def test_envato_flags_a_clip_that_was_not_analyzed():
    assert _envato(_clip(codec=None)) == [
        "not analyzed, so the video itself can't be checked",
    ]


def test_shutterstock_flags_a_category_it_does_not_have():
    assert _shutterstock(_clip(category="Time Lapse")) == ["missing Category"]


def test_shutterstock_flags_forbidden_title_characters():
    assert _shutterstock(_clip(title="Rock & Roll")) == [
        "title has characters Shutterstock rejects: &",
    ]


def test_clips_exported_under_the_same_name_are_flagged():
    first, second = _clip(), VideoItem(**{**vars(_clip()), "path": Path("/other/a.mp4")})
    assert _envato(first, second) == ["2 clips would be exported as a.mp4"] * 2
