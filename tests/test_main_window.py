"""Offscreen tests for MainWindow behaviour that isn't covered by the pure
core tests. Run with the offscreen platform so no display is needed:

    QT_QPA_PLATFORM=offscreen pytest tests/test_main_window.py
"""

from __future__ import annotations

from pathlib import Path


def test_navigating_to_untitled_clip_does_not_inherit_previous_title(qapp):
    """A clip whose title is pure line-edit text (no candidates) must not leak
    into the next clip's title field when switching rows."""
    from stock_video_tool.core.models import VideoItem
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    titled = VideoItem(path=Path("/videos/a.mp4"))
    titled.title = "Sunset Beach"  # title with no candidates -> line-edit text only
    untitled = VideoItem(path=Path("/videos/b.mp4"))
    window.items = [titled, untitled]
    window._rebuild_list()

    window.list.setCurrentRow(0)
    window.list.setCurrentRow(1)

    assert window.title_combo.currentText() == ""


def test_generated_titles_apply_to_a_clip_that_is_not_on_screen(qapp, monkeypatch):
    """A titles result that arrives after the user switched clips must still set
    the originating clip's title, not just stash the candidate list."""
    from stock_video_tool.core.models import VideoItem
    from stock_video_tool.core.openrouter import ChatResult
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    monkeypatch.setattr(window.stats, "record", lambda *a, **k: None)
    generating = VideoItem(path=Path("/videos/a.mp4"))
    other = VideoItem(path=Path("/videos/b.mp4"))
    window.items = [generating, other]
    window._rebuild_list()
    window.list.setCurrentRow(1)  # the user has navigated to a different clip

    window._apply_titles(
        generating, (["First", "Second"], ChatResult(text="", cost=0.0, model="m"))
    )

    assert generating.title == "First"


def test_duplicate_filename_rows_are_painted_red(qapp):
    """Two loaded clips sharing a filename are highlighted red in the list."""
    from PySide6.QtGui import QColor

    from stock_video_tool.core.models import VideoItem
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    window.items = [VideoItem(path=Path("/a/clip.mp4")), VideoItem(path=Path("/b/clip.mp4"))]
    window._rebuild_list()

    assert window.list.item(0).foreground().color() == QColor("#c62828")


def test_unique_filename_rows_are_not_painted_red(qapp):
    from PySide6.QtGui import QColor

    from stock_video_tool.core.models import VideoItem
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    window.items = [VideoItem(path=Path("/a/one.mp4")), VideoItem(path=Path("/b/two.mp4"))]
    window._rebuild_list()

    assert window.list.item(0).foreground().color() != QColor("#c62828")


def test_title_with_forbidden_chars_is_flagged_in_shutterstock_mode(qapp):
    """A title containing a Shutterstock-forbidden char highlights the title box."""
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    window.marketplace = "Shutterstock"
    window.title_combo.setCurrentText("Rock & Roll")

    assert window.title_combo.styleSheet() != ""


def test_title_with_forbidden_chars_is_not_flagged_in_envato_mode(qapp):
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    window.marketplace = "Envato"
    window.title_combo.setCurrentText("Rock & Roll")

    assert window.title_combo.styleSheet() == ""


def test_queue_selected_queues_every_selected_processable_clip(qapp):
    """Selecting multiple clips and clicking once queues all that need work."""
    from stock_video_tool.core.models import ConvertStatus, VideoItem
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    a = VideoItem(path=Path("/v/a.mp4"))
    a.has_audio = True  # -> planned_op STRIP_AUDIO
    b = VideoItem(path=Path("/v/b.mp4"))
    b.has_audio = True
    window.items = [a, b]
    window._rebuild_list()
    window.list.selectAll()

    window._queue_selected()

    assert [a.convert_status, b.convert_status] == [
        ConvertStatus.QUEUED, ConvertStatus.QUEUED,
    ]


def test_queue_selected_skips_clips_that_need_no_processing(qapp):
    from stock_video_tool.core.models import ConvertStatus, VideoItem
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    clean = VideoItem(path=Path("/v/clean.mp4"))  # no audio, not H265 -> no op
    window.items = [clean]
    window._rebuild_list()
    window.list.selectAll()

    window._queue_selected()

    assert clean.convert_status == ConvertStatus.NONE


# ---- metadata is never lost ----------------------------------------------

def _window(*items, marketplace="Envato"):
    """A MainWindow loaded with `items`, showing the first."""
    from stock_video_tool.ui.main_window import MainWindow

    window = MainWindow()
    window.marketplace_combo.setCurrentText(marketplace)
    window.items = list(items)
    window._rebuild_list()
    window.list.setCurrentRow(0)
    return window


def _clip(name, **fields):
    from stock_video_tool.core.models import VideoItem

    return VideoItem(path=Path("/videos") / name, **fields)


def test_import_csv_updates_the_clip_on_screen(qapp, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from stock_video_tool.core import csv_export

    source = tmp_path / "import.csv"
    csv_export.write_csv([_clip("a.mp4", title="Imported")], source)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(source), ""))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    shown = _clip("a.mp4", title="Old")
    window = _window(shown)

    window._import_csv()

    assert shown.title == "Imported"


def test_saving_settings_keeps_the_shown_clips_category(qapp, monkeypatch):
    from stock_video_tool.ui import main_window

    class AcceptedDialog:
        def __init__(self, *args):
            pass

        def exec(self):
            return True

    monkeypatch.setattr(main_window, "SettingsDialog", AcceptedDialog)
    shown = _clip("a.mp4", title="T", category="Nature")
    window = _window(shown, _clip("b.mp4"))

    window._open_settings()
    window.list.setCurrentRow(1)

    assert shown.category == "Nature"


def test_browsing_in_shutterstock_mode_keeps_an_unmapped_category(qapp):
    shown = _clip("a.mp4", title="T", category="Time Lapse")
    window = _window(shown, _clip("b.mp4"), marketplace="Shutterstock")

    window.list.setCurrentRow(1)

    assert shown.category == "Time Lapse"


def test_window_reports_a_damaged_library(qapp):
    from stock_video_tool.core.library import LIBRARY_PATH

    LIBRARY_PATH.parent.mkdir(parents=True)
    LIBRARY_PATH.write_text("{ damaged")

    assert "damaged" in _window().statusBar().currentMessage()


# ---- processed files are recognized after a restart ----------------------

def _probe_result(codec="hevc", has_audio=False, duration=10.0):
    from stock_video_tool.core.ffmpeg import ProbeResult

    return ProbeResult(
        codec=codec, duration=duration, width=3840, height=2160, has_audio=has_audio
    )


def test_probed_clip_picks_up_its_existing_converted_file(qapp, tmp_path):
    from stock_video_tool.core.models import VideoItem

    clip = VideoItem(path=tmp_path / "clip.mp4")
    clip.path.write_bytes(b"source")
    (tmp_path / "converted").mkdir()
    (tmp_path / "converted" / "clip.mov").write_bytes(b"output")
    window = _window(clip)

    window._on_probe_finished(clip, _probe_result(), [])

    assert clip.export_filename == "clip.mov"


def test_queue_selected_skips_already_processed_clips(qapp):
    from stock_video_tool.core.models import ConvertStatus

    clip = _clip("a.mp4", codec="hevc", convert_status=ConvertStatus.DONE)
    window = _window(clip)
    window.list.selectAll()

    window._queue_selected()

    assert clip.convert_status is ConvertStatus.DONE
