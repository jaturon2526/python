""""New Config" button: copies Tools / Settings / Path / ICM / Database from
the current form into a new config.yaml, everything else empty.

The real InspireCliApp.new_config and ConfigDocument are bound onto a light
fake app whose "form" is just a dict - no Tk window needed.
"""

from pathlib import Path
from unittest.mock import patch

import yaml

from inspirecli.config_loader import new_config_tree
from inspirecli.encryption import decrypt, load_secret_key, secret_key_path_for
from inspirecli.gui import InspireCliApp
from inspirecli.ui_core.config_document import ConfigDocument

CURRENT = {
    "app": {"name": "inspire-cli-generator"},
    "settings": {"enabled": True, "inspireLog": "D:/logs", "commandLine": "D:/w/c.txt", "temp": "D:/w",
                 "template": "vcs://Work/A/Statement.wfd"},
    "tools": {"inspireCLI": "C:/Inspire/InspireCLI.exe"},
    "path": {"input": "D:/in", "readSubFolders": True, "output": "D:/out", "jobConfig": "D:/job-config"},
    "icm": {"useIcm": True, "server": "icm:30353", "user": "gmc", "password": "icm-pw",
            "approvalState": "DEV", "preferredBranches": "Develop"},
    "database": {"driver": "ODBC 17", "server": "db", "db": "POST", "user": "u", "password": "db-pw"},
    "parameters": {
        "cachers": [{"name": "C9", "enabled": True, "path": "c.tsd"}],
        "inputs": {"PostFunction": "vcs://Work/F/PostFunction.txt"},
        "paramInputs": [{"moduleName": "ParamInput1", "command": "jobName", "value": "X"}],
        "outputs": [{"moduleName": "Print_PS", "config": "p.job", "fileType": "PS3"}],
    },
    "externalToolsEnabled": True,
    "externalTools": [{"path": "cmd.exe", "arguments": "/c echo"}],
}


# ------------------------------------------------------------------ pure helper


def test_new_tree_copies_the_five_sections_and_empties_the_rest():
    tree = new_config_tree(CURRENT)
    for section in ("tools", "settings", "path", "icm", "database", "app"):
        assert tree[section] == CURRENT[section]
    assert tree["parameters"] == {"cachers": [], "inputs": {}, "externalWorkflows": {}, "paramInputs": [], "outputs": []}
    assert tree["externalToolsEnabled"] is False
    assert tree["externalTools"] == []


def test_new_tree_is_a_deep_copy():
    tree = new_config_tree(CURRENT)
    tree["icm"]["server"] = "changed"
    tree["path"]["input"] = "changed"
    assert CURRENT["icm"]["server"] == "icm:30353"
    assert CURRENT["path"]["input"] == "D:/in"


def test_missing_sections_become_empty_dicts():
    assert new_config_tree({})["icm"] == {}
    assert "app" not in new_config_tree({})


# ------------------------------------------------------------------ button flow


class _FakeApp:
    def __init__(self, config_path, form):
        self.document = ConfigDocument(log=self.append_log)
        self.document.path, self.document.raw = config_path, form
        self.form = form
        self.logs = []
        self._config_path_text = str(config_path)

    def append_log(self, message, level):
        self.logs.append((level, message))

    def _collect_form(self):
        return yaml.safe_load(yaml.safe_dump(self.form))  # independent copy, like the real form read

    def _populate_form(self, raw):
        self.form = raw

    def _refresh_config_path_label(self):
        pass

    config_path = InspireCliApp.config_path
    new_config = InspireCliApp.new_config


def _run_new_config(app, chosen):
    with patch("inspirecli.gui.filedialog.asksaveasfilename", return_value=chosen), \
         patch("inspirecli.gui.messagebox.showerror") as showerror, \
         patch("inspirecli.ui_core.config_document.app_state.save_last_config_path"):
        app.new_config()
    return showerror


def test_new_config_writes_a_new_file_and_switches_to_it(tmp_path):
    current = tmp_path / "old" / "config.yaml"
    current.parent.mkdir()
    current.write_text("original", encoding="utf-8")
    new = tmp_path / "new" / "config_new.yaml"
    new.parent.mkdir()
    app = _FakeApp(current, CURRENT)

    _run_new_config(app, str(new))

    assert current.read_text(encoding="utf-8") == "original"  # the open config is untouched
    assert app.config_path == new
    saved = yaml.safe_load(new.read_text(encoding="utf-8"))
    assert saved["tools"] == CURRENT["tools"]
    assert saved["path"] == CURRENT["path"]
    assert saved["parameters"] == {"cachers": [], "inputs": {}, "externalWorkflows": {}, "paramInputs": [], "outputs": []}
    assert saved["externalTools"] == []
    assert saved["externalToolsEnabled"] is False
    # Passwords are encrypted with a secret.key created next to the NEW file.
    key = load_secret_key(secret_key_path_for(new))
    assert key is not None
    assert decrypt(saved["icm"]["password"], key) == "icm-pw"
    assert decrypt(saved["database"]["password"], key) == "db-pw"
    assert any("New config created" in message for _, message in app.logs)


def test_cancel_changes_nothing(tmp_path):
    current = tmp_path / "config.yaml"
    app = _FakeApp(current, CURRENT)
    _run_new_config(app, "")
    assert app.config_path == current
    assert app.form is CURRENT


def test_choosing_the_open_file_is_refused(tmp_path):
    current = tmp_path / "config.yaml"
    current.write_text("original", encoding="utf-8")
    app = _FakeApp(current, CURRENT)
    showerror = _run_new_config(app, str(current))
    showerror.assert_called_once()
    assert current.read_text(encoding="utf-8") == "original"
    assert app.config_path == current


def test_failed_save_restores_the_previous_config_and_form(tmp_path):
    current = tmp_path / "config.yaml"
    app = _FakeApp(current, CURRENT)
    with patch("inspirecli.ui_core.config_document.atomic_write_text", side_effect=OSError("disk full")):
        _run_new_config(app, str(tmp_path / "other.yaml"))
    assert app.config_path == current
    assert app.form == CURRENT  # unsaved edits put back, not the emptied tree
    assert not Path(tmp_path / "other.yaml").exists()
