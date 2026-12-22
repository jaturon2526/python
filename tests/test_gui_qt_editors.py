"""Qt row-list editors, steps 5a-5d (inspirecli/gui_qt/editors.py): Inputs,
External Workflows, External Tools, Cacher, Formatters, Param Inputs, Read from .wfd, Outputs - and the ui_core.display row helpers
both windows use. Runs without a screen; skipped if PySide6 is missing."""

import os

import pytest
import yaml

from inspirecli.ui_core.display import (
    ParamChoices,
    cacher_to_dict,
    external_tool_to_dict,
    file_type_choices,
    file_type_mismatch,
    inputs_to_dict,
    output_to_dict,
)

# --------------------------------------------------- shared helpers (no Qt)


def test_inputs_to_dict_trims_and_skips_rows_without_a_name():
    rows = [(" Customer ", " ${path.input}/c.csv "), ("", "orphan"), ("Rates", "")]
    assert inputs_to_dict(rows) == {"Customer": "${path.input}/c.csv", "Rates": ""}


def test_external_tool_to_dict():
    assert external_tool_to_dict("  ", "-x", "5") is None
    assert external_tool_to_dict(" C:/t.exe ", "", "") == {"path": "C:/t.exe"}
    assert external_tool_to_dict("C:/t.exe", " -a 1 ", "45") == {"path": "C:/t.exe", "arguments": "-a 1", "timeoutSeconds": 45.0}
    assert external_tool_to_dict("C:/t.exe", "", "4x") == {"path": "C:/t.exe"}  # not a number: no limit


# ------------------------------------------------------------- Qt editors

pytest.importorskip("PySide6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from inspirecli.gui_qt.editors import (  # noqa: E402
    CacherEditor,
    ExternalToolsEditor,
    ExternalWorkflowsEditor,
    FormattersEditor,
    InputsEditor,
    OutputsEditor,
    ParamInputsEditor,
)
from inspirecli.gui_qt.window import MainWindow  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def test_inputs_load_edit_and_read_back(qapp):
    editor = InputsEditor()
    editor.load({"Customer": "${path.input}/c.csv", "Rates": "D:/r.csv"})
    assert [(row.name.text(), row.value.text()) for row in editor.rows] == [
        ("Customer", "${path.input}/c.csv"),
        ("Rates", "D:/r.csv"),
    ]
    editor.remove_row(editor.rows[0])
    row = editor.add_row()
    row.name.set_text("New")
    row.value.setText(" D:/n.csv ")
    assert editor.to_dict() == {"Rates": "D:/r.csv", "New": "D:/n.csv"}
    editor.load({})
    assert editor.rows == [] and editor.to_dict() == {}


def test_known_inputs_fill_every_dropdown_and_keep_what_is_typed(qapp):
    editor = InputsEditor()
    editor.load({"Typed": "x"})
    editor.set_known_inputs(["Customer", "Rates"])
    assert editor.rows[0].name.values() == ["Customer", "Rates"]
    assert editor.rows[0].name.text() == "Typed"
    assert editor.add_row().name.values() == ["Customer", "Rates"]  # rows added later too


def test_input_picker_opens_where_the_resolved_value_points(qapp, tmp_path, monkeypatch):
    editor = InputsEditor(resolve_value=lambda value: value.replace("${path.input}", str(tmp_path)))
    row = editor.add_row("Customer", "${path.input}/c.csv")
    calls = []
    monkeypatch.setattr(
        "inspirecli.gui_qt.editors.ask_path",
        lambda _parent, kind, _title, start, _filters: calls.append((kind, start)) or "C:\\data\\new.csv",
    )
    editor.pick_file(row)
    assert calls == [("open_file", str(tmp_path))]
    assert row.value.text() == "C:/data/new.csv"  # written with / separators


def test_external_workflows_use_their_own_texts(qapp):
    editor = ExternalWorkflowsEditor()
    assert editor.add_button.text() == "+ Add external workflow"
    assert editor.add_row().value.placeholderText() == "vcs://Work/.../Child.wfd"


def test_external_tools_load_reorder_and_read_back(qapp):
    editor = ExternalToolsEditor()
    editor.load([
        {"path": "C:/a.exe", "arguments": "-x", "timeoutSeconds": 45.0},
        {"path": "C:/b.exe"},
    ])
    assert editor.rows[0].timeout.text() == "45"  # not "45.0"
    editor.move_row(editor.rows[1], -1)
    editor.move_row(editor.rows[0], -1)  # already first: no change
    editor.add_row()  # no path: skipped
    assert editor.to_list() == [
        {"path": "C:/b.exe"},
        {"path": "C:/a.exe", "arguments": "-x", "timeoutSeconds": 45.0},
    ]
    layout_order = [editor._rows_layout.itemAt(i).widget() for i in range(editor._rows_layout.count())]
    assert layout_order == editor.rows  # the screen shows the saved order


