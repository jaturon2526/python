"""gui_dpi: CustomTkinter rescales for a monitor's Scale only after the
window stops moving (fake tracker and windows - no Tk, no Windows API)."""

from inspirecli import gui_dpi


class _Window:
    def __init__(self):
        self.x, self.y = 0, 0
        self.scheduled = []
        self.alive = True

    def winfo_exists(self):
        return self.alive

    def winfo_x(self):
        return self.x

    def winfo_y(self):
        return self.y

    def after(self, ms, callback):
        if not self.alive:
            raise RuntimeError("destroyed")
        self.scheduled.append((ms, callback))


def _fake_tracker(window, rescales):
    class Tracker:
        window_dpi_scaling_dict = {window: 1.0}

        @classmethod
        def check_dpi_scaling(cls):
            rescales.append("check")  # the real one rescales if needed and reschedules itself

    return Tracker


def _settle_ticks():
    return round(gui_dpi.SETTLE_SECONDS * 1000 / gui_dpi.CHECK_MS)


def test_no_rescale_check_while_the_window_moves():
    window, rescales = _Window(), []
    tracker = _fake_tracker(window, rescales)
    assert gui_dpi.rescale_after_move(tracker) is True
    for step in range(20):  # dragged across: a new position on every tick
        window.x = step * 50
        tracker.check_dpi_scaling()
    assert rescales == []
    assert len(window.scheduled) == 20
    assert window.scheduled[-1][0] == gui_dpi.CHECK_MS


def test_rescale_check_runs_once_the_window_has_stopped():
    window, rescales = _Window(), []
    tracker = _fake_tracker(window, rescales)
    gui_dpi.rescale_after_move(tracker)
    tracker.check_dpi_scaling()  # first look: position recorded, counts as moved
    for _ in range(_settle_ticks() - 1):
        tracker.check_dpi_scaling()
    assert rescales == []
    tracker.check_dpi_scaling()
    assert rescales == ["check"]
    window.x = 900  # moved again: wait again
    tracker.check_dpi_scaling()
    assert rescales == ["check"]


def test_destroyed_windows_do_not_break_the_loop():
    window, rescales = _Window(), []
    tracker = _fake_tracker(window, rescales)
    gui_dpi.rescale_after_move(tracker)
    window.alive = False
    tracker.check_dpi_scaling()  # nothing to schedule on - the loop just ends
    assert window.scheduled == []


def test_unknown_tracker_leaves_customtkinter_alone(monkeypatch):
    monkeypatch.setattr(gui_dpi, "_scaling_tracker", lambda: None)
    assert gui_dpi.rescale_after_move() is False


def test_finds_customtkinters_tracker():
    tracker = gui_dpi._scaling_tracker()
    assert tracker is not None
    assert hasattr(tracker, "window_dpi_scaling_dict")


def test_position_of_a_window_that_errors_is_unknown():
    class _Broken:
        def winfo_exists(self):
            raise RuntimeError("gone")

    assert gui_dpi._position(_Broken()) is None
