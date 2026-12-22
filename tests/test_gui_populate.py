"""InspireCliApp._populate_form / _collect_form and small GUI helpers, bound
onto fakes so no Tk window is needed."""

import queue
from unittest.mock import patch

import pytest

from inspirecli.ips_client import FormatterStatus
from inspirecli.ui_core.config_document import ConfigDocument

gui = pytest.importorskip("inspirecli.gui")
gui_editors = pytest.importorskip("inspirecli.gui_editors")
InspireCliApp = gui.InspireCliApp


class _Entry:
    def __init__(self, text=""):
        self.text = text
        self.deleted = 0

    def get(self):
        return self.text

    def delete(self, _first, _last=None):
        self.deleted += 1
        self.text = ""

    def insert(self, _index, text):
        self.text = text + self.text


class _Check:
    def __init__(self):
        self.checked = None

    def select(self):
        self.checked = True

    def deselect(self):
        self.checked = False

    def get(self):
        return 1 if self.checked else 0


class _Option:
    value = None

    def set(self, value):
        self.value = value

    def get(self):
        return self.value


class _Editor:
    def __init__(self):
        self.loaded = None
        self.wait_enabled = None

    def load(self, items):
        self.loaded = items

    def to_list(self):
        return self.loaded

    to_dict = to_list

    def set_wait_enabled(self, enabled):
        self.wait_enabled = enabled


ENTRIES = [
    "entry_inspire_log", "entry_command_line", "entry_temp", "entry_template", "entry_inspire_cli",
    "entry_inspire_pscli", "entry_job_timeout", "entry_path_input", "entry_path_output", "entry_path_job_config",
    "entry_icm_server", "entry_icm_user", "entry_icm_password", "entry_icm_approval_state",
    "entry_icm_preferred_branches", "entry_db_driver", "entry_db_server", "entry_db_name", "entry_db_user",
    "entry_db_password",
]
CHECKS = [
    "checkbox_settings_enabled", "checkbox_read_sub_folders", "checkbox_use_icm", "checkbox_icm_strict_branch",
    "checkbox_external_tools_enabled",
]
EDITORS = [
    "cachers_editor", "inputs_editor", "external_workflows_editor", "param_inputs_editor", "outputs_editor",
    "external_tools_editor", "formatters_editor",
]


class _FakeApp:
    def __init__(self, config_path):
        self.logs = []
        self.document = ConfigDocument(log=self.append_log)
        self.document.path = config_path
        self.option_engine = _Option()
        for name in ENTRIES:
            setattr(self, name, _Entry())
        for name in CHECKS:
            setattr(self, name, _Check())
        for name in EDITORS:
            setattr(self, name, _Editor())

    def append_log(self, message, level):
        self.logs.append((message, level))

    config_path = InspireCliApp.config_path
    raw = InspireCliApp.raw
    _populate_form = InspireCliApp._populate_form
    _on_engine_changed = InspireCliApp._on_engine_changed
    _collect_form = InspireCliApp._collect_form


RAW = {
    "settings": {"enabled": False, "inspireLog": "D:/logs", "commandLine": "D:/w/c.txt", "temp": "D:/t",
                 "template": "vcs://Work/a.wfd"},
    "tools": {"inspireCLI": "C:/q/InspireCLI.exe", "inspirePSCLI": "C:/q/InspirePSCLI.exe"},
    "app": {"defaultProcessType": "InspirePSCLI", "jobTimeoutMinutes": 30},
    "path": {"input": "D:/in", "readSubFolders": True, "output": "D:/out", "jobConfig": "D:/job"},
    "icm": {"server": "icm", "user": "u", "password": "plain-pw", "approvalState": "DEV",
            "preferredBranches": "Develop", "strictBranch": True, "useIcm": False},
    "database": {"driver": "MySQL", "server": "db", "db": "x", "user": "dbu", "password": "dbpw"},
    "parameters": {"cachers": [{"name": "C1"}], "inputs": {"A": "a.csv"}, "externalWorkflows": {"W": "w.wfd"},
                   "paramInputs": [{"moduleName": "P"}], "outputs": [{"moduleName": "O"}]},
    "externalToolsEnabled": True,
    "externalTools": [{"path": "x.bat"}],
    "formatters": [{"name": "IPS-1", "host": "127.0.0.1"}],
}


def test_populate_form_fills_every_section(tmp_path):
    app = _FakeApp(tmp_path / "config.yaml")
    app._populate_form(RAW)

    assert app.entry_inspire_log.text == "D:/logs"
    assert app.entry_template.text == "vcs://Work/a.wfd"
    assert app.entry_inspire_pscli.text == "C:/q/InspirePSCLI.exe"
    assert app.option_engine.value == "InspirePSCLI"
    assert app.cachers_editor.wait_enabled is True  # Cacher "Wait" usable with InspirePSCLI
    assert app.entry_job_timeout.text == "30"
    assert app.entry_path_job_config.text == "D:/job"
    assert app.entry_icm_password.text == "plain-pw"
    assert app.entry_icm_preferred_branches.text == "Develop"
    assert app.entry_db_password.text == "dbpw"
    assert app.checkbox_settings_enabled.checked is False
    assert app.checkbox_read_sub_folders.checked is True
    assert app.checkbox_use_icm.checked is False
    assert app.checkbox_icm_strict_branch.checked is True
    assert app.checkbox_external_tools_enabled.checked is True
    assert app.outputs_editor.loaded == [{"moduleName": "O"}]
    assert app.formatters_editor.loaded == [{"name": "IPS-1", "host": "127.0.0.1"}]


