"""Tests for external_tools.run_external_tool - the generic "run whatever
program the user pointed at" runner used by runner.generate()'s "External
tools" step. subprocess.Popen is mocked throughout, same approach as
test_inspire_service.py's coverage of run_production.
"""

import io
import signal
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

from inspirecli.external_tools import ExternalToolTimeoutError, run_external_tool

# The process-group kill path (os.killpg / signal.SIGKILL / start_new_session)
# only exists on POSIX - those names are missing entirely on Windows.
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="POSIX process-group code path")


def _mock_process(lines, returncode):
    process = MagicMock()
    # Output arrives as bytes (decoded per line by console_text).
    process.stdout = io.BytesIO("".join(lines).encode("utf-8"))
    process.wait.return_value = returncode
    return process


def test_combines_path_and_arguments_into_one_shell_command():
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process([], 0)
        run_external_tool("C:/Program Files/tool.exe", "-flag value")

    args, kwargs = mock_popen.call_args
    assert args[0] == '"C:/Program Files/tool.exe" -flag value'
    assert kwargs["shell"] is True


def test_empty_arguments_does_not_leave_trailing_whitespace():
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process([], 0)
        run_external_tool("cmd.exe", "")

    args, _ = mock_popen.call_args
    assert args[0] == '"cmd.exe"'


def test_streams_each_output_line_to_the_callback():
    lines_seen = []
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process(["line one\n", "line two\n"], 0)
        exit_code = run_external_tool("tool.exe", "", on_output=lines_seen.append)

    assert lines_seen == ["line one", "line two"]
    assert exit_code == 0


def test_returns_the_process_exit_code():
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process([], 3)
        exit_code = run_external_tool("tool.exe", "")

    assert exit_code == 3


def test_works_with_no_on_output_callback_given():
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process(["a line\n"], 0)
        # Must not raise just because on_output was never passed.
        exit_code = run_external_tool("tool.exe", "-x")

    assert exit_code == 0


def test_stdin_is_always_closed_not_inherited():
    # Regression test: a tool entry that's really just a bare shell with
    # nothing to run (e.g. path: cmd.exe with an arguments value that forgot
    # the leading /c) opens an interactive prompt that would otherwise sit
    # forever waiting for keyboard input that can never arrive from this GUI.
    # Closing stdin makes that prompt hit EOF and exit immediately instead.
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process([], 0)
        run_external_tool("cmd.exe", "echo test")

    _, kwargs = mock_popen.call_args
    assert kwargs["stdin"] == subprocess.DEVNULL


def test_no_timeout_by_default_waits_unconditionally():
    # timeout_seconds left unset - process.wait() must be called with
    # timeout=None, i.e. block for as long as the process actually takes,
    # exactly like every config.yaml saved before this option existed.
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process([], 0)
        run_external_tool("tool.exe", "")

    process = mock_popen.return_value
    process.wait.assert_called_once_with(timeout=None)


def test_timeout_seconds_is_passed_through_to_the_process_wait_call():
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process([], 0)
        run_external_tool("tool.exe", "", timeout_seconds=30)

    process = mock_popen.return_value
    process.wait.assert_called_once_with(timeout=30)


@posix_only
def test_a_process_that_never_finishes_is_killed_and_raises_a_timeout_error():
    # Not Windows in this test environment - _kill_process_tree's POSIX path
    # (os.killpg on the process's own group) is what must be used to
    # actually stop it, rather than leaving it (or an orphaned child of it)
    # running in the background - see that function's docstring for why
    # killing only the top PID isn't reliably enough on POSIX.
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen, patch(
        "inspirecli.external_tools.os.getpgid", return_value=999
    ) as mock_getpgid, patch("inspirecli.external_tools.os.killpg") as mock_killpg:
        process = _mock_process([], 0)
        process.pid = 12345
        process.wait.side_effect = subprocess.TimeoutExpired(cmd="stuck.exe", timeout=5)
        mock_popen.return_value = process

        with pytest.raises(ExternalToolTimeoutError):
            run_external_tool("stuck.exe", "", timeout_seconds=5)

    mock_getpgid.assert_called_once_with(12345)
    mock_killpg.assert_called_once_with(999, signal.SIGKILL)


@posix_only
def test_kill_falls_back_to_process_kill_if_the_process_group_is_already_gone():
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen, patch(
        "inspirecli.external_tools.os.getpgid", side_effect=ProcessLookupError
    ):
        process = _mock_process([], 0)
        process.wait.side_effect = subprocess.TimeoutExpired(cmd="stuck.exe", timeout=5)
        mock_popen.return_value = process

        with pytest.raises(ExternalToolTimeoutError):
            run_external_tool("stuck.exe", "", timeout_seconds=5)

    process.kill.assert_called_once()


