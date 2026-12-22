"""Runs the user-configured `externalTools` list (see app_config.ExternalToolSpec)
- arbitrary external programs InspireCLI itself knows nothing about, run
after it finishes generating output. See runner.generate()'s "External
tools" step for how/when this gets called.

Deliberately its own tiny module rather than added to inspire_service.py:
that module is specifically about talking to InspireCLI/ICM (see its own
docstring/name), whereas this is a generic "run whatever program the user
pointed at" runner with no InspireCLI-specific knowledge at all.
"""

from __future__ import annotations

import contextlib
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Dict, Optional

from .console_text import decode_console_line

log = logging.getLogger("external_tools")


class ExternalToolTimeoutError(Exception):
    """Raised by `run_external_tool` when a `timeout_seconds` the user set on
    that tool elapses before the process finished on its own. The process is
    force-killed (see `_kill_process_tree`) before this is raised, so nothing
    is left running in the background.

    Deliberately a distinct exception rather than letting
    `subprocess.TimeoutExpired` propagate - `runner._run_external_tools`
    catches this separately to log a clear "timed out" WARNING instead of the
    generic "✗ Error: ..." ERROR it logs for every other failure. Timing out
    isn't necessarily this tool's fault (it may just be slower than the
    number the user picked) - only a genuinely stuck run (see
    `run_external_tool`'s docstring) is what this feature is meant to catch.
    """


class ExternalToolStoppedError(Exception):
    """Raised by `run_external_tool` when `stop_event` (the Stop button) is
    set while the tool runs. Its whole process tree is killed first."""


# How often the wait loop looks at the Stop button.
STOP_POLL_SECONDS = 0.2


def _kill_process_tree(process: "subprocess.Popen[bytes]") -> None:
    """Best-effort termination of `process` and its *whole* process tree, not
    just its own PID.

    `run_external_tool` always launches with `shell=True`, so `process` is
    really the shell (cmd.exe, or /bin/sh on POSIX) that then launched the
    user's actual program as a further child of its own. Killing only that
    top PID is not enough: on POSIX in particular, a simple single command
    (no pipes/`&&`) is often exec'd directly so it *is* the same PID and
    dies with it - but whenever the shell instead forked (compound
    commands, some shells/cases), the real child keeps running, orphaned,
    fully detached from the process we just killed, still holding the
    stdout pipe open - so `run_external_tool` would keep waiting for output
    that trickles in until that orphan eventually exits on its own, which is
    exactly the hang a timeout exists to cut off. Both `run_external_tool`
    (see its `start_new_session`/`CREATE_NEW_PROCESS_GROUP` Popen kwargs) and
    this function are written so the *whole tree* started for one tool gets
    torn down together: `taskkill /F /T` on Windows, `os.killpg` on POSIX.
    """
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except OSError:  # incl. ProcessLookupError / PermissionError
            # Not a real/own process group (e.g. already exited, or - in
            # tests - a mocked PID that was never a real process) - fall
            # back to killing just the one handle we do have.
            process.kill()
    # Best-effort cleanup only - a process that still won't exit is not the caller's problem.
    with contextlib.suppress(subprocess.TimeoutExpired):
        process.wait(timeout=5)


def _wait(
    process: "subprocess.Popen[bytes]", timeout_seconds: Optional[float], stop_event: Optional[threading.Event]
) -> int:
    """process.wait(timeout_seconds), also ended by `stop_event`: then it
    raises ExternalToolStoppedError (the process is still running). A run
    without a Stop button (the CLI) waits in one call."""
    if stop_event is None:
        return process.wait(timeout=timeout_seconds)
    deadline = None if timeout_seconds is None else time.monotonic() + timeout_seconds
    while True:
        if stop_event.is_set():
            raise ExternalToolStoppedError
        wait_for = STOP_POLL_SECONDS
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise subprocess.TimeoutExpired(process.args, timeout_seconds or 0)
            wait_for = min(wait_for, remaining)
        try:
            return process.wait(timeout=wait_for)
        except subprocess.TimeoutExpired:
            continue