def test_collect_form_gives_back_what_was_populated(tmp_path):
    app = _FakeApp(tmp_path / "config.yaml")
    app.document.raw = RAW
    app._populate_form(RAW)
    assert app._collect_form() == RAW


def test_every_form_field_has_a_widget():
    from inspirecli.ui_core import form_model

    shown = {key for key, _ in gui._TEXT_WIDGETS} | {key for key, _ in gui._CHECK_WIDGETS}
    shown |= {key for key, _, _ in gui._EDITOR_WIDGETS} | {form_model.ENGINE_FIELD}
    assert shown == set(form_model.fields_from_tree({}))


def test_populate_form_defaults_for_an_empty_config(tmp_path):
    app = _FakeApp(tmp_path / "config.yaml")
    app._populate_form({"app": {"defaultProcessType": "Unknown", "jobTimeoutMinutes": 0}})

    assert app.option_engine.value == "InspireCLI"  # unknown engine falls back
    assert app.cachers_editor.wait_enabled is False
    assert app.entry_job_timeout.text == ""  # 0 = no limit shows the placeholder
    assert app.entry_icm_preferred_branches.text == "Main"
    assert app.checkbox_settings_enabled.checked is True
    assert app.checkbox_use_icm.checked is True
    assert app.checkbox_icm_strict_branch.checked is False
    assert app.checkbox_external_tools_enabled.checked is False
    assert app.inputs_editor.loaded == {}


def test_set_entry_leaves_an_empty_field_alone_and_replaces_text():
    empty = _Entry()
    gui._set_entry(empty, None)
    assert empty.deleted == 0  # placeholder stays visible

    filled = _Entry("old")
    gui._set_entry(filled, 5)
    assert filled.text == "5"

    gui._set_entry(filled, "")
    assert filled.text == ""


def test_test_formatter_reports_the_status_back_to_the_row():
    class _App:
        _ui_queue = queue.Queue()
        logs = []

        def _collect_form(self):
            return {"tools": {"inspirePSCLI": "C:/q/InspirePSCLI.exe"}}

        def append_log(self, message, level):
            self.logs.append((message, level))

        _test_formatter = InspireCliApp._test_formatter

    class _NowThread:
        def __init__(self, target, **_kwargs):
            self.target = target

        def start(self):
            self.target()

    status = FormatterStatus(True, True, "http", 4, 1, 0)
    statuses = []
    app = _App()
    with patch("inspirecli.ui_core.session.check_formatter", return_value=status) as check, \
            patch.object(gui.threading, "Thread", _NowThread):
        app._test_formatter({"name": "IPS-1", "host": "127.0.0.1"}, lambda text, kind: statuses.append(kind))
    app._ui_queue.get_nowait()()
    assert statuses == ["ok"]
    assert app.logs[0][1] == "INFO"
    assert check.call_args.kwargs["pscli_path"] == "C:/q/InspirePSCLI.exe"


def test_open_manual_reports_a_missing_manual_and_a_missing_browser(tmp_path):
    class _App:
        open_manual = InspireCliApp.open_manual

    with patch.object(gui, "find_manual", side_effect=FileNotFoundError("no manual")), \
            patch.object(gui.messagebox, "showerror") as error:
        _App().open_manual()
    assert error.call_args.args == (gui.USER_MANUAL, "no manual")

    manual = tmp_path / "index.html"
    manual.write_text("x", encoding="utf-8")
    with patch.object(gui, "find_manual", return_value=manual), \
            patch.object(gui.webbrowser, "open", return_value=False), \
            patch.object(gui.messagebox, "showerror") as error:
        _App().open_manual()
    assert error.call_args.args[0] == gui.USER_MANUAL


@pytest.mark.parametrize(
    ("editor", "empty"),
    [
        ("CacherEditor", []), ("InputsEditor", {}), ("ParamInputsEditor", []), ("OutputsEditor", []),
        ("ExternalToolsEditor", []), ("FormattersEditor", []),
    ],
)
def test_editor_load_removes_every_old_row(editor, empty):
    class _Rows:
        def __init__(self):
            self.rows = ["a", "b", "c"]
            self.removed = []

        def remove_row(self, row):
            self.removed.append(row)
            self.rows.remove(row)

    fake = _Rows()
    getattr(gui_editors, editor).load(fake, empty)
    assert fake.rows == []
    assert sorted(fake.removed) == ["a", "b", "c"]


class _ToolsFake:
    def __init__(self, clipboard):
        self.clipboard = clipboard
        self.added = []

    def clipboard_get(self):
        if self.clipboard is None:
            raise gui_editors.tk.TclError("CLIPBOARD selection doesn't exist")
        return self.clipboard

    def add_row(self, path="", arguments="", timeout_seconds=None):
        self.added.append((path, arguments))


def test_tk_external_tools_paste_command():
    fake = _ToolsFake("& 'C:\\t\\x.exe' split `\n  -i 'D:\\a b'")
    with patch.object(gui_editors.messagebox, "showwarning") as warn:
        gui_editors.ExternalToolsEditor.paste_command(fake)
    assert fake.added == [("C:\\t\\x.exe", 'split -i "D:\\a b"')]
    warn.assert_not_called()


@pytest.mark.parametrize("clipboard, words", [(None, "empty"), ("& a.exe\n& b.exe", "more than one")])
def test_tk_external_tools_paste_command_reports_errors(clipboard, words):
    fake = _ToolsFake(clipboard)
    with patch.object(gui_editors.messagebox, "showwarning") as warn:
        gui_editors.ExternalToolsEditor.paste_command(fake)
    assert fake.added == []
    assert words in warn.call_args.args[1]
