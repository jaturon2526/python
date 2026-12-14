"""Qt SearchableComboBox (inspirecli/gui_qt/combobox.py), step 4. Runs
without a screen; skipped if PySide6 is not installed."""

import os

import pytest

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QWheelEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from inspirecli.gui_qt.combobox import SearchableComboBox  # noqa: E402

NAMES = ["CreditCardWfd-CC_Preview", "PreviewOnly", "CreditCardWfd-CC_ReturnFile", "รายงานภาษี_E_TaxReport"]


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def combo(qapp):
    box = SearchableComboBox(NAMES)
    box.show()
    yield box
    box.close()
    box.deleteLater()


def _type(box, text):
    box.lineEdit().setText(text)
    box.lineEdit().textEdited.emit(text)  # what a key press emits


def test_typing_lists_matches_like_the_current_window(combo):
    _type(combo, "preview")
    assert combo.matches() == ["PreviewOnly", "CreditCardWfd-CC_Preview"]  # starting with the text first
    _type(combo, "cc return")
    assert combo.matches() == ["CreditCardWfd-CC_ReturnFile"]  # every word, any order
    _type(combo, "ภาษี")
    assert combo.matches() == ["รายงานภาษี_E_TaxReport"]


def test_typed_text_is_kept_and_does_not_count_as_a_pick(combo):
    picked = []
    combo.chosen.connect(picked.append)
    _type(combo, "MyOwnName")
    assert combo.text() == "MyOwnName"
    assert combo.count() == len(NAMES)  # typing never adds to the list
    assert picked == []


def test_picking_a_match_sets_the_text_and_emits_chosen(combo):
    picked = []
    combo.chosen.connect(picked.append)
    _type(combo, "return")
    combo.completer().activated.emit("CreditCardWfd-CC_ReturnFile")
    assert combo.text() == "CreditCardWfd-CC_ReturnFile"
    assert picked == ["CreditCardWfd-CC_ReturnFile"]


def test_picking_from_the_arrow_list_emits_chosen(combo):
    picked = []
    combo.chosen.connect(picked.append)
    combo.activated.emit(1)
    assert picked == ["PreviewOnly"]


def test_new_values_keep_the_typed_text(combo):
    combo.set_text("Kept")
    combo.set_values(["A", "B"])
    assert combo.text() == "Kept"
    assert combo.values() == ["A", "B"]


def test_read_only_keeps_a_choice_that_is_still_listed(qapp):
    box = SearchableComboBox(["(none)", "PDF", "CSV"], editable=False)
    box.set_text("CSV")
    box.set_values(["(none)", "CSV", "JSON"])
    assert box.text() == "CSV"
    box.set_values(["(none)", "PDF"])
    assert box.text() == "(none)"  # no longer offered: back to the first choice
    box.set_text("not a choice")
    assert box.text() == "(none)"


def _wheel(box):
    event = QWheelEvent(
        QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    box.wheelEvent(event)
    return event


def test_wheel_without_focus_is_left_to_the_scroll_area(qapp):
    box = SearchableComboBox(["a", "b", "c"], editable=False)
    box.set_text("a")
    event = _wheel(box)
    assert not event.isAccepted()
    assert box.text() == "a"
