"""`SearchableComboBox` - the Qt counterpart of gui_combobox.SearchableComboBox.

Two modes, like the CustomTkinter one:

- editable (names: Cacher, Inputs, Param Inputs module/command, Outputs):
  free typing; while typing, a list under the field shows the known values
  that match (ui_core.display.filter_choices: every word, case-insensitive,
  names starting with the text first). Up/Down + Enter or a click picks one.
  The arrow button shows the whole list.
- read-only (file type, codec, engine): pick from the list.

Picking a value - not typing - emits `chosen(value)`, like `command=` on the
CustomTkinter combobox.

The mouse wheel only changes the value while the box has focus (clicked
into); otherwise it scrolls the Configuration panel - otherwise scrolling
the form over a box would silently change it.
"""

from __future__ import annotations

from typing import List, Optional, Sequence

from PySide6.QtCore import QStringListModel, Qt, Signal
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QComboBox, QCompleter, QWidget

from ..ui_core.display import filter_choices

MAX_VISIBLE_ROWS = 12
MAX_POPUP_WIDTH = 640


class SearchableComboBox(QComboBox):
    chosen = Signal(str)

    def __init__(self, values: Sequence[str] = (), editable: bool = True, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._values: List[str] = []
        self.setEditable(editable)
        self.setMaxVisibleItems(MAX_VISIBLE_ROWS)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)  # typing never adds to the list
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # no focus from the wheel (see wheelEvent)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.activated.connect(lambda index: self.chosen.emit(self.itemText(index)))
        if editable:
            self._matches = QStringListModel(self)
            self._completer = QCompleter(self._matches, self)
            # The model already holds only the matches (filter_choices order) - show it as is.
            self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
            self._completer.setMaxVisibleItems(MAX_VISIBLE_ROWS)
            self._completer.activated.connect(self._on_match_picked)
            self.setCompleter(self._completer)
            self.lineEdit().textEdited.connect(self._show_matches)
        self.set_values(values)

    # ------------------------------------------------------------- values

    def values(self) -> List[str]:
        return list(self._values)

    def set_values(self, values: Sequence[str]) -> None:
        """New list of choices. An editable box keeps its text; a read-only
        one keeps its choice if it is still in the list."""
        current = self.text()
        self._values = list(values)
        self.blockSignals(True)
        self.clear()
        self.addItems(self._values)
        self.blockSignals(False)
        self.set_text(current)

    def text(self) -> str:
        return self.currentText()

    def set_text(self, value: str) -> None:
        if self.isEditable():
            self.setCurrentIndex(-1)
            self.setEditText(value)
        else:
            self.setCurrentIndex(self.findText(value) if value in self._values else (0 if self._values else -1))

    def matches(self) -> List[str]:
        """What the list under the field shows now (editable mode)."""
        return self._matches.stringList() if self.isEditable() else []

    # ------------------------------------------------------------ typing

    def _show_matches(self, text: str) -> None:
        shown = filter_choices(self._values, text)
        self._matches.setStringList(shown)
        if not shown or not text.strip():
            self._completer.popup().hide()
            return
        popup = self._completer.popup()
        width = popup.sizeHintForColumn(0) + popup.verticalScrollBar().sizeHint().width() + 12
        popup.setMinimumWidth(min(max(width, self.width()), MAX_POPUP_WIDTH))
        self._completer.complete()

    def _on_match_picked(self, value: str) -> None:
        self.setEditText(value)
        self.chosen.emit(value)

    # ------------------------------------------------------------- wheel

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802 - Qt override
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()  # goes to the scroll area around the form
