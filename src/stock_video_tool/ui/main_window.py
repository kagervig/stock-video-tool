"""Main window: drop list, detail panel, and convert queue.

Owns the loaded clips and connects the widgets to the core modules. ffmpeg and
OpenRouter work runs on background workers so the window never blocks.
"""

from __future__ import annotations

import threading
from datetime import date, datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, Signal
from PySide6.QtGui import QBrush, QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core import csv_export
from ..core import csv_import
from ..core import ffmpeg
from ..core import preflight
from ..core import presentation
from ..core import library as lib
from ..core import openrouter as orc
from ..core.batch import (
    BatchResult,
    BatchRunner,
    confirmation_text,
    estimate_cost,
    plan_batch,
)
from ..core.config import Settings
from ..core.library import Library
from ..core.stats import Stats
from ..core.models import CATEGORIES, ConvertStatus, QueueOp, Stage, VideoItem
from ..workers import CallWorker, ProbeWorker, QueueWorker, existing_output
from .import_dialog import ReverseMappingDialog
from .preflight_dialog import PreflightDialog
from .settings_dialog import SettingsDialog
from .widgets import DropList, TagsEdit

DESCRIBE_LABEL = "Get video subject description (AI vision)"
TITLES_LABEL = "Approve description → generate titles"
TAGS_LABEL = "Approve title → generate 45 tags + category"
BATCH_LABEL = "Generate AI"
MAX_FAILURES_LISTED = 15


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Stock Video Tool")
        self.resize(1100, 720)

        self.settings = Settings.load()
        self.marketplace = (
            self.settings.marketplace
            if self.settings.marketplace in csv_export.FORMATS
            else "Envato"
        )
        self.library = Library()
        self.stats = Stats()
        self.items: list[VideoItem] = []
        self._shown_item: VideoItem | None = None  # item backing the editors
        self._loading = False  # True while editors are populated programmatically
        self.clipboard: dict | None = None  # title/description/tags/category
        self.session_cost = 0.0  # accumulated usage.cost across all requests
        self.pool = QThreadPool()
        self._workers: set = set()  # keep workers alive until they finish
        self._queue_running = False
        self._queue_worker: QueueWorker | None = None
        self._probing: set[VideoItem] = set()
        self._closing = threading.Event()  # ends rate-limit waits on quit
        self.batch = BatchRunner(
            self._start_batch_step, self._on_batch_progress, self._on_batch_finished
        )
        self._rate_buttons: dict[str, tuple[QPushButton, QPushButton]] = {}
        # Filenames shared by more than one loaded clip, shown in red in the list.
        self._duplicate_names: set[str] = set()

        self._build_toolbar()

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.addWidget(self._build_left())
        splitter.addWidget(self._build_detail())
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([340, 760])
        self.setCentralWidget(splitter)

        self._inflight = 0
        self._busy = QProgressBar()
        self._busy.setRange(0, 0)  # indeterminate (animated) spinner
        self._busy.setMaximumWidth(120)
        self._busy.setVisible(False)
        self.statusBar().addPermanentWidget(self._busy)

        self._show_detail(None)
        self.statusBar().showMessage("Drop video files to begin")
        if self.library.damaged_backup:
            self.statusBar().showMessage(
                "Your saved metadata file was damaged and couldn't be loaded. "
                f"It was kept as {self.library.damaged_backup}"
            )

    def _begin_busy(self) -> None:
        self._inflight += 1
        self._busy.setVisible(True)

    def _end_busy(self) -> None:
        self._inflight = max(0, self._inflight - 1)
        if self._inflight == 0:
            self._busy.setVisible(False)

    # ---- layout builders -------------------------------------------------

    def _build_toolbar(self) -> None:
        tb = self.addToolBar("Main")
        tb.setMovable(False)

        def action(text: str, handler) -> None:
            btn = QPushButton(text)
            btn.clicked.connect(handler)
            tb.addWidget(btn)

        action("Settings", self._open_settings)
        tb.addSeparator()
        action("Copy metadata", self._copy_meta)
        action("Paste to selected", self._paste_meta)
        tb.addSeparator()
        tb.addWidget(QLabel("Marketplace:"))
        self.marketplace_combo = QComboBox()
        self.marketplace_combo.addItems(csv_export.FORMATS)
        self.marketplace_combo.setCurrentText(self.marketplace)
        self.marketplace_combo.currentTextChanged.connect(self._on_marketplace_changed)
        tb.addWidget(self.marketplace_combo)
        tb.addSeparator()
        action("Export CSV", self._export_csv)
        action("Import CSV", self._import_csv)
        action("Convert CSV", self._convert_csv)

        spacer = QWidget()
        spacer.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
        )
        tb.addWidget(spacer)
        self.cost_label = QLabel()
        self._refresh_cost()
        tb.addWidget(self.cost_label)

    def _refresh_cost(self) -> None:
        self.cost_label.setText(f"  Session token cost: ${self.session_cost:.4f}  ")

    def _charge(self, section: str, cost: float) -> None:
        """Record the cost of one request and report which key was used."""
        self.session_cost += cost
        self._refresh_cost()
        key_choice = getattr(self.settings, section).key_choice
        self.statusBar().showMessage(
            f"{section} via {key_choice} key — cost ${cost:.4f} "
            f"(session ${self.session_cost:.4f})"
        )

    def _build_left(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(8, 8, 8, 8)

        header_row = QHBoxLayout()
        header_row.addWidget(QLabel("Videos"))
        self.filter_combo = QComboBox()
        self.filter_combo.addItems(presentation.FILTERS)
        self.filter_combo.currentTextChanged.connect(self._apply_filter)
        header_row.addWidget(self.filter_combo, 1)
        self.add_files_btn = QPushButton("Add files…")
        self.add_files_btn.clicked.connect(self._choose_files)
        header_row.addWidget(self.add_files_btn)
        layout.addLayout(header_row)

        actions_row = QHBoxLayout()
        self.batch_btn = QPushButton(BATCH_LABEL)
        self.batch_btn.setToolTip(
            "Fill in the missing description, title, and keywords of every selected clip"
        )
        self.batch_btn.clicked.connect(self._generate_selected)
        actions_row.addWidget(self.batch_btn)
        self.queue_selected_btn = QPushButton("Queue selected")
        self.queue_selected_btn.setToolTip(
            "Add every selected clip that needs processing to the convert queue"
        )
        self.queue_selected_btn.clicked.connect(self._queue_selected)
        actions_row.addWidget(self.queue_selected_btn)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.setToolTip("Take the selected clips off the list")
        self.remove_btn.clicked.connect(self._remove_selected)
        actions_row.addWidget(self.remove_btn)
        self.clear_files_btn = QPushButton("Clear files")
        self.clear_files_btn.clicked.connect(self._clear_files)
        actions_row.addWidget(self.clear_files_btn)
        layout.addLayout(actions_row)
        self.list = DropList(self._add_paths)
        self.list.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.list.currentRowChanged.connect(self._on_row_changed)
        layout.addWidget(self.list, 1)

        self.queue_box = QGroupBox("Processing queue (convert / strip audio)")
        qlayout = QVBoxLayout(self.queue_box)
        self.queue_label = QLabel("Empty")
        self.queue_label.setStyleSheet("color: gray;")
        qlayout.addWidget(self.queue_label)
        self.queue_progress = QProgressBar()
        self.queue_progress.setRange(0, 100)
        self.queue_progress.setVisible(False)
        qlayout.addWidget(self.queue_progress)
        queue_btn_row = QHBoxLayout()
        self.run_queue_btn = QPushButton("Run queue")
        self.run_queue_btn.clicked.connect(self._run_queue)
        self.clear_queue_btn = QPushButton("Clear queue")
        self.clear_queue_btn.clicked.connect(self._clear_queue)
        queue_btn_row.addWidget(self.run_queue_btn)
        queue_btn_row.addWidget(self.clear_queue_btn)
        self.cancel_queue_btn = QPushButton("Cancel")
        self.cancel_queue_btn.setToolTip(
            "Stop converting. Unfinished clips stay in the queue."
        )
        self.cancel_queue_btn.clicked.connect(self._cancel_queue)
        self.cancel_queue_btn.setVisible(False)
        queue_btn_row.addWidget(self.cancel_queue_btn)
        qlayout.addLayout(queue_btn_row)
        layout.addWidget(self.queue_box)

        return panel

    def _build_detail(self) -> QWidget:
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)

        self.title_header = QLabel("No video selected")
        self.title_header.setStyleSheet("font-size: 16px; font-weight: bold;")
        layout.addWidget(self.title_header)

        self.stats_label = QLabel("")
        self.stats_label.setStyleSheet("color: gray;")
        layout.addWidget(self.stats_label)

        # thumbnails row
        self.thumbs_row = QHBoxLayout()
        thumbs_frame = QFrame()
        thumbs_frame.setLayout(self.thumbs_row)
        layout.addWidget(thumbs_frame)

        # description
        self.describe_btn = QPushButton(DESCRIBE_LABEL)
        self.describe_btn.clicked.connect(self._describe)
        layout.addWidget(self.describe_btn)
        desc_header = QHBoxLayout()
        desc_header.addWidget(QLabel("Description"))
        desc_header.addStretch(1)
        for btn in self._rating_buttons("description"):
            desc_header.addWidget(btn)
        layout.addLayout(desc_header)
        self.desc_edit = QPlainTextEdit()
        self.desc_edit.setPlaceholderText("Generated description appears here — editable")
        self.desc_edit.setFixedHeight(90)
        self.desc_edit.textChanged.connect(self._on_editor_changed)
        layout.addWidget(self.desc_edit)

        # titles
        self.titles_btn = QPushButton(TITLES_LABEL)
        self.titles_btn.clicked.connect(self._gen_titles)
        layout.addWidget(self.titles_btn)
        title_row = QHBoxLayout()
        self.title_combo = QComboBox()
        self.title_combo.setEditable(True)
        self.title_combo.currentTextChanged.connect(self._on_editor_changed)
        self.title_combo.currentTextChanged.connect(self._validate_title)
        self.more_titles_btn = QPushButton("More")
        self.more_titles_btn.clicked.connect(self._gen_titles)
        title_row.addWidget(QLabel("Title"))
        title_row.addWidget(self.title_combo, 1)
        title_row.addWidget(self.more_titles_btn)
        for btn in self._rating_buttons("titles"):
            title_row.addWidget(btn)
        layout.addLayout(title_row)

        # tags
        self.tags_btn = QPushButton(TAGS_LABEL)
        self.tags_btn.clicked.connect(self._gen_tags)
        layout.addWidget(self.tags_btn)
        tags_label_row = QHBoxLayout()
        tags_label_row.addWidget(QLabel("Keywords (comma-separated)"))
        tags_label_row.addStretch(1)
        self.tags_count_label = QLabel()
        tags_label_row.addWidget(self.tags_count_label)
        for btn in self._rating_buttons("tags"):
            tags_label_row.addWidget(btn)
        layout.addLayout(tags_label_row)
        self.tags_edit = TagsEdit()
        self.tags_edit.setPlaceholderText("Generated tags appear here — editable")
        self.tags_edit.setFixedHeight(70)
        self.tags_edit.textChanged.connect(self._on_editor_changed)
        self.tags_edit.editingFinished.connect(self._check_tag_limit)
        layout.addWidget(self.tags_edit)
        self._update_tag_count()

        cat_row = QHBoxLayout()
        self.category_label = QLabel()
        self.category_combo = QComboBox()
        self.category_combo.currentTextChanged.connect(self._on_editor_changed)
        self._populate_category_combo()
        cat_row.addWidget(self.category_label)
        cat_row.addWidget(self.category_combo, 1)
        layout.addLayout(cat_row)

        self.convert_btn = QPushButton("Add to convert queue")
        self.convert_btn.clicked.connect(self._add_to_queue)
        layout.addWidget(self.convert_btn)

        layout.addStretch(1)
        return panel

    # ---- marketplace / category translation ------------------------------

    def _populate_category_combo(self) -> None:
        """Load the active marketplace's category list into the dropdown."""
        categories = (
            CATEGORIES if self.marketplace == "Envato"
            else csv_export.SHUTTERSTOCK_CATEGORIES
        )
        self.category_label.setText(f"Category ({self.marketplace})")
        self.category_combo.blockSignals(True)
        self.category_combo.clear()
        self.category_combo.addItem("")
        self.category_combo.addItems(categories)
        self.category_combo.blockSignals(False)

    def _category_to_display(self, envato: str | None) -> str:
        """The dropdown text for a canonical Envato category in the active marketplace."""
        if self.marketplace == "Envato":
            return envato or ""
        return csv_export.ENVATO_TO_SHUTTERSTOCK_CATEGORY.get(envato or "", "")

    def _category_from_combo(self) -> str | None:
        """The canonical Envato category for the current dropdown selection."""
        text = self.category_combo.currentText().strip()
        if self.marketplace == "Envato":
            return text or None
        current = self._shown_item.category if self._shown_item else None
        return csv_import.envato_for_shutterstock_choice(text, current) or None

    def _on_marketplace_changed(self, name: str) -> None:
        self._flush(self._shown_item)
        self.marketplace = name
        self.settings.marketplace = name
        self.settings.save()
        self._populate_category_combo()
        self._show_detail(self._current())
        self._apply_filter()

    def _validate_title(self) -> None:
        """Flag a title that Shutterstock would reject (forbidden characters)."""
        bad = []
        if self.marketplace == "Shutterstock":
            bad = csv_export.forbidden_shutterstock_chars(self.title_combo.currentText())
        if bad:
            self.title_combo.setStyleSheet(
                "QComboBox { border: 1px solid #c62828; color: #c62828; }"
            )
            self.title_combo.setToolTip(
                "Shutterstock does not allow these characters in the title: "
                + " ".join(bad)
            )
        else:
            self.title_combo.setStyleSheet("")
            self.title_combo.setToolTip("")

    # ---- data flow -------------------------------------------------------

    def _choose_files(self) -> None:
        patterns = " ".join(f"*{suffix}" for suffix in sorted(presentation.VIDEO_SUFFIXES))
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add videos", "", f"Videos ({patterns})"
        )
        if paths:
            self._add_paths(paths)

    def _add_paths(self, paths: list[str]) -> None:
        existing = {item.filename for item in self.items}
        # Non-video files are dropped by split_new_paths.
        ##TO DO add popup error saying unsupported filetype
        new_paths, duplicates = presentation.split_new_paths(paths, existing)
        to_add = new_paths
        if duplicates and self._confirm_keep_duplicates(duplicates):
            to_add = new_paths + duplicates
        added = 0
        for path in to_add:
            item = VideoItem(path=path)
            stored = self.library.lookup(item.filename)
            if stored:
                lib.apply_fields(item, stored)
            self.items.append(item)
            self._probe(item)  # always regenerate thumbnails + re-probe stats
            added += 1
        if added:
            self._rebuild_list()
            self.statusBar().showMessage(f"Added {added} video(s) — analyzing…")
        elif duplicates:
            self.statusBar().showMessage("No files added")

    def _confirm_keep_duplicates(self, duplicates: list[Path]) -> bool:
        """Ask whether to keep duplicate-named files; True to add them anyway."""
        listing = "\n".join(f"  • {path.name}" for path in duplicates)
        reply = QMessageBox.question(
            self, "Possible duplicates",
            "These files look like duplicates:\n\n" + listing
            + "\n\nConfirm you want to keep them in the queue.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _rebuild_list(self) -> None:
        """Sort items alphabetically by filename and rebuild the list rows,
        keeping self.items and the list widget index-aligned."""
        keep = self._shown_item
        self.items.sort(key=lambda item: item.filename.lower())
        self._duplicate_names = presentation.duplicate_filenames(self.items)
        self.list.blockSignals(True)
        self.list.clear()
        for item in self.items:
            row = QListWidgetItem(presentation._row_label(item), self.list)
            self._apply_row_color(row, item)
        self.list.blockSignals(False)
        if keep in self.items:
            self.list.setCurrentRow(self.items.index(keep))
        elif self.items:
            self.list.setCurrentRow(0)
        self._apply_filter()

    def _apply_filter(self) -> None:
        """Hide the rows the filter leaves out. Runs when the filter or list
        changes, not on every edit, so a clip can't vanish while being typed in."""
        name = self.filter_combo.currentText()
        for idx, item in enumerate(self.items):
            is_match = presentation.matches_filter(item, name, self.marketplace)
            self.list.setRowHidden(idx, not is_match)
        visible = [i for i in range(len(self.items)) if not self.list.isRowHidden(i)]
        if visible and self.list.currentRow() not in visible:
            self.list.setCurrentRow(visible[0])

    def _selected_rows(self) -> list[int]:
        """Selected rows in list order, leaving out any the filter hides."""
        return sorted(
            index.row() for index in self.list.selectedIndexes()
            if not self.list.isRowHidden(index.row())
        )

    def _open_clip(self, item: VideoItem) -> None:
        """Show one clip, lifting the filter if it hides that clip."""
        idx = self.items.index(item)
        if self.list.isRowHidden(idx):
            self.filter_combo.setCurrentText(presentation.FILTER_ALL)
        self.list.setCurrentRow(idx)

    def _is_busy(self, item: VideoItem) -> bool:
        """True while a background task still refers to the clip."""
        in_queue_run = self._queue_running and item.convert_status in (
            ConvertStatus.QUEUED, ConvertStatus.CONVERTING,
        )
        return bool(
            item in self._probing or item.running or self.batch.owns(item) or in_queue_run
        )

    def _remove_selected(self) -> None:
        selected = [self.items[row] for row in self._selected_rows()]
        if not selected:
            self.statusBar().showMessage("Select one or more videos to remove")
            return
        removable = {item for item in selected if not self._is_busy(item)}
        self._flush(self._shown_item)
        if self._shown_item in removable:
            self._shown_item = None  # its editors must not be saved onto another clip
        self.items = [item for item in self.items if item not in removable]
        self._rebuild_list()
        if not self.items:
            self._show_detail(None)
        self._update_queue_label()
        message = f"Removed {len(removable)} video(s); saved metadata is kept"
        if len(removable) < len(selected):
            message += f". {len(selected) - len(removable)} still in use were left"
        self.statusBar().showMessage(message)

    def _probe(self, item: VideoItem) -> None:
        """Kick off ffprobe + thumbnail generation on a background thread."""
        worker = ProbeWorker(item)
        worker.signals.finished.connect(self._on_probe_finished)
        worker.signals.failed.connect(self._on_probe_failed)
        self._track(worker)
        self._begin_busy()
        self._probing.add(item)
        self.pool.start(worker)

    def _track(self, worker) -> None:
        """Retain a worker until it signals, so its signals aren't GC'd."""
        self._workers.add(worker)
        worker.signals.finished.connect(lambda *_: self._workers.discard(worker))
        worker.signals.failed.connect(lambda *_: self._workers.discard(worker))

    def _on_probe_finished(self, item, result, thumbs) -> None:
        self._end_busy()
        self._probing.discard(item)
        item.codec = result.codec
        item.duration = result.duration
        item.width = result.width
        item.height = result.height
        item.has_audio = result.has_audio
        item.thumbnails = list(thumbs)
        item.stage = Stage.THUMBS_READY
        output = existing_output(item)
        if output:
            item.output_path = output
            item.convert_status = ConvertStatus.DONE
        idx = self.items.index(item)
        self._refresh_row(idx)
        if self._current() is item:
            self._show_detail(item)

    def _on_probe_failed(self, item, message) -> None:
        self._end_busy()
        self._probing.discard(item)
        idx = self.items.index(item)
        self.list.item(idx).setText(f"{item.filename}  [probe failed]")
        self.statusBar().showMessage(f"{item.filename}: {message}")

    def _refresh_row(self, idx: int) -> None:
        row = self.list.item(idx)
        row.setText(presentation._row_label(self.items[idx]))
        self._apply_row_color(row, self.items[idx])

    def _apply_row_color(self, row: QListWidgetItem, item: VideoItem) -> None:
        """Paint a row red when its filename is shared by more than one clip."""
        if item.filename in self._duplicate_names:
            row.setForeground(QColor("#c62828"))
        else:
            row.setForeground(QBrush())  # reset to the list's default colour

    def _current(self) -> VideoItem | None:
        idx = self.list.currentRow()
        return self.items[idx] if 0 <= idx < len(self.items) else None

    def _on_row_changed(self, idx: int) -> None:
        self._flush(self._shown_item)
        item = self._current()
        self._show_detail(item)
        self._shown_item = item

    def _flush(self, item: VideoItem | None) -> None:
        """Commit the editor contents of the shown item and persist them."""
        if item is None or item is not self._shown_item:
            return
        item.description = self.desc_edit.toPlainText().strip() or None
        item.title = self.title_combo.currentText().strip() or None
        item.tags = self.tags_edit.toPlainText().strip() or None
        item.category = self._category_from_combo()
        fields = lib.item_fields(item)
        if lib.has_data(fields):
            self.library.record(item.filename, fields)
            self._refresh_row(self.items.index(item))

    def closeEvent(self, event) -> None:
        if self._inflight > 0 or self._queue_running:
            reply = QMessageBox.question(
                self, "Work in progress",
                "Conversions or AI requests are still running. Quit anyway?\n"
                "In-progress work will be cancelled.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._flush(self._shown_item)
        self._closing.set()
        self.batch.cancel()
        if self._queue_worker:
            self._queue_worker.cancel()
        self.pool.clear()           # drop queued-but-not-started work
        ffmpeg.terminate_all()      # kill running ffmpeg/ffprobe children
        self.pool.waitForDone(3000)  # bounded wait so close stays prompt
        super().closeEvent(event)

    def _show_detail(self, item: VideoItem | None) -> None:
        self._loading = True
        has = item is not None
        self.convert_btn.setEnabled(has)
        self._update_ai_buttons(item)

        # clear thumbnails row
        while self.thumbs_row.count():
            w = self.thumbs_row.takeAt(0).widget()
            if w:
                w.deleteLater()

        if not has:
            self.title_header.setText("No video selected")
            self.stats_label.setText("")
            self.desc_edit.clear()
            self.title_combo.clear()
            self.tags_edit.clear()
            self.category_combo.setCurrentIndex(0)
            self._update_tag_count()
            self._validate_title()
            self._loading = False
            return

        self.title_header.setText(item.filename)
        self._show_stats(item)

        self._render_thumbnails(item)

        self.desc_edit.setPlainText(item.description or "")
        self.title_combo.clear()
        self.title_combo.addItems(item.title_candidates)
        # Always set the text, even when empty: clearing an editable combo that
        # has no items leaves the previous line-edit text in place, which would
        # otherwise leak the prior clip's title onto an untitled one.
        self.title_combo.setCurrentText(item.title or "")
        self.tags_edit.setPlainText(item.tags or "")
        self.category_combo.setCurrentText(self._category_to_display(item.category))

        queued = item.convert_status == ConvertStatus.QUEUED
        op = item.planned_op
        self.convert_btn.setEnabled(op is not QueueOp.NONE and not queued)
        if queued:
            self.convert_btn.setText("Queued")
        elif op is QueueOp.CONVERT:
            self.convert_btn.setText("Add to queue — convert H265 → H264 (muted)")
        elif op is QueueOp.STRIP_AUDIO:
            self.convert_btn.setText("Add to queue — strip audio (lossless)")
        else:
            self.convert_btn.setText("No processing needed")

        self._update_tag_count()
        self._validate_title()
        self._loading = False

    def _show_stats(self, item: VideoItem) -> None:
        lines = [presentation.stats_summary(item), presentation.export_summary(item)]
        self.stats_label.setText("\n".join(line for line in lines if line))

    def _rating_buttons(self, query_type: str) -> tuple[QPushButton, QPushButton]:
        up = QPushButton("👍")
        down = QPushButton("👎")
        for btn in (up, down):
            btn.setFixedWidth(38)
        up.setToolTip(f"This model's {query_type} output was good")
        down.setToolTip(f"This model's {query_type} output was poor")
        up.clicked.connect(lambda: self._rate(query_type, True))
        down.clicked.connect(lambda: self._rate(query_type, False))
        self._rate_buttons[query_type] = (up, down)
        return up, down

    def _rate(self, query_type: str, good: bool) -> None:
        item = self._current()
        if not item:
            return
        model = item.models_used.get(query_type)
        if not model:
            self.statusBar().showMessage(
                f"Generate {query_type} first, then rate it"
            )
            return
        self.stats.record_rating(model, query_type, good)
        verdict = "👍 good" if good else "👎 poor"
        self.statusBar().showMessage(f"Rated {query_type} from {model}: {verdict}")

    def _update_rating_buttons(self, item: VideoItem | None) -> None:
        for query_type, (up, down) in self._rate_buttons.items():
            enabled = bool(item and item.models_used.get(query_type))
            up.setEnabled(enabled)
            down.setEnabled(enabled)

    def _update_ai_buttons(self, item: VideoItem | None) -> None:
        """Drive the AI buttons from the shown item's own running state, so each
        clip's progress is independent and switching clips never desyncs them."""
        running = item.running if item else set()
        # Locked while a batch works on the clip, so it can't overwrite typing.
        has = item is not None and not self.batch.is_active(item)
        for editor in (
            self.desc_edit, self.title_combo, self.tags_edit, self.category_combo,
        ):
            editor.setEnabled(has)
        for section, button, label in (
            ("description", self.describe_btn, DESCRIBE_LABEL),
            ("titles", self.titles_btn, TITLES_LABEL),
            ("tags", self.tags_btn, TAGS_LABEL),
        ):
            active = section in running
            button.setEnabled(has and not active)
            button.setText("Working…" if active else label)
        self.more_titles_btn.setEnabled(has and "titles" not in running)
        self._update_rating_buttons(item)

    def _render_thumbnails(self, item: VideoItem) -> None:
        labels = ("10%", "40%", "70%", "90%")
        for i, pct in enumerate(labels):
            thumb = QLabel()
            thumb.setFixedSize(150, 84)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pix = None
            if i < len(item.thumbnails):
                pix = QPixmap(str(item.thumbnails[i]))
            if pix and not pix.isNull():
                thumb.setPixmap(
                    pix.scaled(
                        150, 84,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )
            else:
                thumb.setText(pct if item.codec is None else "…")
                thumb.setStyleSheet(
                    "border: 1px solid #888; background: #222; color: #aaa;"
                )
            self.thumbs_row.addWidget(thumb)
        self.thumbs_row.addStretch(1)

    def _update_tag_count(self) -> None:
        display = presentation.tag_count_display(self.tags_edit.toPlainText())
        self.tags_count_label.setText(display.text)
        self.tags_count_label.setStyleSheet(f"color: {display.color}; font-size: 11px;")

    def _on_editor_changed(self) -> None:
        """Commit editor contents into the shown item as the user edits, so
        nothing is lost when the detail panel is later repopulated."""
        self._update_tag_count()
        if self._loading or self._shown_item is None:
            return
        item = self._shown_item
        item.description = self.desc_edit.toPlainText().strip() or None
        item.title = self.title_combo.currentText().strip() or None
        item.tags = self.tags_edit.toPlainText().strip() or None
        item.category = self._category_from_combo()
        self._refresh_row(self.items.index(item))

    def _check_tag_limit(self) -> None:
        """On finishing a keyword edit, warn if over the hard limit — without
        altering the user's keywords."""
        over = orc.tags_over_limit(len(orc.parse_tags(self.tags_edit.toPlainText())))
        if over:
            QMessageBox.warning(
                self, "Too many keywords",
                f"You have {over} keyword(s) over the limit of {orc.TAG_LIMIT}. "
                f"Please remove {over}.\n\nYour keywords have not been changed.",
            )

    # ---- pipeline actions (OpenRouter) -----------------------------------

    def _client_for(self, section: str) -> tuple[orc.Client, str] | tuple[None, None]:
        """Build a client for a section, or report what's missing in Settings."""
        cfg = getattr(self.settings, section)
        model = cfg.model.strip()
        if not model:
            self.statusBar().showMessage(f"Set a model for '{section}' in Settings")
            return None, None
        key = self.settings.keys.get(cfg.key_choice)
        if not key:
            self.statusBar().showMessage(
                f"Set the {cfg.key_choice} key in Settings (used by '{section}')"
            )
            return None, None
        return orc.Client(key, stop=self._closing), model

    def _run_ai(self, section, item, fn, apply_cb) -> None:
        item.running.add(section)
        self._begin_busy()
        self._refresh_row(self.items.index(item))
        if self._current() is item:
            self._update_ai_buttons(item)
        self.statusBar().showMessage(
            f"{section} for {item.filename}: contacting OpenRouter…"
        )
        worker = CallWorker(item, fn)
        worker.signals.finished.connect(
            lambda it, res: self._ai_done(section, apply_cb, it, res)
        )
        worker.signals.failed.connect(
            lambda it, msg: self._ai_fail(section, it, msg)
        )
        self._track(worker)
        self.pool.start(worker)

    def _ai_done(self, section, apply_cb, item, result) -> None:
        item.running.discard(section)
        self._end_busy()
        apply_cb(item, result)  # updates the item (and editors, if it's shown)
        self.batch.step_finished(section, item)
        self._refresh_row(self.items.index(item))
        if self._current() is item:
            self._update_ai_buttons(item)

    def _ai_fail(self, section, item, message) -> None:
        item.running.discard(section)
        self._end_busy()
        self.statusBar().showMessage(f"{item.filename}: {message}")
        self.batch.step_finished(section, item, error=message)
        self._refresh_row(self.items.index(item))
        if self._current() is item:
            self._update_ai_buttons(item)

    def _persist(self, item: VideoItem) -> None:
        self.library.record(item.filename, lib.item_fields(item))

    def _describe(self) -> None:
        item = self._current()
        if not item:
            return
        if not item.thumbnails:
            self.statusBar().showMessage("Thumbnails are not ready yet")
            return
        self._start_step("description", item)

    def _start_step(self, step: str, item: VideoItem) -> bool:
        """Send one AI step for a clip; False if Settings is missing something."""
        client, model = self._client_for(step)
        if client is None:
            return False
        prompt = getattr(self.settings, step).prompt or None
        title, description = item.title, item.description or ""
        thumbs = list(item.thumbnails)

        def tags_and_category():
            tags, r1 = client.tags(title, description, model, prompt=prompt)
            # Category is best-effort and user-editable; a bad answer shouldn't
            # discard the tags we already paid for, so fall back to blank.
            try:
                category, r2 = client.categorize(description, CATEGORIES, model)
            except orc.OpenRouterError:
                category, r2 = "", None
            return tags, category, r1, r2

        request, apply_cb = {
            "description": (
                lambda: client.describe(thumbs, model, prompt=prompt),
                self._apply_describe,
            ),
            "titles": (
                lambda: client.titles(description, model, prompt=prompt),
                self._apply_titles,
            ),
            "tags": (tags_and_category, self._apply_tags),
        }[step]
        self._run_ai(step, item, request, apply_cb)
        return True

    def _apply_describe(self, item, result) -> None:
        item.description = result.text
        item.stage = Stage.DESCRIBED
        if self._current() is item:
            self.desc_edit.setPlainText(item.description)
        self._refresh_row(self.items.index(item))
        self._persist(item)
        item.models_used["description"] = result.model
        self.stats.record(result.model, "description", result.cost, result.elapsed)
        self._charge("description", result.cost)

    def _gen_titles(self) -> None:
        item = self._current()
        if not item:
            return
        description = self.desc_edit.toPlainText().strip()
        if not description:
            self.statusBar().showMessage("Write or generate a description first")
            return
        item.description = description
        self._start_step("titles", item)

    def _apply_titles(self, item, result) -> None:
        titles, chat = result
        item.title_candidates = titles
        # Default to the first candidate on the item itself, so a result that
        # arrives after the user switched clips still lands on its title rather
        # than only stashing the candidate list.
        if titles:
            item.title = titles[0]
        item.stage = Stage.TITLED
        if self._current() is item:
            self.title_combo.clear()
            self.title_combo.addItems(titles)
            self.title_combo.setCurrentText(item.title or "")
        self._persist(item)
        item.models_used["titles"] = chat.model
        self.stats.record(chat.model, "titles", chat.cost, chat.elapsed)
        self._charge("titles", chat.cost)

    def _gen_tags(self) -> None:
        item = self._current()
        if not item:
            return
        title = self.title_combo.currentText().strip()
        description = self.desc_edit.toPlainText().strip()
        if not title:
            self.statusBar().showMessage("Choose or enter a title first")
            return
        item.title = title
        item.description = description or None
        self._start_step("tags", item)

    def _apply_tags(self, item, result) -> None:
        tags, category, r1, r2 = result
        tags = orc.filter_tags(tags, self.settings.excluded_keywords)
        item.tags = ", ".join(tags)
        item.category = category
        item.stage = Stage.TAGGED
        if self._current() is item:
            self.tags_edit.setPlainText(item.tags)
            self.category_combo.setCurrentText(self._category_to_display(category))
        self._refresh_row(self.items.index(item))
        self._persist(item)
        item.models_used["tags"] = r1.model
        self.stats.record(r1.model, "tags", r1.cost, r1.elapsed)
        total_cost = r1.cost
        if r2 is not None:
            item.models_used["category"] = r2.model
            self.stats.record(r2.model, "category", r2.cost, r2.elapsed)
            total_cost += r2.cost
        self._charge("tags", total_cost)

    # ---- batch AI --------------------------------------------------------

    def _generate_selected(self) -> None:
        """Fill in the missing AI fields of every selected clip, once confirmed."""
        if self.batch.is_running:
            self.batch.cancel()
            self.batch_btn.setEnabled(False)
            self.statusBar().showMessage("Stopping after the requests already sent…")
            return
        plan = plan_batch([self.items[row] for row in self._selected_rows()])
        if not plan.items:
            self.statusBar().showMessage(
                "Nothing to generate: select clips that are analyzed and missing metadata"
            )
            return
        if any(self._client_for(step)[0] is None for step in plan.step_counts()):
            return  # _client_for has said what Settings is missing
        estimate = estimate_cost(plan, self.settings, self.stats)
        reply = QMessageBox.question(
            self, "Generate AI metadata",
            confirmation_text(plan, estimate, self.settings),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self.batch_btn.setText(f"Cancel AI (0/{len(plan.items)})")
        self.batch.start(plan.items)

    def _start_batch_step(self, step: str, item: VideoItem) -> None:
        if not self._start_step(step, item):
            self.batch.step_finished(step, item, error=f"check '{step}' in Settings")

    def _on_batch_progress(self, result: BatchResult) -> None:
        finished = result.done + len(result.failures)
        self.batch_btn.setText(f"Cancel AI ({finished}/{result.total})")

    def _on_batch_finished(self, result: BatchResult) -> None:
        self.batch_btn.setText(BATCH_LABEL)
        self.batch_btn.setEnabled(True)
        self._apply_filter()
        outcome = "cancelled" if result.is_cancelled else "finished"
        summary = f"AI {outcome}: {result.done} of {result.total} clip(s) completed"
        self.statusBar().showMessage(summary)
        if not result.failures or self._closing.is_set():
            return
        self._open_clip(result.failures[0][0])
        listed = result.failures[:MAX_FAILURES_LISTED]
        lines = [f"  • {item.filename}: {message}" for item, message in listed]
        if len(result.failures) > len(listed):
            lines.append(f"  … and {len(result.failures) - len(listed)} more")
        QMessageBox.warning(
            self, "Some clips failed",
            f"{summary}. These failed:\n\n" + "\n".join(lines)
            + "\n\nSelect them and generate again to retry only what's missing.",
        )

    # ---- copy / paste meta ----------------------------------------------

    def _copy_meta(self) -> None:
        item = self._current()
        if not item:
            return
        self.clipboard = {
            "title": self.title_combo.currentText(),
            "description": self.desc_edit.toPlainText(),
            "tags": self.tags_edit.toPlainText(),
            "category": self._category_from_combo() or "",
        }
        self.statusBar().showMessage("Copied title, description, tags, category")

    def _paste_meta(self) -> None:
        if not self.clipboard:
            self.statusBar().showMessage("Nothing copied yet")
            return
        meta = self.clipboard
        for idx in self._selected_rows():
            item = self.items[idx]
            if self.batch.is_active(item):
                continue  # the running step would overwrite it
            item.title = meta["title"] or None
            item.description = meta["description"] or None
            item.tags = meta["tags"] or None
            item.category = meta["category"] or None
            self._persist(item)
            self._refresh_row(idx)
        self._show_detail(self._current())
        self.statusBar().showMessage("Pasted title, description, tags, category to selected")

    # ---- convert queue ---------------------------------------------------

    def _add_to_queue(self) -> None:
        item = self._current()
        if not item or item.planned_op is QueueOp.NONE:
            return
        item.queue_op = item.planned_op
        item.convert_status = ConvertStatus.QUEUED
        self._refresh_row(self.list.currentRow())
        self._show_detail(item)
        self._update_queue_label()

    def _queue_selected(self) -> None:
        """Queue every selected clip that needs processing, in one click."""
        rows = self._selected_rows()
        if not rows:
            self.statusBar().showMessage("Select one or more videos to queue")
            return
        queued = 0
        for row in rows:
            item = self.items[row]
            if item.planned_op is QueueOp.NONE:
                continue  # not H265 and no audio — nothing to process
            if item.convert_status in (ConvertStatus.QUEUED, ConvertStatus.DONE):
                continue  # already in the queue, or already processed
            item.queue_op = item.planned_op
            item.convert_status = ConvertStatus.QUEUED
            self._refresh_row(row)
            queued += 1
        self._update_queue_label()
        if self._current():
            self._show_detail(self._current())
        self.statusBar().showMessage(
            f"Queued {queued} video(s) for processing" if queued
            else "Nothing to queue — selected clips are queued, done, or need no processing"
        )

    def _clear_files(self) -> None:
        if self._inflight > 0 or self._queue_running:
            self.statusBar().showMessage(
                "Wait for current work to finish before clearing files"
            )
            return
        if not self.items:
            return
        reply = QMessageBox.question(
            self, "Clear files",
            "Remove all videos from the list? Saved titles, descriptions, and "
            "tags are kept and will reload if you add the files again.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        self._flush(self._shown_item)
        self.items.clear()
        self.list.clear()
        self._shown_item = None
        self._show_detail(None)
        self._update_queue_label()
        self.statusBar().showMessage("Cleared all files")

    def _clear_queue(self) -> None:
        if self._queue_running:
            return
        cleared = 0
        for idx, item in enumerate(self.items):
            if item.convert_status == ConvertStatus.QUEUED:
                item.convert_status = ConvertStatus.NONE
                item.queue_op = QueueOp.NONE
                self._refresh_row(idx)
                cleared += 1
        self._update_queue_label()
        if self._current():
            self._show_detail(self._current())
        self.statusBar().showMessage(
            f"Cleared {cleared} item(s) from the queue" if cleared
            else "Queue is already empty"
        )

    def _update_queue_label(self) -> None:
        self.queue_label.setText(presentation.queue_summary(self.items))

    def _run_queue(self) -> None:
        if self._queue_running:
            return
        queued = [i for i in self.items if i.convert_status == ConvertStatus.QUEUED]
        if not queued:
            self.statusBar().showMessage("Queue is empty")
            return
        self._queue_running = True
        self.run_queue_btn.setEnabled(False)
        self.clear_queue_btn.setEnabled(False)
        self.cancel_queue_btn.setVisible(True)
        self.queue_progress.setVisible(True)
        self._begin_busy()
        worker = QueueWorker(queued)
        worker.signals.item_started.connect(self._on_convert_started)
        worker.signals.item_done.connect(self._on_convert_done)
        worker.signals.item_failed.connect(self._on_convert_failed)
        worker.signals.item_progress.connect(self._on_convert_progress)
        worker.signals.item_cancelled.connect(self._on_convert_cancelled)
        worker.signals.finished.connect(self._on_queue_finished)
        self._queue_worker = worker  # retain reference until finished
        self.pool.start(worker)

    def _on_convert_started(self, item) -> None:
        item.convert_status = ConvertStatus.CONVERTING
        self._refresh_row(self.items.index(item))
        self.queue_progress.setValue(0)
        self._update_queue_label()
        self.statusBar().showMessage(f"Processing {item.filename}…")

    def _on_convert_progress(self, item, fraction: float) -> None:
        self.queue_progress.setValue(round(fraction * 100))
        self.queue_progress.setFormat(f"{item.filename}: %p%")

    def _cancel_queue(self) -> None:
        if self._queue_worker:
            self._queue_worker.cancel()
            self.cancel_queue_btn.setEnabled(False)

    def _on_convert_cancelled(self, item) -> None:
        item.convert_status = ConvertStatus.QUEUED
        self._refresh_row(self.items.index(item))

    def _on_convert_done(self, item, out) -> None:
        item.output_path = out
        item.convert_status = ConvertStatus.DONE
        self._refresh_row(self.items.index(item))
        if self._current() is item:
            self._show_detail(item)

    def _on_convert_failed(self, item, message) -> None:
        item.convert_status = ConvertStatus.FAILED
        self._refresh_row(self.items.index(item))
        self.statusBar().showMessage(f"{item.filename}: {message}")

    def _on_queue_finished(self) -> None:
        is_cancelled = self._queue_worker is not None and self._queue_worker.is_cancelled
        self._queue_running = False
        self._queue_worker = None
        self.cancel_queue_btn.setVisible(False)
        self.cancel_queue_btn.setEnabled(True)
        self.queue_progress.setVisible(False)
        self.run_queue_btn.setEnabled(True)
        self.clear_queue_btn.setEnabled(True)
        self._end_busy()
        self._update_queue_label()
        done = sum(1 for i in self.items if i.convert_status == ConvertStatus.DONE)
        self.statusBar().showMessage(
            "Queue cancelled — unfinished clips are still queued" if is_cancelled
            else f"Queue complete — {done} processed. Ready to export CSV."
        )

    # ---- settings / export ----------------------------------------------

    def _open_settings(self) -> None:
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec():
            self.settings = Settings.load()
            if self.settings.marketplace in csv_export.FORMATS:
                self.marketplace = self.settings.marketplace
                self.marketplace_combo.setCurrentText(self.marketplace)
                self._populate_category_combo()
                # Reselect the category, or the emptied dropdown would be saved.
                self._show_detail(self._current())
            self.statusBar().showMessage("Settings saved")

    def _export_csv(self) -> None:
        self._flush(self._shown_item)  # include the latest edits
        if not self.items:
            self.statusBar().showMessage("No videos to export")
            return
        fmt = csv_export.FORMATS[self.marketplace]
        issues = preflight.check_clips(self.items, fmt)
        if issues and not self._confirm_export_with(issues):
            return

        out = (
            Path(self.settings.export_path)
            / f"{fmt.filename_prefix}_{datetime.now():%Y%m%d_%H%M%S}.csv"
        )
        try:
            csv_export.write_csv(self.items, out, fmt)
        except OSError as exc:
            QMessageBox.critical(self, "Export failed", str(exc))
            return
        for item in self.items:
            item.exported[fmt.name] = date.today().isoformat()
        self.library.record_all(self.items)
        if self._shown_item:
            self._show_stats(self._shown_item)
        QMessageBox.information(
            self, "Export complete",
            f"Wrote {len(self.items)} row(s) to:\n{out}",
        )
        self.statusBar().showMessage(f"Exported CSV → {out}")

    def _confirm_export_with(self, issues: list[preflight.Issue]) -> bool:
        """Show the problems, opening each clip as it's selected."""
        dialog = PreflightDialog(issues, self.marketplace, self)
        dialog.clipChosen.connect(self._open_clip)
        return dialog.exec() == PreflightDialog.DialogCode.Accepted

    def _reverse_gaps(self, fmt, rows):
        """Resolve the fields a Shutterstock CSV can't carry into Envato terms.

        Returns (category_choices, title_policy); an Envato source needs no
        prompt and gets the defaults. Returns None if the user cancels.
        """
        if fmt is not csv_export.SHUTTERSTOCK:
            return {}, csv_import.TitlePolicy.LEAVE_BLANK
        ambiguous = csv_import.ambiguous_shutterstock_categories(rows)
        dlg = ReverseMappingDialog(ambiguous, self)
        if not dlg.exec():
            return None
        return dlg.category_choices(), dlg.title_policy()

    def _convert_csv(self) -> None:
        src, _ = QFileDialog.getOpenFileName(
            self, "Choose a CSV to convert", self.settings.export_path,
            "CSV files (*.csv)",
        )
        if not src:
            return
        try:
            fmt, rows = csv_import.read_csv(Path(src))
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Convert failed", str(exc))
            return
        if not rows:
            QMessageBox.warning(self, "Nothing to convert", "The CSV has no rows.")
            return
        gaps = self._reverse_gaps(fmt, rows)
        if gaps is None:
            return
        choices, policy = gaps
        items = csv_import.items_from_rows(
            rows, fmt, category_choices=choices, title_policy=policy,
        )
        target = csv_export.SHUTTERSTOCK if fmt is csv_export.ENVATO else csv_export.ENVATO
        out = (
            Path(self.settings.export_path)
            / f"{target.filename_prefix}_{datetime.now():%Y%m%d_%H%M%S}.csv"
        )
        try:
            csv_export.write_csv(items, out, target)
        except OSError as exc:
            QMessageBox.critical(self, "Convert failed", str(exc))
            return
        QMessageBox.information(
            self, "Convert complete",
            f"Converted {len(items)} row(s) from {fmt.name} to {target.name}:\n{out}",
        )
        self.statusBar().showMessage(f"Converted CSV → {out}")

    def _import_csv(self) -> None:
        if not self.items:
            self.statusBar().showMessage("Load clips before importing metadata")
            return
        if self.batch.is_running:
            self.statusBar().showMessage("Wait for AI generation to finish before importing")
            return
        src, _ = QFileDialog.getOpenFileName(
            self, "Choose a CSV to import", self.settings.export_path,
            "CSV files (*.csv)",
        )
        if not src:
            return
        try:
            fmt, rows = csv_import.read_csv(Path(src))
        except (OSError, ValueError) as exc:
            QMessageBox.critical(self, "Import failed", str(exc))
            return
        gaps = self._reverse_gaps(fmt, rows)
        if gaps is None:
            return
        choices, policy = gaps

        by_export = {item.export_filename: item for item in self.items}
        by_name = {item.filename: item for item in self.items}
        matched = 0
        unmatched: list[str] = []
        for row in rows:
            meta = csv_import.item_from_row(
                row, fmt, category_choices=choices, title_policy=policy,
            )
            target = by_export.get(meta.filename) or by_name.get(meta.filename)
            if target is None:
                unmatched.append(meta.filename)
                continue
            # Apply only the fields the CSV provides, so a blank column (e.g. a
            # Shutterstock file's missing Title) doesn't wipe existing metadata.
            lib.apply_fields(target, {
                "description": meta.description or target.description,
                "title": meta.title or target.title,
                "title_candidates": target.title_candidates,
                "tags": meta.tags or target.tags,
                "category": meta.category or target.category,
            })
            self._persist(target)
            matched += 1

        # Load the imported values into the editors first: rebuilding the list
        # commits whatever the editors hold back onto the shown clip.
        if self._shown_item in self.items:
            self._show_detail(self._shown_item)
        self._rebuild_list()
        summary = f"Imported metadata into {matched} clip(s)"
        if unmatched:
            summary += f"; {len(unmatched)} CSV row(s) had no matching clip"
        QMessageBox.information(self, "Import complete", summary)
        self.statusBar().showMessage(summary)
