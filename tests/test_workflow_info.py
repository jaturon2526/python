"""Tests for reading module outputs from a workflow via `InspireCLI <wfd> -h`
(inspire_service.parse_workflow_outputs / list_workflow_outputs) and the GUI
worker hand-off that feeds the Outputs moduleName dropdowns.
"""

import queue
import subprocess
from unittest.mock import patch

import pytest

from inspirecli.app_config import IcmConfig
from inspirecli.config_loader import config_from_raw_tree
from inspirecli.inspire_service import (
    WorkflowInfo,
    WorkflowInput,
    WorkflowInspectError,
    WorkflowOutput,
    WorkflowParamInput,
    build_help_command,
    parse_workflow_inputs,
    parse_workflow_param_inputs,
    parse_workflow_outputs,
    read_workflow_info,
)

# Trimmed from a real InspireCLI R17 SP5 `-h` run (password removed).
REAL_HELP_TEXT = """\
Inspire Designer Console R17 SP5 Factory System
Net license (10.0.0.20)
Logged-in to server 10.0.0.10:30353.
Opening workflow vcs://Work/1_DIGITAL (ACME)/ACME BANK/ACME-BANK-Statement/PROGRAM/ACME-BANK-Statement.wfd version 26 5.10.2026  8:24:11.540.

Workflow parameters:
-InputPathParamInput1
  InputPath
-jobNameParamInput1 String
  JobName
-difPostFunction Location
  Script file
-difOMRFunction Location
  Script file
-difDataInput1 Location
  Input data file
-diUseRangeForProductionDataInput1 Bool
  Use range for Production
-diStartRecordDataInput1 Int
  Start record
-diflogBalance Location
  Script file
-dofRP01.1_ADV_Output String
  File modifier string
-importiaattributes String
  IA attributes file
-externalscriptroot
  External script root

Outputs:
Print_PS (Output)
AllOutput (Output)
RP00_FileChecker (Output)
JsonTransDataOutput (Data Output)

"""

ICM = IcmConfig(server="1.2.3.4", user="ips", password="s3cret-pw")


def test_parses_the_outputs_section_of_a_real_help_text():
    assert parse_workflow_outputs(REAL_HELP_TEXT) == [
        WorkflowOutput("Print_PS", "Output"),
        WorkflowOutput("AllOutput", "Output"),
        WorkflowOutput("RP00_FileChecker", "Output"),
        WorkflowOutput("JsonTransDataOutput", "Data Output"),
    ]


def test_parameter_lines_mentioning_output_are_not_mistaken_for_outputs():
    # "-dofRP01.1_ADV_Output" lives under "Workflow parameters:", not "Outputs:".
    names = [o.name for o in parse_workflow_outputs(REAL_HELP_TEXT)]
    assert "RP01.1_ADV_Output" not in " ".join(names)


def test_handles_windows_line_endings_and_names_with_spaces():
    text = "Outputs:\r\nMy Output 1 (Output)\r\nData Out (Data Output)\r\n"
    assert parse_workflow_outputs(text) == [
        WorkflowOutput("My Output 1", "Output"),
        WorkflowOutput("Data Out", "Data Output"),
    ]


@pytest.mark.parametrize("text", ["", "Login failed.\n", "Outputs:\n\n"])
def test_no_outputs_section_gives_an_empty_list(text):
    assert parse_workflow_outputs(text) == []


def test_help_command_matches_the_manual_invocation():
    assert build_help_command("InspireCLI.exe", "vcs://Work/A B/x.wfd", ICM) == [
        "InspireCLI.exe",
        "-icmaddress", "1.2.3.4",
        "-icmuser", "ips",
        "-icmpassword", "s3cret-pw",
        "vcs://Work/A B/x.wfd",
        "-h",
    ]


def test_icm_filters_are_never_global_flags_and_empty_ones_add_nothing():
    # Branch / approval state now travel in the vcs path (icm_location_path),
    # never as -icmpreferredbranches / -icmapprovalstates. Regression kept:
    # an *empty* approval state must not become a filter (it matched no
    # version: "Cannot open file vcs://...").
    blank = IcmConfig(server="s", user="u", password="p", approval_state="", preferred_branches="  ")
    command = build_help_command("InspireCLI.exe", "vcs://W/x.wfd", blank)
    assert "-icmapprovalstates" not in command
    assert "-icmpreferredbranches" not in command
    assert command[-2] == "vcs://W/x.wfd"

    approved = IcmConfig(server="s", user="u", password="p", approval_state="Approved")
    command = build_help_command("InspireCLI.exe", "vcs://W/x.wfd", approved)
    assert "-icmapprovalstates" not in command
    assert command[-2] == "vcs:S:Approved//W/x.wfd"