def test_window_saves_edited_rows(qapp, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump({
            "path": {"input": str(tmp_path)},
            "parameters": {"inputs": {"Customer": "${path.input}/c.csv"}, "outputs": [{"moduleName": "X", "config": "x.job"}]},
            "externalTools": [{"path": "C:/a.exe"}],
        }),
        encoding="utf-8",
    )
    window = MainWindow()
    try:
        window.load_config_file(config)
        form = window.form
        form.inputs_editor.add_row("Rates", "D:/r.csv")
        form.external_tools_editor.rows[0].arguments.setText("-v")
        form.external_workflows_editor.add_row("Child", "vcs://Work/Child.wfd")
        assert window.save_config()
    finally:
        window.close()
    saved = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert saved["parameters"]["inputs"] == {"Customer": "${path.input}/c.csv", "Rates": "D:/r.csv"}
    assert saved["parameters"]["externalWorkflows"] == {"Child": "vcs://Work/Child.wfd"}
    assert saved["parameters"]["outputs"] == [{"moduleName": "X", "config": "x.job"}]  # untouched
    assert saved["externalTools"] == [{"path": "C:/a.exe", "arguments": "-v"}]


# ------------------------------------------------------------ step 5b


def test_cacher_to_dict():
    assert cacher_to_dict(" ", True, "x.tsd", True, False) is None
    assert cacher_to_dict(" CacherA ", False, " D:/c.tsd ", True, True) == {
        "name": "CacherA", "enabled": False, "path": "D:/c.tsd", "clearBeforeRun": True, "waitBeforeParallel": True,
    }


CACHERS = [
    {"name": "CacherCreditCard", "enabled": True, "path": "${path.input}/cc.tsd", "clearBeforeRun": True, "waitBeforeParallel": True},
    {"name": "CacherProud", "enabled": False, "path": "D:/proud.tsd", "clearBeforeRun": False, "waitBeforeParallel": False},
]


def test_cacher_load_and_read_back(qapp):
    editor = CacherEditor()
    editor.load(CACHERS)
    assert editor.to_list() == CACHERS
    editor.add_row()  # no name: skipped
    assert editor.to_list() == CACHERS


def test_cacher_greys_out_what_does_not_apply(qapp):
    editor = CacherEditor()
    editor.load(CACHERS)
    used, unused = editor.rows
    assert used.path.isEnabled() and used.clear.isEnabled() and used.wait.isEnabled()
    assert not unused.path.isEnabled() and not unused.clear.isEnabled() and not unused.browse.isEnabled()
    unused.use.setChecked(True)
    assert unused.path.isEnabled()
    editor.set_wait_enabled(False)  # engine InspireCLI
    assert not used.wait.isEnabled()
    assert used.wait.isChecked()  # the tick is kept
    assert not editor.add_row().wait.isEnabled()  # rows added later too


def test_engine_choice_greys_out_wait(qapp, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump({"app": {"defaultProcessType": "InspirePSCLI"}, "parameters": {"cachers": CACHERS}}),
        encoding="utf-8",
    )
    window = MainWindow()
    try:
        window.load_config_file(config)
        row = window.form.cachers_editor.rows[0]
        assert row.wait.isEnabled()
        window.form.engine.set_text("InspireCLI")
        assert not row.wait.isEnabled()
    finally:
        window.close()


def test_cache_file_picker_adds_tsd_and_writes_slashes(qapp, monkeypatch):
    editor = CacherEditor(resolve_value=lambda value: value.replace("${path.input}", "D:/in"))
    row = editor.add_row("CacherA", True, "${path.input}/old.tsd")
    starts = []
    monkeypatch.setattr(editor, "_ask_cache_file", lambda start: starts.append(start) or "C:\\cache\\new")
    editor.pick_cache_file(row)
    assert starts == ["D:/in/old.tsd"]  # opens on the resolved current file
    assert row.path.text() == "C:/cache/new.tsd"


FORMATTERS = [
    {"name": "IPS-DEV-01", "host": "10.0.0.1", "enabled": True, "port": 30354, "httpPort": 8080, "maxThreads": 4},
    {"name": "IPS-DEV-02", "host": "10.0.0.2", "enabled": False},
]


