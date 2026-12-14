"""Shared test setup.

Qt message boxes are modal: one shown by a test that did not patch it waits
for a click that never comes, and the whole run hangs. While PySide6 is
installed, every QMessageBox dialog fails the test instead - a test that
expects one patches it (monkeypatch.setattr overrides this).
"""

import pytest

try:
    from PySide6.QtWidgets import QMessageBox
except ImportError:  # PySide6 not installed: the Qt tests are skipped anyway
    QMessageBox = None


def _unexpected_dialog(name):
    def fail(*args, **_kwargs):
        text = " / ".join(str(a) for a in args[1:3])
        raise AssertionError(f"Unexpected QMessageBox.{name}: {text}")

    return fail


@pytest.fixture(autouse=True)
def _no_modal_message_boxes(monkeypatch):
    if QMessageBox is not None:
        for name in ("critical", "warning", "information", "question", "about"):
            monkeypatch.setattr(QMessageBox, name, _unexpected_dialog(name))
    yield
