"""M1 regression: the generate worker thread must never touch Tk.

Tkinter is not thread-safe, so `_run_generate_thread` (which runs on a
worker thread) may only talk to the main thread through queues. These tests
bind the real methods onto a lightweight fake (same approach as
test_gui_encryption.py) whose `after()` fails loudly if called.
"""

import queue
import threading
from unittest.mock import patch

from inspirecli.gui import InspireCliApp
from inspirecli.runner import GenerationResult


class _FakeApp:
    def __init__(self, config_path):
        self.config_path = config_path
        self._log_queue = queue.Queue()
        self._done_queue = queue.Queue()
        self._stop_event = threading.Event()
        self.finished = []

    def append_log(self, message, level):
        self._log_queue.put((message, level))

    def after(self, *_args, **_kwargs):  # pragma: no cover - must never run
        raise AssertionError("worker thread called Tk after() - not thread-safe")

    def _on_generate_finished(self, result):
        self.finished.append(result)

    _run_generate_thread = InspireCliApp._run_generate_thread
    _handle_generate_done = InspireCliApp._handle_generate_done


def test_worker_hands_result_to_main_thread_via_queue(tmp_path):
    app = _FakeApp(tmp_path / "config.yaml")
    expected = GenerationResult(True, "ok")

    with patch("inspirecli.ui_core.session.run_generate", return_value=expected):
        app._run_generate_thread()

    assert app.finished == []  # nothing ran on the worker thread itself
    app._handle_generate_done()  # main-thread poller
    assert app.finished == [expected]


def test_worker_still_signals_completion_when_generation_raises(tmp_path):
    app = _FakeApp(tmp_path / "config.yaml")

    with patch("inspirecli.ui_core.session.run_generate", side_effect=RuntimeError("kaboom")):
        app._run_generate_thread()

    app._handle_generate_done()
    assert app.finished == [None]
    logs = list(app._log_queue.queue)
    assert any("kaboom" in msg and level == "ERROR" for msg, level in logs)


def test_poller_is_a_noop_when_no_run_has_finished(tmp_path):
    app = _FakeApp(tmp_path / "config.yaml")
    app._handle_generate_done()
    assert app.finished == []


def test_worker_passes_the_stop_event_to_the_run(tmp_path):
    app = _FakeApp(tmp_path / "config.yaml")
    with patch("inspirecli.ui_core.session.run_generate", return_value=GenerationResult(True, "ok")) as run:
        app._run_generate_thread()
    assert run.call_args.kwargs["stop_event"] is app._stop_event
