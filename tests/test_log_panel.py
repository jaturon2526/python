"""Log panel: batched writes, line cap and follow-the-end (fake text box -
no Tk window needed)."""

import queue

import pytest

from inspirecli.gui_widgets import excess_log_lines
from inspirecli.ui_core.display import take_batch

gui = pytest.importorskip("inspirecli.gui")


class _FakeTextBox:
    """Keeps lines like a Tk Text: always ends with a newline."""

    def __init__(self, at_bottom=True):
        self.lines = []
        self.at_bottom = at_bottom
        self.states = []
        self.seen = 0
        self.tags = []

    def yview(self):
        return (0.0, 1.0) if self.at_bottom else (0.2, 0.5)

    def configure(self, state):
        self.states.append(state)

    def index(self, what):
        assert what == "end-1c"
        return f"{len(self.lines) + 1}.0"

    def insert(self, _where, text, _tag):
        self.lines.append(text.rstrip("\n"))

    def tag_add(self, *args):
        self.tags.append(args)

    def delete(self, first, last):
        assert first == "1.0"
        del self.lines[: int(last.split(".")[0]) - 1]

    def see(self, _where):
        self.seen += 1


class _FakeApp:
    _flush_log_lines = gui.InspireCliApp._flush_log_lines

    def __init__(self, box):
        self.log_box = box
        self._log_queue = queue.Queue()


def _app_with(lines, at_bottom=True):
    app = _FakeApp(_FakeTextBox(at_bottom))
    for i in range(lines):
        app._log_queue.put((f"line {i}", "INFO"))
    return app


def test_take_batch_stops_at_the_limit_and_when_empty():
    source = queue.Queue()
    for i in range(5):
        source.put(i)
    assert take_batch(source, 3) == [0, 1, 2]
    assert take_batch(source, 3) == [3, 4]
    assert take_batch(source, 3) == []


def test_excess_log_lines():
    assert excess_log_lines("1.0", 10) == 0  # empty box
    assert excess_log_lines("11.0", 10) == 0  # exactly 10 lines
    assert excess_log_lines("16.0", 10) == 5


def test_one_tick_writes_a_batch_with_one_state_switch_and_one_scroll():
    app = _app_with(gui.LOG_BATCH_LINES + 10)
    app._flush_log_lines()
    box = app.log_box
    assert len(box.lines) == gui.LOG_BATCH_LINES
    assert box.states == ["normal", "disabled"]
    assert box.seen == 1
    assert app._log_queue.qsize() == 10  # the rest waits for the next tick
    app._flush_log_lines()
    assert box.lines[-1] == f"line {gui.LOG_BATCH_LINES + 9}"


def test_nothing_queued_touches_nothing():
    app = _app_with(0)
    app._flush_log_lines()
    assert app.log_box.states == []


def test_panel_keeps_the_newest_lines_only(monkeypatch):
    monkeypatch.setattr(gui, "LOG_MAX_LINES", 5)
    app = _app_with(8)
    app._flush_log_lines()
    assert app.log_box.lines == [f"line {i}" for i in range(3, 8)]


def test_does_not_jump_to_the_end_while_the_user_reads_older_lines():
    app = _app_with(3, at_bottom=False)
    app._flush_log_lines()
    assert app.log_box.seen == 0
    assert len(app.log_box.lines) == 3


def test_highlights_are_still_tagged():
    app = _FakeApp(_FakeTextBox())
    app._log_queue.put(("20261105 10:22:23.452 Processing line 1 of 14: 'x'.", "INFO"))
    app._flush_log_lines()
    assert len(app.log_box.tags) == 1
    assert app.log_box.tags[0][0] == gui.HIGHLIGHT_TAG
