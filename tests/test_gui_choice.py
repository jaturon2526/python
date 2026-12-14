"""Which window `main.py` opens: "gui" in app_state.json ("tk" default,
"qt"), the --tk / --qt flags, and the fallback when Qt is not available."""

import builtins
import json
import sys
import types

import pytest

import main
from inspirecli import app_state


@pytest.fixture
def state_dir(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # app_state.json is read from the current folder
    return tmp_path


def _write_state(folder, data):
    (folder / app_state.STATE_FILE_NAME).write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    "data, expected",
    [
        ({}, "tk"),  # no file / no key: the current window
        ({"gui": "qt"}, "qt"),
        ({"gui": " QT "}, "qt"),
        ({"gui": "tk"}, "tk"),
        ({"gui": "web"}, "tk"),  # unknown: the default
        ({"gui": 1}, "tk"),
    ],
)
def test_load_gui_choice(state_dir, data, expected):
    if data:
        _write_state(state_dir, data)
    assert app_state.load_gui_choice() == expected


def test_saving_other_state_keeps_the_choice(state_dir):
    _write_state(state_dir, {"gui": "qt"})
    app_state.save_last_config_path(state_dir / "config.yaml")
    app_state.save_expanded_sections({"icm": False})
    assert app_state.load_gui_choice() == "qt"


@pytest.fixture
def windows(monkeypatch):
    """Fake run_gui / run_qt that record which window was opened."""
    opened = []
    monkeypatch.setitem(sys.modules, "inspirecli.gui", types.SimpleNamespace(run_gui=lambda: opened.append("tk")))
    monkeypatch.setitem(sys.modules, "inspirecli.gui_qt", types.SimpleNamespace(run_qt=lambda: opened.append("qt") or 0))
    return opened


def _run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["main.py", *args])
    return main.main()


def test_no_arguments_open_the_window_named_in_app_state(state_dir, windows, monkeypatch):
    assert _run(monkeypatch) == 0
    _write_state(state_dir, {"gui": "qt"})
    assert _run(monkeypatch) == 0
    assert windows == ["tk", "qt"]


def test_flags_override_app_state(state_dir, windows, monkeypatch):
    _write_state(state_dir, {"gui": "qt"})
    _run(monkeypatch, "--tk")
    _write_state(state_dir, {"gui": "tk"})
    _run(monkeypatch, "--qt")
    assert windows == ["tk", "qt"]


@pytest.fixture
def no_qt(monkeypatch):
    """As if PySide6 / the Qt window were not in this build."""
    monkeypatch.delitem(sys.modules, "inspirecli.gui_qt", raising=False)
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "inspirecli.gui_qt":
            raise ImportError("No module named 'PySide6'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


def test_qt_in_app_state_without_qt_opens_the_current_window(state_dir, monkeypatch, no_qt, capsys):
    opened = []
    monkeypatch.setitem(sys.modules, "inspirecli.gui", types.SimpleNamespace(run_gui=lambda: opened.append("tk")))
    _write_state(state_dir, {"gui": "qt"})
    assert _run(monkeypatch) == 0
    assert opened == ["tk"]
    assert "Qt window is not available" in capsys.readouterr().err


def test_qt_flag_without_qt_is_an_error(state_dir, monkeypatch, no_qt):
    opened = []
    monkeypatch.setitem(sys.modules, "inspirecli.gui", types.SimpleNamespace(run_gui=lambda: opened.append("tk")))
    assert _run(monkeypatch, "--qt") == 1
    assert opened == []


def _state(folder):
    return json.loads((folder / app_state.STATE_FILE_NAME).read_text(encoding="utf-8"))


def test_first_start_writes_gui_tk(state_dir):
    app_state.ensure_gui_choice()
    assert _state(state_dir) == {"gui": "tk"}


def test_gui_is_added_first_and_other_keys_kept(state_dir):
    _write_state(state_dir, {"last_config_path": "D:/config.yaml"})
    app_state.ensure_gui_choice()
    state = _state(state_dir)
    assert list(state) == ["gui", "last_config_path"]
    assert state["gui"] == "tk"


def test_a_value_that_is_there_is_never_changed(state_dir):
    for value in ("qt", "QT", "web"):
        _write_state(state_dir, {"gui": value})
        app_state.ensure_gui_choice()
        app_state.save_last_config_path(state_dir / "config.yaml")
        assert _state(state_dir)["gui"] == value


def test_an_unreadable_file_is_left_for_the_user_to_fix(state_dir):
    broken = '{"gui": "qt" "last_config_path": "D:/config.yaml"}'  # missing comma
    (state_dir / app_state.STATE_FILE_NAME).write_text(broken, encoding="utf-8")
    app_state.ensure_gui_choice()
    assert (state_dir / app_state.STATE_FILE_NAME).read_text(encoding="utf-8") == broken


def test_saving_state_always_writes_gui(state_dir):
    app_state.save_last_config_path(state_dir / "config.yaml")
    assert list(_state(state_dir)) == ["gui", "last_config_path"]


def test_starting_the_gui_writes_the_key(state_dir, windows, monkeypatch):
    _run(monkeypatch)
    assert _state(state_dir) == {"gui": "tk"}
    assert windows == ["tk"]