def test_formatters_load_and_read_back(qapp):
    editor = FormattersEditor()
    editor.load(FORMATTERS)
    assert editor.rows[0].port.text() == "30354"
    assert editor.to_list() == FORMATTERS
    editor.rows[1].max_threads.setText("2x")  # kept as typed: reported on Generate / Test
    assert editor.to_list()[1]["maxThreads"] == "2x"


def test_formatter_test_needs_a_host(qapp):
    tested = []
    editor = FormattersEditor(on_test=lambda entry, set_status: tested.append(entry))
    row = editor.add_row()
    editor.test_row(row)
    assert tested == []
    assert row.status.text() == "Enter a host first"


def test_formatter_test_runs_off_the_ui_thread_and_reports_back(qapp, tmp_path, monkeypatch):
    import threading
    import time

    from inspirecli.ui_core.session import FormatterTestResult

    monkeypatch.chdir(tmp_path)
    threads = []

    def fake_check(entry, tree):
        threads.append(threading.current_thread() is threading.main_thread())
        return FormatterTestResult("ready, 4 threads", "ok", ("Formatter IPS-DEV-01: ready", "INFO"))

    monkeypatch.setattr("inspirecli.gui_qt.window.session.check_formatter_row", fake_check)
    window = MainWindow()
    try:
        window.form.formatters_editor.load(FORMATTERS)
        row = window.form.formatters_editor.rows[0]
        row.test.click()
        assert row.status.text() == "Checking…"
        deadline = time.monotonic() + 5
        # The worker reports the row status first, then the log line.
        while row.status.text() == "Checking…" or "Formatter IPS-DEV-01: ready" not in window.log_lines():
            assert time.monotonic() < deadline
            qapp.processEvents()
            window.flush_log()
            time.sleep(0.01)
        assert row.status.text() == "ready, 4 threads"
        assert "#2e7d32" in row.status.styleSheet()
        assert threads == [False]
        assert "Formatter IPS-DEV-01: ready" in window.log_lines()
    finally:
        window.close()


# ------------------------------------------------------------ step 5c

PARAMS = [("jobName", "ParamInput1"), ("runDate", "ParamInput1"), ("jobName", "ParamInput2"), ("branch", "ParamInput2")]


def test_param_choices_follow_the_current_window_rules():
    choices = ParamChoices(PARAMS)
    assert choices.modules == ["ParamInput1", "ParamInput2"]
    assert choices.commands == ["jobName", "runDate", "branch"]
    assert choices.commands_for("ParamInput2") == ["jobName", "branch"]
    assert choices.commands_for("") == choices.commands  # no module yet: every command
    assert choices.commands_for("Typo1") == choices.commands
    assert choices.only_module_for("runDate") == "ParamInput1"
    assert choices.only_module_for("jobName") is None  # in two modules


def test_param_inputs_load_and_read_back(qapp):
    editor = ParamInputsEditor()
    items = [{"moduleName": "ParamInput1", "command": "jobName", "value": "${path.input}"}]
    editor.load(items)
    editor.add_row("", "orphanCommand", "x")  # no module: skipped
    assert editor.to_list() == items


def test_command_list_follows_the_module(qapp):
    editor = ParamInputsEditor()
    row = editor.add_row()
    editor.set_known_params(PARAMS)
    assert row.module.values() == ["ParamInput1", "ParamInput2"]
    assert row.command.values() == ["jobName", "runDate", "branch"]
    row.module.set_text("ParamInput2")  # typed, not picked
    assert row.command.values() == ["jobName", "branch"]


def test_picking_a_command_fills_an_empty_module_when_unique(qapp):
    editor = ParamInputsEditor()
    editor.set_known_params(PARAMS)
    row = editor.add_row()
    row.command.chosen.emit("jobName")  # two modules: left empty
    assert row.module.text() == ""
    row.command.chosen.emit("runDate")
    assert row.module.text() == "ParamInput1"
    assert row.command.values() == ["jobName", "runDate"]
    other = editor.add_row("ParamInput2")
    other.command.chosen.emit("runDate")  # a module is already there: kept
    assert other.module.text() == "ParamInput2"


def test_param_value_picker_offers_folder_and_file(qapp, monkeypatch):
    editor = ParamInputsEditor(resolve_value=lambda value: value)
    row = editor.add_row("ParamInput1", "inputPath", "")
    kinds = []
    monkeypatch.setattr(
        "inspirecli.gui_qt.editors.ask_path", lambda _p, kind, _t, _s, _f: kinds.append(kind) or "D:\\in\\data"
    )
    editor.pick_value(row, folder=True)
    editor.pick_value(row, folder=False)
    assert kinds == ["dir", "open_file"]
    assert row.value.text() == "D:/in/data"