def run_external_tool(
    path: str,
    arguments: str,
    on_output: Optional[Callable[[str], None]] = None,
    timeout_seconds: Optional[float] = None,
    stop_event: Optional[threading.Event] = None,
) -> int:
    """Runs one external tool (`path`, with `arguments` appended as typed)
    and streams its combined stdout/stderr to `on_output` line by line, the
    same live-log-as-it-runs behaviour `inspire_service.run_production` gives
    InspireCLI itself. Returns the process's exit code - 0 means success,
    anything else is the caller's to interpret (see runner.generate(), which
    logs a non-zero exit as a warning but keeps going to the next tool).

    Uses `shell=True` with `path` and `arguments` joined into a single
    command string, rather than building an argv list - on purpose: this
    field is meant to accept exactly what a user would type at a command
    prompt (a plain .exe, `cmd.exe /c ...`, `powershell.exe -Command ...`,
    with its own quoting), and shell=True is what makes cmd.exe/PowerShell's
    own argument parsing apply, instead of this module trying to reimplement
    it. `path` is quoted here so a path containing spaces (e.g. under
    "Program Files") still resolves as one argument even though the rest of
    the line is left to the shell to parse.

    `stdin` is explicitly closed (`DEVNULL`), not inherited: a tool entry
    that's really just a bare shell with nothing to run (e.g. `path: cmd.exe`
    with an `arguments` value that forgot the leading `/c`) opens an
    interactive prompt instead of running anything - with a real stdin that
    prompt sits there forever waiting for keyboard input that can never
    arrive from this GUI, hanging this tool (and everything after it) with no
    way to recover short of killing the whole app. With stdin closed, the
    same prompt hits EOF immediately on its first read and exits right away
    instead of hanging - this is a real fix for that specific failure mode,
    not a timeout working around it.

    `timeout_seconds` is a *separate*, opt-in safety net on top of that fix,
    for the cases stdin=DEVNULL can't help with (a program that's genuinely
    stuck for some other reason - waiting on a network call, deadlocked,
    etc.). Left as `None` (the default - and what every config.yaml saved
    before this option existed gets), this call blocks exactly as it always
    did: for as long as the process takes, no matter how long that is,
    because there is no way to distinguish "still doing real work" from
    "hung" from the outside - only the user configuring a specific tool knows
    how long it should reasonably take. Setting it makes that judgment call
    explicit and per-tool rather than an app-wide guess that risks killing a
    legitimately slow tool.

    `stop_event` (the GUI Stop button): once set, the tool's whole process
    tree is killed and ExternalToolStoppedError is raised.
    """
    command = f'"{path}" {arguments}'.strip()
    log.info("Running external tool: %s", command)

    popen_kwargs: Dict[str, Any] = {}
    if sys.platform == "win32":
        # CREATE_NEW_PROCESS_GROUP is required for the `taskkill /T` in
        # _kill_process_tree to be able to reach every process in the tree
        # shell=True's cmd.exe may itself have spawned.
        popen_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        # Same idea as CREATE_NEW_PROCESS_GROUP above, for POSIX: puts the
        # shell (and anything it launches) in its own process group, so
        # _kill_process_tree's os.killpg can take down that whole group in
        # one shot on a timeout without touching this app's own process.
        popen_kwargs["start_new_session"] = True

    process = subprocess.Popen(
        command,
        shell=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        # Bytes, decoded per line by decode_console_line: tools differ (UTF-8
        # vs the Windows code page), see console_text.py.
        **popen_kwargs,
    )

    if process.stdout is None:  # cannot happen with stdout=PIPE; explicit for type-checkers
        raise RuntimeError("External tool stdout pipe was not created")

    # Streaming output happens on a background thread so the main thread is
    # free to enforce `timeout_seconds` via `process.wait(timeout=...)`
    # without itself blocking forever on a `readline()` that may never
    # return (exactly the "stuck reading a hung process's output" case this
    # whole feature exists to catch).
    def _pump_output() -> None:
        for raw_line in process.stdout:  # type: ignore[union-attr]
            line = decode_console_line(raw_line)
            log.info(line)
            if on_output:
                on_output(line)

    reader = threading.Thread(target=_pump_output, daemon=True)
    reader.start()

    try:
        exit_code = _wait(process, timeout_seconds, stop_event)
    except subprocess.TimeoutExpired:
        log.warning("External tool timed out after %ss - terminating: %s", timeout_seconds, command)
        _kill_process_tree(process)
        reader.join(timeout=5)
        raise ExternalToolTimeoutError(
            f'"{path}" did not finish within {timeout_seconds:g}s and was terminated.'
        ) from None
    except ExternalToolStoppedError:
        log.warning("Stop requested - terminating external tool: %s", command)
        _kill_process_tree(process)
        reader.join(timeout=5)
        raise ExternalToolStoppedError(f'"{path}" was stopped.') from None

    reader.join(timeout=5)
    if not reader.is_alive():
        # Release the pipe handle. Skipped if the reader is still blocked on
        # it (a grandchild kept the pipe open) - closing a file another
        # thread is reading from is not safe; the daemon thread ends with it.
        process.stdout.close()
    return exit_code
