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


# ---- list: filter, remove, add -------------------------------------------

def _answer(monkeypatch, yes: bool):
    """Answer every confirmation, returning the messages that were shown."""
    from PySide6.QtWidgets import QMessageBox

    shown = []
    button = QMessageBox.StandardButton.Yes if yes else QMessageBox.StandardButton.No
    monkeypatch.setattr(
        QMessageBox, "question", lambda parent, title, text, *a: shown.append(text) or button
    )
    return shown


def test_filter_hides_rows_that_do_not_match(qapp):
    window = _window(
        _clip("a.mp4", title="T", description="d", tags="k", category="Nature"),
        _clip("b.mp4"),
    )
    window.filter_combo.setCurrentText("Needs metadata")
    assert [window.list.item(i).isHidden() for i in range(2)] == [True, False]


def test_select_all_leaves_out_filtered_rows(qapp):
    window = _window(
        _clip("a.mp4", title="T", description="d", tags="k", category="Nature"),
        _clip("b.mp4"),
    )
    window.filter_combo.setCurrentText("Needs metadata")
    window.list.selectAll()
    assert window._selected_rows() == [1]


def test_remove_selected_takes_the_clip_off_the_list(qapp):
    first, second = _clip("a.mp4", title="A"), _clip("b.mp4", title="B")
    window = _window(first, second)
    window._remove_selected()
    assert window.items == [second]


def test_removing_the_shown_clip_does_not_change_the_next_one(qapp):
    second = _clip("b.mp4", title="B")
    window = _window(_clip("a.mp4", title="A"), second)
    window._remove_selected()
    assert second.title == "B"


def test_remove_selected_keeps_a_busy_clip(qapp):
    busy = _clip("a.mp4", running={"titles"})
    window = _window(busy)
    window._remove_selected()
    assert window.items == [busy]


# ---- export check ---------------------------------------------------------

def test_export_opens_the_first_problem_clip(qapp, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QDialog

    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    ready = dict(codec="h264", duration=9.0, description="d", tags="k", category="Nature")
    problem = _clip("b.mp4", **ready)
    window = _window(_clip("a.mp4", title="T", **ready), problem)
    window._export_csv()
    assert window._current() is problem


def test_export_is_not_written_while_problems_are_being_fixed(qapp, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QDialog

    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.DialogCode.Rejected)
    window = _window(_clip("a.mp4"))
    window.settings.export_path = str(tmp_path)
    window._export_csv()
    assert list(tmp_path.iterdir()) == []


def test_export_records_the_marketplace_on_each_clip(qapp, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    clip = _clip(
        "a.mp4", codec="h264", duration=9.0, description="d", title="T", tags="k",
        category="Nature",
    )
    window = _window(clip)
    window.settings.export_path = str(tmp_path)
    window._export_csv()
    assert list(window.library.lookup("a.mp4")["exported"]) == ["Envato"]


# ---- batch AI ------------------------------------------------------------

class FakeOpenRouter:
    """Stands in for the network client; counts the requests made."""

    requests: list[str] = []

    def __init__(self, *args, **kwargs):
        pass

    def _reply(self, step, text="text"):
        from stock_video_tool.core.openrouter import ChatResult

        self.requests.append(step)
        return ChatResult(text=text, cost=0.01, model="m")

    def describe(self, paths, model, prompt=None):
        return self._reply("description", "A calm stream.")

    def titles(self, description, model, prompt=None):
        return ["Forest Stream"], self._reply("titles")

    def tags(self, title, description, model, prompt=None):
        return ["forest", "stream"], self._reply("tags")

    def categorize(self, description, categories, model):
        return "Nature", self._reply("category")


def _batch_window(monkeypatch, *clips):
    from stock_video_tool.core.config import SectionConfig
    from stock_video_tool.ui import main_window

    FakeOpenRouter.requests = []
    monkeypatch.setattr(main_window.orc, "Client", FakeOpenRouter)
    window = _window(*clips)
    window.settings.keys.paid = "test-key"
    for step in ("description", "titles", "tags"):
        setattr(window.settings, step, SectionConfig(model="m", key_choice="paid"))
    window.list.selectAll()
    return window


def _run_until_idle(qapp, window):
    import time

    deadline = time.monotonic() + 10
    while window.batch.is_running and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.005)


def test_batch_fills_in_every_selected_clip(qapp, monkeypatch):
    _answer(monkeypatch, yes=True)
    thumbs = [Path("/cache/thumb0.png")]
    clips = [_clip(f"{n}.mp4", thumbnails=thumbs) for n in range(5)]
    window = _batch_window(monkeypatch, *clips)

    window._generate_selected()
    _run_until_idle(qapp, window)

    assert [(c.title, c.tags, c.category) for c in clips] == [
        ("Forest Stream", "forest, stream", "Nature"),
    ] * 5


def test_batch_sends_nothing_when_not_confirmed(qapp, monkeypatch):
    _answer(monkeypatch, yes=False)
    window = _batch_window(monkeypatch, _clip("a.mp4", description="d"))
    window._generate_selected()
    _run_until_idle(qapp, window)
    assert FakeOpenRouter.requests == []


def test_batch_keeps_a_title_the_user_wrote(qapp, monkeypatch):
    _answer(monkeypatch, yes=True)
    clip = _clip("a.mp4", description="d", title="Mine")
    window = _batch_window(monkeypatch, clip)
    window._generate_selected()
    _run_until_idle(qapp, window)
    assert clip.title == "Mine"


# ---- convert queue --------------------------------------------------------

def test_cancelled_clip_goes_back_in_the_queue(qapp):
    from stock_video_tool.core.models import ConvertStatus

    clip = _clip("a.mp4", codec="hevc", convert_status=ConvertStatus.CONVERTING)
    window = _window(clip)
    window._on_convert_cancelled(clip)
    assert clip.convert_status is ConvertStatus.QUEUED


def test_convert_progress_moves_the_bar(qapp):
    clip = _clip("a.mp4", codec="hevc")
    window = _window(clip)
    window._on_convert_progress(clip, 0.42)
    assert window.queue_progress.value() == 42
