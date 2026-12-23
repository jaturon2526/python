"""Tk log panel: "Scroll to end" in its right-click menu."""

from inspirecli.gui_widgets import scroll_text_to_end
from inspirecli.ui_core.display import LOG_SCROLL_TO_END


class _FakeText:
    def __init__(self):
        self.calls = []

    def see(self, index):
        self.calls.append(("see", index))

    def yview_moveto(self, fraction):
        self.calls.append(("yview_moveto", fraction))


def test_scroll_to_end_shows_the_last_line():
    text = _FakeText()
    scroll_text_to_end(text)
    assert ("see", "end") in text.calls
    assert text.calls[-1] == ("yview_moveto", 1.0)  # at the end = the log follows new lines again


def test_menu_label_is_shared_by_both_windows():
    assert LOG_SCROLL_TO_END == "Scroll to end"
