"""Qt window, steps 1-3 (inspirecli/gui_qt): opening, saving, the plain
config fields, the log panel and Generate / Stop (with a fake ui_core.session.generate).
Runs without a screen (QT_QPA_PLATFORM=offscreen); skipped if PySide6 is
not installed."""

import os
import threading
import time

import pytest
import yaml

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QTextCursor  # noqa: E402
from PySide6.QtWidgets import QApplication, QToolButton  # noqa: E402

from inspirecli import app_state  # noqa: E402
from inspirecli.encryption import decrypt, load_secret_key, secret_key_path_for  # noqa: E402
from inspirecli.gui_qt.config_form import SECTION_KEYS  # noqa: E402
from inspirecli.gui_qt.window import MainWindow, utf16_offset  # noqa: E402
from inspirecli.ui_core.form_model import CHECK_FIELDS, TEXT_FIELDS  # noqa: E402
from inspirecli.gui_qt.widgets import ElidedLabel  # noqa: E402

CONFIG = {
    "tools": {"inspireCLI": "C:/Inspire/InspireCLI.exe", "inspirePSCLI": ""},
    "settings": {"enabled": True, "inspireLog": "${path.output}/log", "commandLine": "", "temp": "", "template": ""},
    "app": {"defaultProcessType": "InspireCLI", "someOtherKey": 7},
    "formatters": [],
    "path": {"input": "D:/in", "readSubFolders": False, "output": "D:/out", "jobConfig": "D:/job"},
    "icm": {
        "useIcm": True, "server": "icm:30353", "user": "u", "password": "",
        "approvalState": "", "preferredBranches": "Main", "strictBranch": False,
    },
    "database": {"driver": "", "server": "", "db": "", "user": "", "password": ""},
    "parameters": {
        "cachers": [],
        "inputs": {"Customer": "${path.input}/customer.csv"},
        "externalWorkflows": {},
        "paramInputs": [],
        "outputs": [{"moduleName": "CC_Preview", "config": "${path.jobConfig}/gen-pdf.job", "fileType": "PDF", "filename": "preview.pdf"}],
    },
    "externalToolsEnabled": False,
    "externalTools": [],
}


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qapp, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # app_state.json goes to the current folder
    created = MainWindow()
    yield created
    created.close()
    created.deleteLater()


def _write_config(path, tree=CONFIG):
    path.write_text(yaml.safe_dump(tree, sort_keys=False, allow_unicode=True, explicit_start=True), encoding="utf-8")
    return path


def test_starts_without_a_config(window):
    assert window.config_path is None
    assert window.config_path_label.full_text() == "(no config loaded)"
    window.flush_log()
    assert any("No config.yaml found" in line for line in window.log_lines())


def test_every_section_is_shown(window):
    assert tuple(window.sections) == SECTION_KEYS


def test_save_without_edits_keeps_every_value(window, tmp_path):
    config = _write_config(tmp_path / "config.yaml")
    assert window.load_config_file(config)
    assert window.config_path_label.full_text() == str(config)

    assert window.save_config()
    assert yaml.safe_load(config.read_text(encoding="utf-8")) == CONFIG