def _read_window(qapp, tmp_path, monkeypatch, template="D:/wfd/Statement.wfd"):
    monkeypatch.chdir(tmp_path)
    config = tmp_path / "config.yaml"
    config.write_text(
        yaml.safe_dump({
            "tools": {"inspireCLI": "C:/Inspire/InspireCLI.exe"},
            "settings": {"template": template},
            "icm": {"useIcm": False},
            "parameters": {
                "cachers": [{"name": "CacherCC", "enabled": True, "path": "c.tsd"}],
                "inputs": {"Customr": "x.csv"},
                "paramInputs": [{"moduleName": "ParamInput1", "command": "jobName", "value": "J"}],
                "outputs": [{"moduleName": "Print_PS", "config": "print.job"}],
            },
        }),
        encoding="utf-8",
    )
    window = MainWindow()
    window.load_config_file(config)
    return window


def test_read_from_wfd_fills_the_dropdowns_and_reports(qapp, tmp_path, monkeypatch):
    import threading
    import time

    from inspirecli.inspire_service import (
        WorkflowCacher,
        WorkflowExternal,
        WorkflowInfo,
        WorkflowInput,
        WorkflowOutput,
        WorkflowParamInput,
    )

    info = WorkflowInfo(
        inputs=[WorkflowInput("Customer", "Input data file")],
        outputs=[WorkflowOutput("Print_PS", "Output")],
        param_inputs=[WorkflowParamInput("jobName", "ParamInput1", "String", "JobName")],
        cachers=[WorkflowCacher("CacherCC", "Use DataCacher")],
        external_workflows=[WorkflowExternal("ChildWfd")],
    )
    reads = []

    def fake_read(config, param_modules):
        reads.append((config.settings.template, list(param_modules), threading.current_thread() is threading.main_thread()))
        return info, None

    monkeypatch.setattr("inspirecli.gui_qt.window.session.read_workflow", fake_read)
    window = _read_window(qapp, tmp_path, monkeypatch)
    try:
        form = window.form
        form.wfd_read_bar.button.click()
        assert form.wfd_read_bar.button.text() == "⏳ Reading..."
        deadline = time.monotonic() + 5
        while not form.wfd_read_bar.button.isEnabled():
            assert time.monotonic() < deadline
            qapp.processEvents()
            time.sleep(0.01)
        window.flush_log()
        assert reads == [("D:/wfd/Statement.wfd", ["ParamInput1"], False)]
        assert form.inputs_editor.rows[0].name.values() == ["Customer"]
        assert form.cachers_editor.rows[0].name.values() == ["CacherCC"]
        assert form.external_workflows_editor.known_names == ["ChildWfd"]
        assert form.param_inputs_editor.rows[0].command.values() == ["jobName"]
        assert form.outputs_editor.rows[0].module.values() == ["Print_PS"]
        assert "CSV" not in form.outputs_editor.rows[0].file_type.values()  # an "Output": no Data types
        assert form.wfd_read_bar.status.text().startswith("✓ 1 cachers · 1 inputs")
        assert "⚠ Inputs not found in the workflow (check spelling): Customr" in window.log_lines()
    finally:
        window.close()


def test_read_from_wfd_needs_a_template(qapp, tmp_path, monkeypatch):
    warned = []
    monkeypatch.setattr("inspirecli.gui_qt.window.QMessageBox.warning", lambda *a, **_k: warned.append(a[2]))
    window = _read_window(qapp, tmp_path, monkeypatch, template="")
    try:
        window.read_workflow_info()
        assert warned == ["Fill in Settings > .wfd template first."]
        assert window.form.wfd_read_bar.button.isEnabled()
    finally:
        window.close()


# ------------------------------------------------------------ step 5d


def test_output_helpers():
    assert output_to_dict(" ", "PDF", "x.job", "", "") is None
    assert output_to_dict(" CC_Preview ", "(none)", " x.job ", "", "(default)") == {"moduleName": "CC_Preview", "config": "x.job"}
    assert output_to_dict("R", "CSV", "r.job", " r.csv ", "UTF-8") == {
        "moduleName": "R", "config": "r.job", "fileType": "CSV", "filename": "r.csv", "dataCodec": "UTF-8",
    }
    assert file_type_choices("Data Output")[0] == "(none)"
    assert "PDF" not in file_type_choices("Data Output")
    assert file_type_mismatch("R", "Data Output", "PDF") == "R: PDF is not a Data Output type"
    assert file_type_mismatch("R", None, "PDF") is None  # kind unknown: anything goes
    assert file_type_mismatch("R", "Data Output", "(none)") is None


