"""Port of InspireServiceTest.kt."""

from unittest.mock import MagicMock, patch

import pytest

from inspirecli.app_config import IcmConfig, ParamInputEntry
from inspirecli.inspire_service import create_batch_command, run_production
from inspirecli.output_file_type import DataOutputFileType, OutputFileType, resolve_output_type


def _fake_process(lines=(), returncode=0):
    """MagicMock Popen result usable as a context manager (`with Popen(...) as p`).

    __exit__ must return False explicitly - a MagicMock's default return
    value is truthy, which would silently swallow exceptions raised inside
    the `with` block.
    """
    process = MagicMock()
    process.__enter__.return_value = process
    process.__exit__.return_value = False
    # InspireCLI output arrives as bytes (decoded per line by console_text).
    process.stdout = iter([line.encode("utf-8") if isinstance(line, str) else line for line in lines])
    process.wait.return_value = returncode
    return process

def _contains_subsequence(command, a, b) -> bool:
    if a not in command:
        return False
    i = command.index(a)
    return i + 1 < len(command) and command[i + 1] == b


def test_pdf_output_includes_the_e_flag():
    command = create_batch_command(
        wfd_path="template.wfd",
        output_name="AllOutput",
        output_filename="%f.%e",
        config_path="GenFile.job",
        inputs={},
        param_inputs=[],
        output_type=OutputFileType.PDF,
        working_path="work",
    )

    i = command.index("-e")
    assert command[i : i + 2] == ["-e", "PDF"]
    assert '"AllOutput"' in command


def _data_command(output_type):
    return create_batch_command(
        wfd_path="template.wfd", output_name="VatErrReport", output_filename=None, config_path="gen-data.job",
        inputs={}, param_inputs=[], output_type=output_type, working_path="work",
    )


def test_data_output_csv_passes_dataoutputtype_not_e():
    """Nov 2026: CSV chosen in the GUI but an .xlsx written - nothing told
    InspireCLI the data output type."""
    command = _data_command(DataOutputFileType.CSV)
    assert command[command.index("-dataoutputtype") + 1] == "CSV"
    assert "-e" not in command


@pytest.mark.parametrize(
    ("output_type", "value"),
    [
        (DataOutputFileType.CSV, "CSV"), (DataOutputFileType.FLAT, "FLAT"), (DataOutputFileType.PURE_FLAT, "PureFlat"),
        (DataOutputFileType.NULL, "Null"), (DataOutputFileType.TSD, "TSD"), (DataOutputFileType.XML, "XML"),
        (DataOutputFileType.XLSX, "XLSX"), (DataOutputFileType.JSON, "JSON"),
        (DataOutputFileType.DEFINITION_IN_JSON, "DefinitionInJSON"), (DataOutputFileType.ESD, "ESD"),
    ],
)
def test_every_data_output_type_is_passed(output_type, value):
    command = _data_command(output_type)
    assert command[command.index("-dataoutputtype") + 1] == value
    assert "-e" not in command


@pytest.mark.parametrize(
    ("output_type", "engine"),
    [
        (OutputFileType.AFP, "AFP"), (OutputFileType.PS2, "PS2"), (OutputFileType.PS3, "PS3"),
        (OutputFileType.DOCX, "Docx"), (OutputFileType.IMAGE, "Image"), (OutputFileType.TNO, "InspireNative"),
        (OutputFileType.PDF, "PDF"), (OutputFileType.PDF_FIXED, "PDFFix"),
        (OutputFileType.RASTER, "Raster"), (OutputFileType.TEXT, "Text"),
    ],
)
def test_every_output_engine_is_passed_with_e(output_type, engine):
    command = _data_command(output_type)
    assert command[command.index("-e") + 1] == engine
    assert "-dataoutputtype" not in command


def test_data_output_json_passes_dataoutputtype_not_e():
    command = create_batch_command(
        wfd_path="template.wfd",
        output_name="JsonTransDataOutput",
        output_filename=None,
        config_path="JsonTransDataOutput.job",
        inputs={},
        param_inputs=[],
        output_type=DataOutputFileType.JSON,
        working_path="work",
    )

    assert "-e" not in command
    assert command[command.index("-dataoutputtype") + 1] == "JSON"


def test_null_output_type_does_not_include_the_e_flag_regression():
    # The original Groovy buildCommand() used `if (!(outputType instanceof DataOutputFileType))`.
    # For outputType == null that condition is true, so it went on to evaluate
    # `outputType.flag` -> NullPointerException. This pins down the fixed behaviour:
    # a null/unresolved file type just means no `-e` flag.
    command = create_batch_command(
        wfd_path="template.wfd",
        output_name="SomeOutput",
        output_filename=None,
        config_path="Some.job",
        inputs={},
        param_inputs=[],
        output_type=None,
        working_path="work",
    )

    assert "-e" not in command


