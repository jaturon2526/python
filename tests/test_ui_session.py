"""ui_core.session: Generate / Read from .wfd / Formatter Test logic that any
screen runs on a worker thread (no window needed)."""

import threading
from unittest.mock import patch

import pytest

from inspirecli.inspire_service import (
    WorkflowCacher,
    WorkflowInfo,
    WorkflowInput,
    WorkflowOutput,
    WorkflowParamInput,
)
from inspirecli.ips_client import FormatterStatus
from inspirecli.runner import GenerationResult
from inspirecli.ui_core import session

TREE = {
    "settings": {"inspireLog": "l", "commandLine": "c", "temp": "t", "template": "vcs://Work/A/main.wfd"},
    "tools": {"inspireCLI": "InspireCLI.exe", "inspirePSCLI": "${path.input}/InspirePSCLI.exe"},
    "path": {"input": "D:/in", "output": "o", "jobConfig": "j"},
    "icm": {"server": "s", "user": "u", "password": "p", "preferredBranches": "Develop"},
}


def _logs():
    lines = []
    return lines, lambda message, level: lines.append((message, level))


def test_format_elapsed():
    assert session.format_elapsed(0) == "00:00"
    assert session.format_elapsed(174.9) == "02:54"


def test_generate_returns_the_result_and_passes_the_stop_event(tmp_path):
    stop = threading.Event()
    expected = GenerationResult(True, "ok")
    with patch("inspirecli.ui_core.session.run_generate", return_value=expected) as run:
        assert session.generate(tmp_path / "c.yaml", lambda *_: None, stop) is expected
    assert run.call_args.kwargs["stop_event"] is stop


def test_generate_without_a_config_or_with_a_crash_logs_and_returns_none(tmp_path):
    lines, log = _logs()
    assert session.generate(None, log, threading.Event()) is None
    with patch("inspirecli.ui_core.session.run_generate", side_effect=RuntimeError("kaboom")):
        assert session.generate(tmp_path / "c.yaml", log, threading.Event()) is None
    assert [level for _, level in lines] == ["ERROR", "ERROR"]
    assert "kaboom" in lines[1][0]


def test_prepare_workflow_read_logs_what_is_opened():
    lines, log = _logs()
    config = session.prepare_workflow_read(TREE, log)
    assert config.settings.template == "vcs://Work/A/main.wfd"
    assert lines[0] == ("Reading inputs/params/outputs from: vcs://Work/A/main.wfd", "INFO")
    assert any("opened as" in message for message, _ in lines)


def test_prepare_workflow_read_warns_about_a_pinned_version():
    tree = {**TREE, "settings": {**TREE["settings"], "template": "vcs:V:7://Work/A/main.wfd"}}
    lines, log = _logs()
    session.prepare_workflow_read(tree, log)
    assert lines[-1][1] == "WARNING"
    assert "pinned to ICM version 7" in lines[-1][0]


def test_prepare_workflow_read_refuses_an_unfinished_form():
    with pytest.raises(session.WorkflowReadRefused) as error:
        session.prepare_workflow_read({**TREE, "settings": {**TREE["settings"], "template": " "}}, lambda *_: None)
    assert error.value.warning is True
    with pytest.raises(session.WorkflowReadRefused) as error:
        session.prepare_workflow_read({"settings": {"template": "${nope}"}}, lambda *_: None)
    assert error.value.warning is False


def test_read_workflow_catches_everything():
    config = session.prepare_workflow_read(TREE, lambda *_: None)
    with patch("inspirecli.ui_core.session.read_workflow_info", side_effect=ValueError("bad")):
        info, error = session.read_workflow(config)
    assert info is None
    assert error == "Unexpected error: bad"


def test_workflow_read_report_lists_the_workflow_and_flags_unknown_names():
    info = WorkflowInfo(
        inputs=[WorkflowInput("PostFunction", "Script file")],
        outputs=[WorkflowOutput("Print_PS", "Output")],
        param_inputs=[WorkflowParamInput("jobName", "ParamInput1", "String", "Job name")],
        cachers=[WorkflowCacher("C9", "")],
    )
    configured = session.ConfiguredNames(
        cachers=["C9", "C10"], inputs=["PostFunction"], external_workflows=["Child"],
        param_inputs=[("jobName", "ParamInput1"), ("other", "ParamInput2")], outputs=["Print_PS"],
    )
    summary, lines = session.workflow_read_report(info, configured)
    assert summary == "✓ 1 cachers · 1 inputs · 0 ext · 1 params · 1 outputs"
    assert ("    C9  (Bool)", "INFO") in lines
    assert ("    jobName  [ParamInput1]  String Job name", "INFO") in lines
    warnings = [message for message, level in lines if level == "WARNING"]
    assert warnings == [
        "⚠ Cachers not found in the workflow (check spelling): C10",
        "⚠ External workflows not found in the workflow (check spelling): Child",
        "⚠ Param inputs not found in the workflow (check spelling): otherParamInput2",
    ]


@pytest.mark.parametrize(
    ("ready", "reachable", "kind"), [(True, True, "ok"), (False, True, "warn"), (False, False, "error")]
)
def test_formatter_status_kind(ready, reachable, kind):
    status = type("S", (), {"ready": ready, "reachable": reachable})()
    assert session.formatter_status_kind(status) == kind


def test_check_formatter_row_resolves_the_pscli_path_and_reports():
    status = FormatterStatus(True, False, "http", 4, 4, 2)  # answers, not ready
    with patch("inspirecli.ui_core.session.check_formatter", return_value=status) as check:
        result = session.check_formatter_row({"name": "IPS-1", "host": "127.0.0.1"}, TREE)
    assert check.call_args.kwargs["pscli_path"] == "D:/in/InspirePSCLI.exe"
    assert result.kind == "warn"
    assert result.log_line[1] == "WARNING"


def test_check_formatter_row_reports_a_bad_row_without_checking():
    with patch("inspirecli.ui_core.session.check_formatter") as check:
        result = session.check_formatter_row({"name": "x"}, TREE)
    check.assert_not_called()
    assert result.kind == "error"
    assert result.log_line is None