OUTPUTS = [
    {"moduleName": "CC_Preview", "config": "${path.jobConfig}/gen-pdf.job", "fileType": "PDF", "filename": "p.pdf"},
    {"moduleName": "CC_ReturnFile", "config": "${path.jobConfig}/csv.job", "fileType": "CSV", "dataCodec": "UTF-8"},
    {"moduleName": "Plain", "config": "plain.job"},
]


def test_outputs_load_reorder_and_read_back(qapp):
    editor = OutputsEditor()
    editor.load(OUTPUTS)
    assert editor.to_list() == OUTPUTS
    editor.move_row(editor.rows[2], -1)
    editor.add_row()  # no module: skipped
    assert [item["moduleName"] for item in editor.to_list()] == ["CC_Preview", "Plain", "CC_ReturnFile"]


def test_codec_only_shows_for_a_data_output_type_and_is_kept(qapp):
    editor = OutputsEditor()
    editor.load(OUTPUTS)
    pdf, csv, _plain = editor.rows
    assert csv.codec.isVisibleTo(editor) and not pdf.codec.isVisibleTo(editor)
    csv.file_type.set_text("PDF")
    csv.file_type.chosen.emit("PDF")
    assert not csv.codec.isVisibleTo(editor)
    assert editor.to_list()[1]["dataCodec"] == "UTF-8"  # kept while hidden


def test_hand_edited_codec_is_not_reset(qapp):
    editor = OutputsEditor()
    editor.load([{"moduleName": "R", "config": "r.job", "fileType": "CSV", "dataCodec": "TIS-620"}])
    assert editor.to_list()[0]["dataCodec"] == "TIS-620"


def test_file_types_follow_the_kind_and_a_saved_type_is_never_changed(qapp):
    editor = OutputsEditor()
    editor.load([
        {"moduleName": "CC_ReturnFile", "config": "a.job", "fileType": "PDF"},  # wrong for a Data Output
        {"moduleName": "CC_Preview", "config": "b.job", "fileType": "PDF"},
    ])
    editor.set_known_outputs(["CC_Preview", "CC_ReturnFile"], {"CC_Preview": "Output", "CC_ReturnFile": "Data Output"})
    wrong, right = editor.rows
    assert "CSV" in wrong.file_type.values() and wrong.file_type.text() == "PDF"  # kept, listed after the fitting ones
    assert "CSV" not in right.file_type.values()
    assert editor.file_type_mismatches() == ["CC_ReturnFile: PDF is not a Data Output type"]
    assert editor.to_list()[0]["fileType"] == "PDF"  # Save keeps it

    right.module.set_text("CC_ReturnFile")
    right.module.chosen.emit("CC_ReturnFile")  # picked from the list: a type that no longer fits is cleared
    assert right.file_type.text() == "(none)"


def test_job_config_picker_writes_the_placeholder(qapp, tmp_path, monkeypatch):
    jobs = tmp_path / "job-config"
    jobs.mkdir()
    editor = OutputsEditor(get_job_config_dir=lambda: str(jobs))
    row = editor.add_row("CC_Preview")
    starts = []
    monkeypatch.setattr(
        "inspirecli.gui_qt.editors.ask_path",
        lambda _p, _kind, _t, start, _f: starts.append(start) or str(jobs / "gen-pdf.job"),
    )
    editor.pick_job_config(row)
    assert starts == [str(jobs)]
    assert row.config.text() == "${path.jobConfig}/gen-pdf.job"


def test_external_tools_paste_command_adds_a_row(qapp, monkeypatch):
    editor = ExternalToolsEditor()
    assert editor.paste_button.text() == "Paste command"
    QApplication.clipboard().setText("[Console]::OutputEncoding = [Text.Encoding]::UTF8\n& 'C:\\t\\x.exe' split `\n  -i 'D:\\a b'\n")
    editor.paste_command()
    assert editor.to_list() == [{"path": "C:\\t\\x.exe", "arguments": 'split -i "D:\\a b"'}]


def test_external_tools_paste_command_reports_what_it_cannot_read(qapp, monkeypatch):
    shown = []
    monkeypatch.setattr("inspirecli.gui_qt.editors.QMessageBox.warning", lambda _p, _t, text: shown.append(text))
    editor = ExternalToolsEditor()
    QApplication.clipboard().setText("& a.exe\n& b.exe")
    editor.paste_command()
    assert editor.rows == []
    assert "more than one" in shown[0]
    QApplication.clipboard().setText("& a.exe -o $env:TEMP")
    editor.paste_command()
    assert editor.to_list() == [{"path": "a.exe", "arguments": "-o $env:TEMP"}]
    assert "variable" in shown[1]
