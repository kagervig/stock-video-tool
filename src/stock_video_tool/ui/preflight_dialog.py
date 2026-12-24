"""List export problems and jump the main window to each affected clip."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QListWidget,
    QVBoxLayout,
)

from ..core.preflight import Issue


class PreflightDialog(QDialog):
    """Accepted means "export anyway"; rejected means "let me fix these"."""

    clipChosen = Signal(object)  # the VideoItem behind the selected problem

    def __init__(self, issues: list[Issue], marketplace: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Check before exporting to {marketplace}")
        self.resize(560, 360)
        self._issues = issues
        is_blocked = any(issue.is_blocking for issue in issues)

        layout = QVBoxLayout(self)
        hint = QLabel(
            f"Found {len(issues)} problem(s). Select one to open that clip."
            + ("\nKeyword limits must be fixed before exporting." if is_blocked else "")
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.list = QListWidget()
        self.list.addItems([f"{i.item.filename}: {i.message}" for i in issues])
        self.list.currentRowChanged.connect(
            lambda row: self.clipChosen.emit(self._issues[row].item)
        )
        self.list.itemDoubleClicked.connect(lambda _: self.reject())
        layout.addWidget(self.list, 1)

        buttons = QDialogButtonBox()
        fix = buttons.addButton("Fix this clip", QDialogButtonBox.ButtonRole.RejectRole)
        fix.setDefault(True)
        self.export_btn = buttons.addButton(
            "Export anyway", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.export_btn.setEnabled(not is_blocked)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def exec(self) -> int:
        self.list.setCurrentRow(0)  # open the first problem clip straight away
        return super().exec()