@posix_only
def test_uses_its_own_process_group_on_posix_so_the_whole_tree_can_be_killed():
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        mock_popen.return_value = _mock_process([], 0)
        run_external_tool("tool.exe", "")

    _, kwargs = mock_popen.call_args
    assert kwargs["start_new_session"] is True


def test_thai_output_is_readable_whether_the_tool_writes_utf8_or_cp874():
    # Regression: itext-utils (.NET) writes UTF-8 when redirected; decoding it
    # with the Thai code page showed mojibake ("เบ€เธ...") in the log panel.
    lines_seen = []
    process = MagicMock()
    process.stdout = io.BytesIO("สรุปผล\n".encode("utf-8") + "สำเร็จ : 5\r\n".encode("cp874") + b"bad \xff\n")
    process.wait.return_value = 0
    with patch("inspirecli.external_tools.subprocess.Popen", return_value=process), \
         patch("inspirecli.console_text.fallback_encoding", return_value="cp874"):
        run_external_tool("tool.exe", "", on_output=lines_seen.append)
    assert lines_seen == ["สรุปผล", "สำเร็จ : 5", "bad \ufffd"]


def test_stdout_pipe_is_closed_after_a_normal_run():
    with patch("inspirecli.external_tools.subprocess.Popen") as mock_popen:
        process = _mock_process(["x\n"], 0)
        mock_popen.return_value = process
        run_external_tool("tool.exe", "")
    assert process.stdout.closed


def test_timeout_on_windows_kills_the_whole_tree_with_taskkill():
    # Windows counterpart of the POSIX killpg test above. Runs on every OS by
    # faking sys.platform and the Windows-only creation flags.
    with patch("inspirecli.external_tools.sys.platform", "win32"), patch(
        "inspirecli.external_tools.subprocess.CREATE_NO_WINDOW", 0x08000000, create=True
    ), patch(
        "inspirecli.external_tools.subprocess.CREATE_NEW_PROCESS_GROUP", 0x00000200, create=True
    ), patch("inspirecli.external_tools.subprocess.Popen") as mock_popen, patch(
        "inspirecli.external_tools.subprocess.run"
    ) as mock_run:
        process = _mock_process([], 0)
        process.pid = 4321
        process.wait.side_effect = [subprocess.TimeoutExpired(cmd="stuck.exe", timeout=5), 0]
        mock_popen.return_value = process

        with pytest.raises(ExternalToolTimeoutError):
            run_external_tool("stuck.exe", "", timeout_seconds=5)

    assert mock_popen.call_args.kwargs["creationflags"] == 0x08000000 | 0x00000200
    assert mock_run.call_args.args[0] == ["taskkill", "/F", "/T", "/PID", "4321"]


def test_kill_falls_back_to_the_process_itself_when_there_is_no_process_group():
    from unittest.mock import MagicMock

    from inspirecli import external_tools

    process = MagicMock(pid=12345)
    with patch.object(external_tools.sys, "platform", "linux"), \
            patch.object(external_tools.os, "getpgid", return_value=12345, create=True), \
            patch.object(external_tools.os, "killpg", side_effect=ProcessLookupError, create=True), \
            patch.object(external_tools.signal, "SIGKILL", 9, create=True):
        external_tools._kill_process_tree(process)
    process.kill.assert_called_once()
    process.wait.assert_called_once_with(timeout=5)


def test_stop_kills_a_running_tool_and_raises(tmp_path):
    """A real process: Stop ends it within a moment instead of waiting."""
    import threading
    import time

    from inspirecli.external_tools import ExternalToolStoppedError

    stop = threading.Event()
    threading.Timer(0.5, stop.set).start()
    started = time.monotonic()
    with pytest.raises(ExternalToolStoppedError):
        run_external_tool(sys.executable, '-c "import time; time.sleep(30)"', stop_event=stop)
    assert time.monotonic() - started < 10


def test_with_a_stop_event_a_timeout_still_ends_the_tool():
    import threading

    stop = threading.Event()
    with pytest.raises(ExternalToolTimeoutError):
        run_external_tool(sys.executable, '-c "import time; time.sleep(30)"', timeout_seconds=0.5, stop_event=stop)


def test_with_a_stop_event_a_tool_that_finishes_returns_its_exit_code():
    import threading

    assert run_external_tool(sys.executable, '-c "raise SystemExit(3)"', stop_event=threading.Event()) == 3