def test_dif_inputs_and_param_inputs_are_rendered_as_expected_flags():
    command = create_batch_command(
        wfd_path="template.wfd",
        output_name="Out",
        output_filename=None,
        config_path="Out.job",
        inputs={"PostFunction": "PostFunction.txt"},
        param_inputs=[ParamInputEntry("ParamInput1", "InputPath", "/data")],
        output_type=None,
        working_path="work",
    )

    assert _contains_subsequence(command, "-difPostFunction", '"PostFunction.txt"')
    assert _contains_subsequence(command, "-InputPathParamInput1", '"/data"')


def test_resolve_output_type_falls_back_from_output_file_type_to_data_output_file_type():
    assert resolve_output_type("PDF") == OutputFileType.PDF
    assert resolve_output_type("JSON") == DataOutputFileType.JSON
    assert resolve_output_type("NOT_A_REAL_TYPE") is None
    assert resolve_output_type(None) is None
    assert resolve_output_type("") is None


def test_run_production_passes_unquoted_argv_to_subprocess():
    # Regression test for a real Windows bug: run_production used to wrap every
    # argument in literal `"..."` quotes (copy-pasted from create_batch_command,
    # where that quoting genuinely belongs - see its docstring). subprocess
    # already treats each list element as one distinct OS argument, so adding
    # quote characters *inside* the string corrupts it - on Windows this made
    # `CreateProcess` fail to resolve "C:/Program Files/.../InspireCLI.exe"
    # (quotes included) and raise `PermissionError: [WinError 5] Access is
    # denied`. This test pins down the fix: no argument should contain a `"`.
    fake_process = _fake_process()
    fake_process.wait.return_value = 0

    with patch("inspirecli.inspire_service.subprocess.Popen", return_value=fake_process) as mock_popen:
        run_production(
            inspire_path="C:/Program Files/Quadient/Inspire Designer 14.0/InspireCLI.exe",
            multi_text="C:/work/commands.txt",
            inspire_log_path="C:/logs",
            icm=IcmConfig(server="1.2.3.4", user="u", password="p"),
        )

    command = mock_popen.call_args.args[0]
    assert command[0] == "C:/Program Files/Quadient/Inspire Designer 14.0/InspireCLI.exe"
    assert all('"' not in arg for arg in command), command


def test_run_production_hides_console_window_on_windows():
    # Regression test: launched plainly, InspireCLI.exe (a console app) pops
    # open a visible black console window even though the GUI itself is
    # windowed (console=False in build_exe.spec). On Windows, run_production
    # must pass creationflags=subprocess.CREATE_NO_WINDOW so no window ever
    # appears; on other platforms that flag doesn't exist, so it must be
    # omitted there instead of raising.
    #
    # subprocess.CREATE_NO_WINDOW only exists on Windows builds of Python, so
    # this test patches it into place (create=True) to run on any platform -
    # 0x08000000 is its real, documented value on Windows.
    fake_process = _fake_process()
    fake_process.wait.return_value = 0

    with patch("inspirecli.inspire_service.subprocess.Popen", return_value=fake_process) as mock_popen, \
         patch("inspirecli.inspire_service.sys.platform", "win32"), \
         patch("inspirecli.inspire_service.subprocess.CREATE_NO_WINDOW", 0x08000000, create=True):
        run_production(
            inspire_path="C:/Program Files/Quadient/Inspire Designer 14.0/InspireCLI.exe",
            multi_text="C:/work/commands.txt",
            inspire_log_path="C:/logs",
            icm=IcmConfig(server="1.2.3.4", user="u", password="p"),
        )

    kwargs = mock_popen.call_args.kwargs
    assert kwargs.get("creationflags") == 0x08000000


def test_run_production_includes_icm_flags_by_default():
    # IcmConfig.use_icm defaults to True, so a config that never set
    # "useIcm" (or explicitly ticked "Use ICM" in the GUI) behaves exactly
    # like every version before this option existed.
    fake_process = _fake_process()
    fake_process.wait.return_value = 0

    with patch("inspirecli.inspire_service.subprocess.Popen", return_value=fake_process) as mock_popen:
        run_production(
            inspire_path="InspireCLI.exe",
            multi_text="commands.txt",
            inspire_log_path="logs",
            icm=IcmConfig(server="1.2.3.4", user="u", password="p"),
        )

    command = mock_popen.call_args.args[0]
    assert _contains_subsequence(command, "-icmaddress", "1.2.3.4")
    assert _contains_subsequence(command, "-icmuser", "u")
    assert _contains_subsequence(command, "-icmpassword", "p")


def test_run_production_omits_all_icm_flags_when_use_icm_is_false():
    # "Use ICM" unticked (GUI) / icm.useIcm: false (config.yaml) - some setups
    # run entirely off a local .wfd template with no ICM server involved, so
    # none of the -icm... flags should reach InspireCLI at all.
    fake_process = _fake_process()
    fake_process.wait.return_value = 0

    with patch("inspirecli.inspire_service.subprocess.Popen", return_value=fake_process) as mock_popen:
        run_production(
            inspire_path="InspireCLI.exe",
            multi_text="commands.txt",
            inspire_log_path="logs",
            icm=IcmConfig(server="1.2.3.4", user="u", password="p", use_icm=False),
        )

    command = mock_popen.call_args.args[0]
    assert not any(arg.startswith("-icm") for arg in command), command
    # The rest of the command must still be built normally.
    assert command[0] == "InspireCLI.exe"
    assert _contains_subsequence(command, "-multiple", "commands.txt")
    assert "-logtime" in command


