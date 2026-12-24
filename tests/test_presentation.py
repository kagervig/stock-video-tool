"""Tests for core.presentation — pure display-string logic.

Scaffold: each test names a behaviour to cover during the refactor. Remove the
skip marker and fill in Arrange/Act/Assert as you implement each function. Build
VideoItem instances directly (see tests/test_queue.py for the pattern) — no Qt,
no filesystem needed except where a real file size matters.
"""

from __future__ import annotations
from pathlib import Path
from stock_video_tool.core import presentation
from stock_video_tool.core.models import VideoItem

import pytest


# ---- is_video -----------------------------------------------------------

def test_is_video_true_for_known_suffix():
    assert presentation.is_video(Path("/videos/clip.mp4")) is True


def test_is_video_false_for_non_video():
    assert presentation.is_video(Path("/videos/notes.txt")) is False


def test_is_video_is_case_insensitive():
    assert presentation.is_video(Path("/videos/CLIP.MOV")) is True

def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_SUFFIXES


# ---- split_new_paths ----------------------------------------------------

def test_split_new_paths_drops_non_video_files():
    new, duplicates = presentation.split_new_paths(["/v/clip.mp4", "/v/notes.txt"], set())
    assert ([p.name for p in new], duplicates) == (["clip.mp4"], [])


def test_split_new_paths_flags_paths_matching_an_existing_filename():
    new, duplicates = presentation.split_new_paths(["/b/clip.mp4"], {"clip.mp4"})
    assert ([p.name for p in new], [p.name for p in duplicates]) == ([], ["clip.mp4"])


def test_split_new_paths_flags_repeats_within_the_same_batch():
    new, duplicates = presentation.split_new_paths(["/a/clip.mp4", "/b/clip.mp4"], set())
    assert ([p.name for p in new], [p.name for p in duplicates]) == (
        ["clip.mp4"], ["clip.mp4"],
    )


# ---- duplicate_filenames ------------------------------------------------

def test_duplicate_filenames_empty_when_all_unique():
    items = [VideoItem(path=Path("/a/one.mp4")), VideoItem(path=Path("/b/two.mp4"))]
    assert presentation.duplicate_filenames(items) == set()


def test_duplicate_filenames_lists_names_shared_by_more_than_one_clip():
    items = [VideoItem(path=Path("/a/clip.mp4")), VideoItem(path=Path("/b/clip.mp4"))]
    assert presentation.duplicate_filenames(items) == {"clip.mp4"}


# ---- row_label ----------------------------------------------------------

def test_row_label_shows_analyzing_before_probe():
    """codec is None -> "<name>  [analyzing…]"."""
    raise NotImplementedError


def test_row_label_marks_description_title_tags():
    """description/title/tags set -> D / T / K marks."""
    raise NotImplementedError


def test_row_label_shows_running_steps():
    """item.running -> "⋯ <sorted steps>" mark."""
    raise NotImplementedError


def test_row_label_marks_h265():
    raise NotImplementedError


def test_row_label_marks_audio_when_not_h265():
    raise NotImplementedError


def test_row_label_shows_convert_status_glyph():
    """QUEUED/CONVERTING/DONE/FAILED each render their glyph."""
    raise NotImplementedError


def test_row_label_plain_name_when_no_marks():
    raise NotImplementedError


# ---- queue_summary ------------------------------------------------------

def test_queue_summary_empty_when_nothing_queued():
    raise NotImplementedError


def test_queue_summary_counts_converts_and_strips():
    raise NotImplementedError


# ---- tag_count_display --------------------------------------------------

def test_tag_count_gray_below_target():
    raise NotImplementedError


def test_tag_count_green_at_target():
    raise NotImplementedError


def test_tag_count_amber_past_target_within_limit():
    raise NotImplementedError


def test_tag_count_red_and_remove_n_over_limit():
    raise NotImplementedError


# ---- export tracking & list filter ----------------------------------------

def _filter_clip(**fields) -> VideoItem:
    return VideoItem(path=Path("/videos/a.mp4"), **fields)


def test_export_summary_lists_each_marketplace_and_date():
    item = _filter_clip(exported={"Shutterstock": "2026-02-01", "Envato": "2026-01-31"})
    assert presentation.export_summary(item) == (
        "Exported: Envato 2026-01-31, Shutterstock 2026-02-01"
    )


def test_export_summary_empty_when_never_exported():
    assert presentation.export_summary(_filter_clip()) == ""


def test_needs_metadata_filter_matches_an_incomplete_clip():
    item = _filter_clip(title="T")
    assert presentation.matches_filter(item, presentation.FILTER_NEEDS_METADATA, "Envato")


def test_needs_processing_filter_hides_a_converted_clip():
    item = _filter_clip(codec="hevc", output_path=Path("/videos/converted/a.mov"))
    assert not presentation.matches_filter(
        item, presentation.FILTER_NEEDS_PROCESSING, "Envato"
    )


def test_not_exported_filter_is_per_marketplace():
    item = _filter_clip(exported={"Envato": "2026-01-31"})
    assert presentation.matches_filter(
        item, presentation.FILTER_NOT_EXPORTED, "Shutterstock"
    )
