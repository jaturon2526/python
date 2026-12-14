"""Small reusable Qt widgets for the Qt window: collapsible sections, the
elided path label, titles, and label + field (+ "..." picker) form rows."""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont, QResizeEvent
from PySide6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..ui_core.display import initial_dir_for

ACCENT = "#5b4fdb"  # section titles, same colour as the CustomTkinter window
LABEL_WIDTH = 130  # the label column, same as the CustomTkinter window
FileFilter = Tuple[str, str]  # ("Inspire workflow", "*.wfd")
ALL_FILES: FileFilter = ("All files", "*.*")


def title_label(text: str, extra_points: float = 2.0) -> QLabel:
    """A bold accent-coloured title ("Configuration", "Tools", ...)."""
    label = QLabel(text)
    label.setFont(bold_font(label.font(), extra_points))
    label.setStyleSheet(f"color: {ACCENT};")
    return label


class FieldGrid(QGridLayout):
    """Label | field | optional "..." button rows, the label column fixed
    and the field column taking the rest of the width."""

    def __init__(self) -> None:
        super().__init__()
        self._next_row = 0
        self.setColumnMinimumWidth(0, LABEL_WIDTH)
        self.setColumnStretch(1, 1)
        self.setHorizontalSpacing(6)
        self.setVerticalSpacing(6)

    def add_row(self, label: str, field: QWidget, button: Optional[QWidget] = None, stretch: bool = True) -> None:
        row = self._next_row
        self._next_row += 1
        self.addWidget(QLabel(label), row, 0)
        if stretch:
            self.addWidget(field, row, 1)
        else:
            self.addWidget(field, row, 1, Qt.AlignmentFlag.AlignLeft)
        if button is not None:
            self.addWidget(button, row, 2)


def file_filter_text(filters: Sequence[FileFilter]) -> str:
    """[("YAML config", "*.yaml *.yml")] -> "YAML config (*.yaml *.yml)" (QFileDialog's form)."""
    return ";;".join(f"{name} ({patterns})" for name, patterns in filters)


def ask_path(parent: QWidget, kind: str, title: str, start: str, filters: Sequence[FileFilter]) -> str:
    """The native picker for `kind`: "dir", "open_file" (must exist) or
    "save_file" (a new name is fine). "" = cancelled."""
    if kind == "dir":
        return QFileDialog.getExistingDirectory(parent, title, start)
    if kind == "save_file":
        return QFileDialog.getSaveFileName(parent, title, start, file_filter_text(filters))[0]
    return QFileDialog.getOpenFileName(parent, title, start, file_filter_text(filters))[0]


def browse_button(
    field: QLineEdit,
    label: str,
    kind: str,
    filters: Optional[List[FileFilter]] = None,
    validate: Optional[Callable[[str], str]] = None,
) -> QToolButton:
    """The "..." button next to a path field: opens the picker in the field's
    folder and puts the chosen path in the field. `validate(path)` returns ""
    to accept, or a message - then a warning is shown and the field keeps its
    value."""
    button = QToolButton()
    button.setText("...")
    button.setToolTip(f"Select {label}")
    button.setCursor(Qt.CursorShape.PointingHandCursor)

    def browse() -> None:
        title = f"Select {label}"
        chosen = ask_path(field, kind, title, initial_dir_for(field.text()) or "", filters or [ALL_FILES])
        if not chosen:
            return
        problem = validate(chosen) if validate else ""
        if problem:
            QMessageBox.warning(field, title, f"{problem}\n\nThe path was not changed.")
            return
        field.setText(chosen)

    button.clicked.connect(browse)
    return button


class CollapsibleSection(QWidget):
    """A titled section whose body can be collapsed by clicking the title.
    Put the section's rows into `content_layout`. `toggled(key, expanded)`
    fires on every click so the window can remember the state."""

    toggled = Signal(str, bool)

    def __init__(self, title: str, key: str, expanded: bool = True, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.key = key
        self.header = QToolButton(self)
        self.header.setText(title)
        self.header.setCheckable(True)
        self.header.setChecked(expanded)
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setAutoRaise(True)
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        font = self.header.font()
        font.setBold(True)
        font.setPointSizeF(font.pointSizeF() + 1.5)
        self.header.setFont(font)
        self.header.setStyleSheet(f"QToolButton {{ color: {ACCENT}; border: none; text-align: left; padding: 4px 0; }}")
        self.header.toggled.connect(self._on_header_toggled)

        self.content = QWidget(self)
        self.content_layout = QVBoxLayout(self.content)
        self.content_layout.setContentsMargins(22, 2, 4, 8)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.header)
        layout.addWidget(self.content)
        self._show(expanded)

    @property
    def expanded(self) -> bool:
        return self.header.isChecked()

    def _show(self, expanded: bool) -> None:
        self.header.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.content.setVisible(expanded)

    def _on_header_toggled(self, expanded: bool) -> None:
        self._show(expanded)
        self.toggled.emit(self.key, expanded)


class ElidedLabel(QLabel):
    """A one-line label that shortens its text in the middle ("G:/proj…/config.yaml")
    to whatever width it has, keeping the file name. The full text is the tooltip."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._full_text = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(40)
        self.set_full_text(text)

    def full_text(self) -> str:
        return self._full_text

    def set_full_text(self, text: str) -> None:
        self._full_text = text
        self.setToolTip(text)
        self._elide()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._elide()

    def _elide(self) -> None:
        metrics = self.fontMetrics()
        self.setText(metrics.elidedText(self._full_text, Qt.TextElideMode.ElideMiddle, max(self.width() - 4, 0)))


def bold_font(base: QFont, extra_points: float = 0.0) -> QFont:
    font = QFont(base)
    font.setBold(True)
    if extra_points:
        font.setPointSizeF(font.pointSizeF() + extra_points)
    return font