def test_run_production_omits_creationflags_on_non_windows():
    # On Linux/macOS, subprocess.CREATE_NO_WINDOW doesn't exist at all - make
    # sure run_production doesn't try to reference it there.
    fake_process = _fake_process()
    fake_process.wait.return_value = 0

    with patch("inspirecli.inspire_service.subprocess.Popen", return_value=fake_process) as mock_popen, \
         patch("inspirecli.inspire_service.sys.platform", "linux"):
        run_production(
            inspire_path="/opt/quadient/InspireCLI",
            multi_text="/work/commands.txt",
            inspire_log_path="/logs",
            icm=IcmConfig(server="1.2.3.4", user="u", password="p"),
        )

    assert "creationflags" not in mock_popen.call_args.kwargs


def test_run_production_never_crashes_on_undecodable_output_bytes():
    # Regression: Thai Windows decodes child output as cp874; an invalid byte
    # raised UnicodeDecodeError mid-run. Lines are now UTF-8 or the code page,
    # with U+FFFD for anything undecodable.
    seen = []
    fake_process = _fake_process(lines=["ไฟล์ทดสอบ\n".encode("cp874"), b"ok \xff\n", "UTF-8 ไทย\n".encode("utf-8")])
    with patch("inspirecli.inspire_service.subprocess.Popen", return_value=fake_process), \
         patch("inspirecli.console_text.fallback_encoding", return_value="cp874"):
        run_production(
            inspire_path="InspireCLI.exe",
            multi_text="commands.txt",
            inspire_log_path="logs",
            icm=IcmConfig(server="s", user="u", password="p", use_icm=False),
            on_output=seen.append,
        )
    assert seen == ["ไฟล์ทดสอบ", "ok \ufffd", "UTF-8 ไทย"]


def test_run_production_closes_the_process_even_if_the_output_callback_raises():
    fake_process = _fake_process(lines=["boom line\n"])

    def _explode(_line):
        raise RuntimeError("callback failed")

    icm = IcmConfig(server="s", user="u", password="p", use_icm=False)
    with patch("inspirecli.inspire_service.subprocess.Popen", return_value=fake_process):
        with pytest.raises(RuntimeError, match="callback failed"):
            run_production(
                inspire_path="InspireCLI.exe",
                multi_text="commands.txt",
                inspire_log_path="logs",
                icm=icm,
                on_output=_explode,
            )
    fake_process.__exit__.assert_called_once()


def test_run_streaming_returns_the_exit_code_and_every_line():
    import sys

    from inspirecli.inspire_service import run_streaming

    lines = []
    code = run_streaming([sys.executable, "-c", "print('a'); print('b'); raise SystemExit(3)"], lines.append)
    assert code == 3
    assert lines == ["a", "b"]


def test_run_streaming_ends_a_silent_process_when_asked_to_stop():
    import sys
    import time

    from inspirecli.inspire_service import run_streaming

    lines = []
    started = time.monotonic()
    code = run_streaming(
        [sys.executable, "-c", "import time; print('working', flush=True); time.sleep(30)"],
        lines.append,
        should_stop=lambda: 99 if lines else None,
    )
    assert code == 99
    assert lines == ["working"]
    assert time.monotonic() - started < 10


def test_run_production_raises_stopped_when_the_stop_event_is_set():
    import threading

    from inspirecli.inspire_service import ABORTED_BY_USER, ProductionStopped

    stop = threading.Event()
    stop.set()
    icm = IcmConfig(server="s", user="u", password="p", use_icm=False)
    with patch("inspirecli.inspire_service.run_streaming", side_effect=lambda cmd, fwd, should_stop: should_stop()):
        with pytest.raises(ProductionStopped) as raised:
            run_production(
                inspire_path="InspireCLI.exe",
                multi_text="commands.txt",
                inspire_log_path="logs",
                icm=icm,
                stop_event=stop,
            )
    assert raised.value.exit_code == ABORTED_BY_USER


def test_data_codec_goes_with_a_data_output_type_only():
    data = create_batch_command(
        wfd_path="t.wfd", output_name="Report", output_filename=None, config_path="gen-data.job", inputs={},
        param_inputs=[], output_type=DataOutputFileType.CSV, working_path="w", data_codec="windows-874-2000",
    )
    assert data[data.index("-datacodec") + 1] == '"windows-874-2000"'
    assert data.index("-datacodec") == data.index("-dataoutputtype") + 2
    pdf = create_batch_command(
        wfd_path="t.wfd", output_name="Print", output_filename=None, config_path="gen-pdf.job", inputs={},
        param_inputs=[], output_type=OutputFileType.PDF, working_path="w", data_codec="UTF-8",
    )
    assert "-datacodec" not in pdf