def test_help_command_without_icm_has_no_icm_flags():
    local = IcmConfig(server="s", user="u", password="p", use_icm=False)
    assert build_help_command("InspireCLI.exe", "C:/t.wfd", local) == ["InspireCLI.exe", "C:/t.wfd", "-h"]


def _completed(stdout, returncode=0):
    # Captured as bytes, decoded by console_text.decode_console_text.
    data = stdout.encode("utf-8") if isinstance(stdout, str) else stdout
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=data)


def test_read_workflow_info_runs_inspirecli_once_and_parses_inputs_and_outputs():
    with patch("inspirecli.inspire_service.subprocess.run", return_value=_completed(REAL_HELP_TEXT)) as run:
        info = read_workflow_info("InspireCLI.exe", "x.wfd", ICM, timeout_seconds=42)

    run.assert_called_once()
    assert [o.name for o in info.outputs] == ["Print_PS", "AllOutput", "RP00_FileChecker", "JsonTransDataOutput"]
    assert [i.name for i in info.inputs] == ["PostFunction", "OMRFunction", "DataInput1", "logBalance"]
    kwargs = run.call_args.kwargs
    assert kwargs["timeout"] == 42
    assert "text" not in kwargs  # bytes, decoded by console_text (UTF-8 or the code page)
    assert kwargs["stdin"] is subprocess.DEVNULL
    assert "shell" not in kwargs


def test_failure_reports_inspirecli_output_but_never_the_password():
    with patch(
        "inspirecli.inspire_service.subprocess.run",
        return_value=_completed("Logging in...\nError: ICM login failed.\n", returncode=3),
    ):
        with pytest.raises(WorkflowInspectError) as excinfo:
            read_workflow_info("InspireCLI.exe", "x.wfd", ICM)

    message = str(excinfo.value)
    assert "ICM login failed" in message
    assert "exit code 3" in message
    assert "s3cret-pw" not in message


def test_timeout_and_missing_exe_become_workflow_inspect_errors():
    with patch(
        "inspirecli.inspire_service.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="x", timeout=5),
    ):
        with pytest.raises(WorkflowInspectError, match="did not finish within 5s"):
            read_workflow_info("InspireCLI.exe", "x.wfd", ICM, timeout_seconds=5)

    with patch("inspirecli.inspire_service.subprocess.run", side_effect=FileNotFoundError("nope")):
        with pytest.raises(WorkflowInspectError, match="Could not start InspireCLI"):
            read_workflow_info("missing.exe", "x.wfd", ICM)


def test_config_from_raw_tree_resolves_placeholders_from_the_unsaved_form():
    raw = {
        "settings": {"inspireLog": "l", "commandLine": "c", "temp": "t", "template": "${path.input}/T.wfd"},
        "tools": {"inspireCLI": "InspireCLI.exe"},
        "path": {"input": "vcs://Work", "output": "o", "jobConfig": "j"},
        "icm": {"server": "s", "user": "u", "password": "p"},
    }
    assert config_from_raw_tree(raw).settings.template == "vcs://Work/T.wfd"


# ------------------------------------------------------------- GUI hand-off

class _FakeApp:
    """Binds the real worker method onto a stub; Tk must never be touched."""

    def __init__(self):
        self._ui_queue = queue.Queue()

    def after(self, *_args, **_kwargs):  # pragma: no cover - must never run
        raise AssertionError("worker thread called Tk after() - not thread-safe")


def _run_worker(**patch_kwargs):
    from inspirecli.gui import InspireCliApp

    app = _FakeApp()
    received = {}
    app._on_workflow_read = lambda info, error: received.update(info=info, error=error)
    config = config_from_raw_tree(
        {
            "settings": {"inspireLog": "l", "commandLine": "c", "temp": "t", "template": "T.wfd"},
            "tools": {"inspireCLI": "InspireCLI.exe"},
            "path": {"input": "i", "output": "o", "jobConfig": "j"},
            "icm": {"server": "s", "user": "u", "password": "p"},
        }
    )
    with patch("inspirecli.ui_core.session.read_workflow_info", **patch_kwargs):
        InspireCliApp._read_workflow_thread(app, config)

    assert received == {}  # nothing ran on the worker thread itself
    app._ui_queue.get_nowait()()  # what the main-thread poller does
    return received


def test_worker_hands_workflow_info_to_the_main_thread():
    info = WorkflowInfo(inputs=[WorkflowInput("PostFunction", "Script file")], outputs=[WorkflowOutput("Print_PS", "Output")])
    assert _run_worker(return_value=info) == {"info": info, "error": None}


def test_worker_hands_errors_to_the_main_thread():
    received = _run_worker(side_effect=WorkflowInspectError("ICM login failed"))
    assert received == {"info": None, "error": "ICM login failed"}


