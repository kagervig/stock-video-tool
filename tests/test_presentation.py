"""Tests for core.presentation — pure display-string logic."""

from __future__ import annotations
from pathlib import Path
from stock_video_tool.core import presentation
from stock_video_tool.core.models import ConvertStatus, QueueOp, VideoItem
from stock_video_tool.core.presentation import TagCount

import pytest


# ---- is_video -----------------------------------------------------------

def test_is_video_true_for_known_suffix():
    assert presentation.is_video(Path("/videos/clip.mp4")) is True


def test_is_video_false_for_non_video():
    assert presentation.is_video(Path("/videos/notes.txt")) is False


def test_is_video_is_case_insensitive():
    assert presentation.is_video(Path("/videos/CLIP.MOV")) is True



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

def _clip(**fields) -> VideoItem:
    """An analyzed H264 clip with nothing left to mark, plus `fields`."""
    return VideoItem(path=Path("/videos/a.mp4"), **{"codec": "h264", **fields})


def test_row_label_shows_analyzing_before_probe():
    assert presentation._row_label(_clip(codec=None)) == "a.mp4  [analyzing…]"


def test_row_label_marks_description_title_tags():
    item = _clip(description="d", title="t", tags="k")
    assert presentation._row_label(item) == "a.mp4  [D T K]"


def test_row_label_shows_running_steps():
    item = _clip(running={"titles", "description"})
    assert presentation._row_label(item) == "a.mp4  [⋯ description/titles]"


def test_row_label_marks_h265():
    item = _clip(codec="hevc", has_audio=True)
    assert presentation._row_label(item) == "a.mp4  [H265]"


def test_row_label_marks_audio_when_not_h265():
    assert presentation._row_label(_clip(has_audio=True)) == "a.mp4  [audio]"


@pytest.mark.parametrize("status, glyph", [
    (ConvertStatus.QUEUED, "⏳"),
    (ConvertStatus.CONVERTING, "⚙ processing"),
    (ConvertStatus.DONE, "✓"),
    (ConvertStatus.FAILED, "✗ failed"),
])
def test_row_label_shows_convert_status_glyph(status, glyph):
    assert presentation._row_label(_clip(convert_status=status)) == f"a.mp4  [{glyph}]"


def test_row_label_plain_name_when_no_marks():
    assert presentation._row_label(_clip()) == "a.mp4"


# ---- queue_summary ------------------------------------------------------

def test_queue_summary_empty_when_nothing_queued():
    finished = _clip(queue_op=QueueOp.CONVERT, convert_status=ConvertStatus.DONE)
    assert presentation.queue_summary([finished]) == "Empty"


def test_queue_summary_counts_converts_and_strips():
    operations = [QueueOp.CONVERT, QueueOp.CONVERT, QueueOp.STRIP_AUDIO]
    items = [_clip(queue_op=op, convert_status=ConvertStatus.QUEUED) for op in operations]
    assert presentation.queue_summary(items) == "2 convert, 1 strip audio"


# ---- tag_count_display --------------------------------------------------

def _keywords(count: int) -> str:
    return ", ".join(f"keyword{n}" for n in range(count))


def test_tag_count_gray_below_target():
    assert presentation.tag_count_display(_keywords(44)) == TagCount("44 / 45", "gray")


def test_tag_count_green_at_target():
    assert presentation.tag_count_display(_keywords(45)) == TagCount("45 / 45", "#2e7d32")


def test_tag_count_amber_past_target_within_limit():
    assert presentation.tag_count_display(_keywords(50)) == TagCount("50 / 45", "#f9a825")


def test_tag_count_red_and_remove_n_over_limit():
    assert presentation.tag_count_display(_keywords(52)) == TagCount(
        "52 / 45 — remove 2 (max 50)", "#c62828"
    )


# ---- export tracking & list filter ----------------------------------------

def test_export_summary_lists_each_marketplace_and_date():
    item = _clip(exported={"Shutterstock": "2026-02-01", "Envato": "2026-01-31"})
    assert presentation.export_summary(item) == (
        "Exported: Envato 2026-01-31, Shutterstock 2026-02-01"
    )


def test_export_summary_empty_when_never_exported():
    assert presentation.export_summary(_clip()) == ""


def test_needs_metadata_filter_matches_an_incomplete_clip():
    item = _clip(title="T")
    assert presentation.matches_filter(item, presentation.FILTER_NEEDS_METADATA, "Envato")


def test_needs_processing_filter_hides_a_converted_clip():
    item = _clip(codec="hevc", output_path=Path("/videos/converted/a.mov"))
    assert not presentation.matches_filter(
        item, presentation.FILTER_NEEDS_PROCESSING, "Envato"
    )


def test_not_exported_filter_is_per_marketplace():
    item = _clip(exported={"Envato": "2026-01-31"})
    assert presentation.matches_filter(
        item, presentation.FILTER_NOT_EXPORTED, "Shutterstock"
    )