def test_opens_the_last_config_on_start(qapp, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = _write_config(tmp_path / "last.yaml")
    app_state.save_last_config_path(config)
    started = MainWindow()
    try:
        assert started.config_path == config
    finally:
        started.close()


def test_new_config_copies_settings_and_empties_row_lists(window, tmp_path, monkeypatch):
    window.load_config_file(_write_config(tmp_path / "config.yaml"))
    new_path = tmp_path / "config_new.yaml"
    monkeypatch.setattr(
        "inspirecli.gui_qt.window.QFileDialog.getSaveFileName", lambda *_a, **_k: (str(new_path), "")
    )
    window.new_config()

    saved = yaml.safe_load(new_path.read_text(encoding="utf-8"))
    assert saved["path"] == CONFIG["path"]
    assert saved["parameters"]["inputs"] == {}
    assert window.config_path == new_path


def test_section_state_is_remembered(window, tmp_path):
    window.sections["icm"].header.click()
    assert app_state.load_expanded_sections()["icm"] is False


def test_log_colours_and_highlights(window):
    window.clear_logs()
    window.append_log("🔑 Error 1234: Running module CC_Preview.", "INFO")
    window.flush_log()
    document = window.log_view.document()

    def colour_at(qt_position):
        cursor = QTextCursor(document)
        cursor.setPosition(qt_position + 1)  # charFormat() = the character before the cursor
        return cursor.charFormat().foreground().color().name()

    text = document.firstBlock().text()
    module = utf16_offset(text, text.index("CC_Preview"))  # Qt position: the key emoji counts as two
    assert colour_at(module - 1) == "#b71c1c"  # Error line colour before the name
    assert colour_at(module) == "#7b1fa2"  # highlighted module name
    assert colour_at(module + len("CC_Preview") - 1) == "#7b1fa2"
    assert colour_at(module + len("CC_Preview")) == "#b71c1c"  # the closing "." keeps the Error colour
    assert window.log_lines() == ["🔑 Error 1234: Running module CC_Preview."]


def test_utf16_offset_counts_emoji_as_two():
    assert utf16_offset("🔑ab", 2) == 3
    assert utf16_offset("abc", 2) == 2


def test_elided_label_keeps_the_file_name(qapp):
    label = ElidedLabel("G:/a/very/long/folder/name/that/does/not/fit/config.yaml")
    label.resize(160, 20)
    # Shown, as in the window: Linux Qt holds back the resize event of a hidden widget.
    label.show()
    qapp.processEvents()
    try:
        # Offscreen Qt with no fonts measures every text as 0 wide (CI installs fonts-dejavu-core).
        assert label.fontMetrics().horizontalAdvance(label.full_text()) > 160, "Qt found no fonts"
        assert "…" in label.text()
        assert label.text().endswith("yaml")
        assert label.toolTip() == label.full_text()
    finally:
        label.close()


def _wait_until(qapp, condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        qapp.processEvents()
        time.sleep(0.01)


def test_log_lines_from_a_worker_thread_arrive_in_order(qapp, window):
    window.clear_logs()
    worker = threading.Thread(target=lambda: [window.append_log(f"line {i}", "INFO") for i in range(500)])
    worker.start()
    worker.join()
    _wait_until(qapp, lambda: len(window.log_lines()) == 500)
    assert window.log_lines()[0] == "line 0"
    assert window.log_lines()[-1] == "line 499"


def test_log_menu_scroll_to_end_makes_the_log_follow_again(qapp, window):
    window.show()
    qapp.processEvents()
    try:
        window.clear_logs()
        for i in range(400):
            window.append_log(f"line {i}", "INFO")
        window.flush_log()
        bar = window.log_view.verticalScrollBar()
        assert bar.maximum() > 0
        bar.setValue(0)  # the user scrolled up to read
        window.append_log("more", "INFO")
        window.flush_log()
        assert bar.value() == 0  # keeps the reader's place

        menu = window.log_context_menu()
        action = next(a for a in menu.actions() if a.text() == "Scroll to end")
        action.trigger()
        menu.deleteLater()
        assert bar.value() == bar.maximum()

        window.append_log("after", "INFO")
        window.flush_log()
        assert bar.value() == bar.maximum()  # follows new lines again
    finally:
        window.close()


def test_generate_without_a_config_warns(window, monkeypatch):
    warned = []
    monkeypatch.setattr("inspirecli.gui_qt.window.QMessageBox.warning", lambda *a, **_k: warned.append(a[1]))
    window.on_generate_clicked()
    assert warned == ["No config"]
    assert not window.generating


def test_generate_saves_runs_on_a_worker_and_restores_the_buttons(qapp, window, tmp_path, monkeypatch):
    config = _write_config(tmp_path / "config.yaml")
    window.load_config_file(config)
    calls = []

    def fake_generate(config_path, on_log, stop_event):
        calls.append((config_path, threading.current_thread() is threading.main_thread()))
        on_log("Processing line 1 of 1: CC_Preview", "INFO")
        return None

    monkeypatch.setattr("inspirecli.gui_qt.window.session.generate", fake_generate)
    window.on_generate_clicked()
    assert window.generating
    assert not window.generate_button.isEnabled()
    assert window.stop_button.isEnabled()

    _wait_until(qapp, lambda: not window.generating)
    assert calls == [(config, False)]  # on a worker thread
    assert "Config saved to: " + str(config) in window.log_lines()
    assert "Processing line 1 of 1: CC_Preview" in window.log_lines()
    assert window.log_lines()[-1].startswith("Total time: ")
    assert window.generate_button.isEnabled()
    assert window.generate_button.text() == "▶  Generate Output"
    assert not window.stop_button.isEnabled()


def test_stop_sets_the_event_the_run_is_waiting_on(qapp, window, tmp_path, monkeypatch):
    window.load_config_file(_write_config(tmp_path / "config.yaml"))
    seen = {}

    def fake_generate(config_path, on_log, stop_event):
        seen["stopped"] = stop_event.wait(5)
        return None

    monkeypatch.setattr("inspirecli.gui_qt.window.session.generate", fake_generate)
    window.on_generate_clicked()
    window.request_stop()
    assert window.stop_button.text() == "Stopping..."
    _wait_until(qapp, lambda: not window.generating)
    assert seen["stopped"] is True
    assert "⏹ Stop requested - ending the run..." in window.log_lines()
    assert window.stop_button.text() == "⏹  Stop"


def test_stop_asks_first(window, monkeypatch):
    from inspirecli.gui_qt.window import QMessageBox

    window._generating = True  # as if a run were going
    monkeypatch.setattr(QMessageBox, "warning", lambda *_a, **_k: QMessageBox.StandardButton.No)
    window.on_stop_clicked()
    assert not window._stop_event.is_set()
    window._generating = False


def test_every_plain_field_has_a_widget(window):
    assert set(window.form.text_fields) == set(TEXT_FIELDS)
    assert set(window.form.check_fields) == set(CHECK_FIELDS)


def test_loaded_values_are_shown(window, tmp_path):
    window.load_config_file(_write_config(tmp_path / "config.yaml"))
    form = window.form
    assert form.text_fields["path.input"].text() == "D:/in"
    assert form.text_fields["settings.inspireLog"].text() == "${path.output}/log"  # placeholders stay literal
    assert form.text_fields["icm.preferredBranches"].text() == "Main"
    assert form.check_fields["icm.useIcm"].isChecked()
    assert not form.check_fields["path.readSubFolders"].isChecked()
    assert form.engine.currentText() == "InspireCLI"


def test_edited_fields_are_saved(window, tmp_path):
    config = _write_config(tmp_path / "config.yaml")
    window.load_config_file(config)
    form = window.form
    form.text_fields["path.output"].setText("  E:/out  ")
    form.text_fields["icm.password"].setText(" secret ")
    form.text_fields["app.jobTimeoutMinutes"].setText("30")
    form.check_fields["settings.enabled"].setChecked(False)
    form.engine.setCurrentText("InspirePSCLI")
    assert window.save_config()

    saved = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert saved["path"]["output"] == "E:/out"  # trimmed
    assert saved["settings"]["enabled"] is False
    assert saved["app"] == {"defaultProcessType": "InspirePSCLI", "someOtherKey": 7, "jobTimeoutMinutes": 30}
    assert saved["parameters"] == CONFIG["parameters"]  # row lists untouched
    key = load_secret_key(secret_key_path_for(config))
    assert saved["icm"]["password"] != " secret "
    assert decrypt(saved["icm"]["password"], key) == " secret "  # passwords are kept exactly as typed


def _browse_button(window, label):
    return next(b for b in window.form.findChildren(QToolButton) if b.toolTip() == f"Select {label}")


def test_exe_picker_only_accepts_the_right_exe(window, monkeypatch):
    field = window.form.text_fields["tools.inspireCLI"]
    field.setText("C:/Inspire/InspireCLI.exe")
    warned = []
    monkeypatch.setattr("inspirecli.gui_qt.widgets.QMessageBox.warning", lambda *a, **_k: warned.append(a[2]))

    monkeypatch.setattr("inspirecli.gui_qt.widgets.ask_path", lambda *_a: "C:/Inspire/InspirePSCLI.exe")
    _browse_button(window, "InspireCLI.exe").click()
    assert field.text() == "C:/Inspire/InspireCLI.exe"
    assert "Expected InspireCLI.exe" in warned[0]

    monkeypatch.setattr("inspirecli.gui_qt.widgets.ask_path", lambda *_a: "D:/Quadient/InspireCLI.exe")
    _browse_button(window, "InspireCLI.exe").click()
    assert field.text() == "D:/Quadient/InspireCLI.exe"


def test_folder_picker_starts_in_the_field_folder(window, tmp_path, monkeypatch):
    field = window.form.text_fields["path.input"]
    field.setText(str(tmp_path))
    starts = []
    monkeypatch.setattr("inspirecli.gui_qt.widgets.ask_path", lambda _p, kind, _t, start, _f: starts.append((kind, start)) or "")
    _browse_button(window, "Input dir").click()
    assert starts == [("dir", str(tmp_path))]
    assert field.text() == str(tmp_path)  # cancelled: unchanged