# ------------------------------------------------------------- -dif inputs

def test_parses_only_dif_parameters_as_inputs_with_their_description():
    assert parse_workflow_inputs(REAL_HELP_TEXT) == [
        WorkflowInput("PostFunction", "Script file"),
        WorkflowInput("OMRFunction", "Script file"),
        WorkflowInput("DataInput1", "Input data file"),
        WorkflowInput("logBalance", "Script file"),
    ]


def test_di_options_and_other_parameters_are_not_inputs():
    names = [i.name for i in parse_workflow_inputs(REAL_HELP_TEXT)]
    assert not any(n.startswith(("UseRange", "StartRecord")) for n in names)
    assert "ParamInput1" not in " ".join(names)


def test_inputs_ignore_dif_lines_outside_the_parameters_section():
    text = "-difBefore Location\n  x\nWorkflow parameters:\n-difA Location\n  Script file\n\nOutputs:\n-difAfter Location\n"
    assert parse_workflow_inputs(text) == [WorkflowInput("A", "Script file")]


def test_inputs_handle_windows_line_endings():
    text = "Workflow parameters:\r\n-difDataInput1 Location\r\n  Input data file\r\n"
    assert parse_workflow_inputs(text) == [WorkflowInput("DataInput1", "Input data file")]


# ------------------------------------------------------- ParamInput params

PARAMS_HELP_TEXT = """\
Workflow parameters:
-InputPathParamInput1
  InputPath
-jobNameParamInput1 String
  JobName
-Split4PParamInput1 Real
  Split_4Page
-dataParamInputFolderParamInput2 String
  DataFolder
-useerrorrecoveringRP01_PreReconcileSummary Bool
  Use error recovering
-difPostFunction Location
  Script file
-dofRP01.1_ADV_Output String
  File modifier string
-modeParams String
  Mode
-importiaattributes String
  IA attributes file

Outputs:
Print_PS (Output)
"""


def test_parses_paraminput_flags_into_command_module_type_and_label():
    assert parse_workflow_param_inputs(PARAMS_HELP_TEXT) == [
        WorkflowParamInput("InputPath", "ParamInput1", "", "InputPath"),
        WorkflowParamInput("jobName", "ParamInput1", "String", "JobName"),
        WorkflowParamInput("Split4P", "ParamInput1", "Real", "Split_4Page"),
        WorkflowParamInput("dataParamInputFolder", "ParamInput2", "String", "DataFolder"),
    ]


def test_custom_module_names_from_the_config_are_recognised_too():
    params = parse_workflow_param_inputs(PARAMS_HELP_TEXT, module_names=["Params", "ParamInput1"])
    assert WorkflowParamInput("mode", "Params", "String", "Mode") in params


def test_dif_dof_and_per_module_options_are_not_param_inputs():
    flags = [p.command + p.module for p in parse_workflow_param_inputs(PARAMS_HELP_TEXT)]
    assert not any(f.startswith(("dif", "dof", "useerrorrecovering", "importia")) for f in flags)


def test_read_workflow_info_passes_config_module_names_to_the_param_parser():
    with patch("inspirecli.inspire_service.subprocess.run", return_value=_completed(PARAMS_HELP_TEXT)):
        info = read_workflow_info("InspireCLI.exe", "x.wfd", ICM, param_modules=["Params"])
    assert ("mode", "Params") in [(p.command, p.module) for p in info.param_inputs]


def test_output_lines_with_parentheses_in_the_name_and_junk_lines():
    from inspirecli.inspire_service import parse_workflow_outputs

    text = "Outputs:\n  SUMMARY_REPORT(%f.%e) (Output)\n  Data_X (Data Output)\n(Output)\n"
    names = [(o.name, o.kind) for o in parse_workflow_outputs(text)]
    assert names == [("SUMMARY_REPORT(%f.%e)", "Output"), ("Data_X", "Data Output")]


def test_output_line_parsing_stays_fast_on_a_long_line():
    import time

    from inspirecli.inspire_service import parse_workflow_outputs

    started = time.monotonic()
    parse_workflow_outputs("Outputs:\n" + "a" + " " * 50_000 + "(x\n")
    assert time.monotonic() - started < 1


def test_output_line_rules():
    from inspirecli.inspire_service import parse_workflow_outputs

    def names(line):
        return [o.name for o in parse_workflow_outputs(f"Outputs:\n{line}\n")]

    assert names("Print_PS (Output)") == ["Print_PS"]
    assert names("Print_PS(Output)") == []  # needs a space before "("
    assert names("Report (Foo)") == []  # kind must end with Output
    assert names("Report (a) Output)") == []  # unbalanced
