"""InspirePSCLI engine: runs each prepared output as its own InspirePSCLI job
on the Inspire Production Server instances in `formatters[]`.

Design (from the Phase 0 tests on IPS 17.0 SP8, Nov 2026):

- One output = one ``InspirePSCLI -s host -p port -noclose <wfd> ...``
  process. PSCLI blocks until the job is done (open/run/wfjrc), prints the
  server's job log (``qjm``) and exits with the job's exit code.
- ``-noclose`` makes IPS keep the workflow open (``runw``): the first job on a
  server pays the open time (~50 s for the KTC statement workflow with 7
  external workflows), later ones take seconds. If the open workflow is busy,
  IPS opens another copy in a free thread - so parallel jobs work too.
- The open workflow also keeps its loaded data and external workflows, so it
  is closed (``-close <wfd>``) on every server before the run (leftovers of a
  previous run would use old data / an old workflow version) and after it.
- A server is never given more jobs than its free threads: the lower of
  ``maxThreads`` and its ``ips_thread_count``, minus threads other users
  already keep busy (``/metrics``) at the start.
- When any DataCacher is on, jobs run one at a time until the cache files
  exist (`cache_ready`, see runner._cache_ready_check: the cachers ticked
  "Wait", else the first one) - not every output uses the cacher, so "the
  first job" alone is not enough (Nov 2026: ValidationReport ran first, then
  two servers raced to build the same .tsd and one got "0166 ... cannot be
  created"). A job that still fails that way is run again once at the end,
  when the cache is there - each server again starts with one job ("warm-up"
  below): 7 re-runs sent at once on a fresh 4-million-record cache took
  a Formatter down (KTC run, Nov 2026).
- Each server first runs ONE job on its own ("warm-up") before it is given
  more: a second job while the workflow is still opening makes IPS open
  another copy in parallel, and several cold opens at once were measured at
  ~5-7 minutes each instead of ~50 s (KTC run, Nov 2026).
- A job that fails because the server dropped out (cannot start PSCLI,
  connection lost, login to server failed) is retried once on another server
  - also a job that is being re-run for a busy cache file.
- The job's own result comes from the server (``ok;finished;<code>``). The
  PSCLI client can still exit with another code after that (seen: "Cannot
  save log into file ...default.log" -> exit 1 for jobs that had finished
  with 0), so the server's code wins when the client printed one.
- Stop (`stop_event`) sends no further jobs and ends the InspirePSCLI
  clients that are waiting; a job that runs longer than
  `job_timeout_seconds` has its client ended too. Ending the client does
  NOT end the job on the server (seen Nov 2026: qallt still "Working"), so
  the job id the client printed (``wfjrc <id>``) is then aborted with
  ``-api "abort <id>"`` (not in ``-h``; found in InspireProductionServer.exe,
  answers "error;Invalid job id" for an unknown id). If that fails, a
  timed-out job's thread is counted as still busy for the rest of the run.
  After a Stop the workflows are not closed here (a close waits for jobs
  still running); the next run closes them before clearing the cache files.

Exit codes: ``-retadv`` asks for the advanced codes (0 / 2000 / 1xxx...),
but jobs run on an already open workflow (``runw``) come back with the basic
ones (0-4) - both are understood, see `describe_exit_code`.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from .app_config import FormatterConfig
from .inspire_service import ABORTED_BY_USER, run_streaming
from .ips_client import FormatterStatus, check_formatter, pscli_base_args

log = logging.getLogger("pscli")

LogCallback = Callable[[str, str], None]

# Advanced exit codes (-retadv), Inspire Designer manual 14.3.1.2 "Exit Codes".
EXIT_OK = 0
EXIT_WARNINGS = 2000
EXIT_CODE_TEXT: Dict[int, str] = {
    0: "Success",
    2000: "Warnings logged",
    3000: "Errors logged",
    3001: "Open file error",
    3002: "Write file error",
    3003: "Script compile error",
    3004: "Script runtime error",
    3005: "Context error",
    3006: "Cannot open printer",
    3007: "Aborted by user",
    4000: "Errors during processing",
    1000: "Commandline not executed",
    1001: "Open file error",
    1002: "Write file error",
    1003: "Wrong parameters",
    1004: "Cannot login into VCS",
    1005: "Cannot read VCS info",
    1006: "Missing workflow location in job config",
    1007: "Workflow not specified",
    1008: "Workflow cannot be opened",
    1009: "Missing some resource files used in workflow",
    1010: "Workflow load has failed",
    1011: "Cannot open log file",
    1012: "Login to server has failed",
    1013: "Unmatched parameters",
    1014: "Licensing problem",
    1015: "Invalid engine",
    1016: "Cannot print secure job",
    1017: "Config file invalid",
    1018: "Engine config not found",
    1019: "Driver config not found",
    1020: "Printer config not found",
    1021: "Unexpected parameter type in commandline",
    1022: "Unknown or no output",
    1023: "Invalid warning config",
    1024: "Invalid warning config in commandline",
    1025: "Unable to connect to printer",
    1026: "Invalid parameter value",
    1027: "Connection lost (Production Server Console Client)",
}
# Basic exit codes (without -retadv, and what runw jobs return).
BASIC_EXIT_CODE_TEXT: Dict[int, str] = {
    0: "Success",
    1: "Command line not executed",
    2: "Warnings logged",
    3: "Errors logged",
    4: "Error during processing",
}
BASIC_WARNINGS = 2
# The server, not the job, is the problem: try the job on another server.
SERVER_FAILURE_CODES = frozenset({1012, 1027})
PROCESS_START_FAILED = -1  # our own marker: PSCLI could not be started at all
JOB_TIMED_OUT = -2  # our own marker: the job ran longer than the job timeout
NOT_RUN = -3  # our own marker: no usable Formatter was left for the job
# "Critical error 0166:Internal Data Input: Data file <x>.tsd cannot be
# created. (CacherName)" - another job is building the same cache file.
CACHE_BUSY_MARKERS = ("0166:", "cannot be created")
# "<timestamp> wfjrc 142" - PSCLI waiting for job 142 on the server.
JOB_ID_PATTERN = re.compile(r"\bwfjrc (\d+)\s*$")
# "<timestamp> ok;finished;0" - the server's answer: job ended with code 0.
SERVER_RESULT_PATTERN = re.compile(r"\bok;finished;(\d+)\s*$")
# "Lost connection to server. Jobs may need to be cleaned manually on server."
# - printed by the client when the Formatter went away (exit code 1).
CONNECTION_LOST_MARKER = "Lost connection to server"


def describe_exit_code(code: int) -> str:
    if code == PROCESS_START_FAILED:
        return "InspirePSCLI could not be started"
    if code == NOT_RUN:
        return "Not run - no Formatter was available"
    if code == JOB_TIMED_OUT:
        return "Timed out - ended after the job timeout (app.jobTimeoutMinutes)"
    text = BASIC_EXIT_CODE_TEXT.get(code) or EXIT_CODE_TEXT.get(code, "Unknown exit code")
    return f"{code} {text}"


def is_success(code: int) -> bool:
    """0 and "warnings logged" (2 basic / 2000 advanced) - output was produced."""
    return code in (EXIT_OK, BASIC_WARNINGS, EXIT_WARNINGS)


@dataclass
class PscliJob:
    label: str  # e.g. "CC_Preview  [FolderA]" - for the log and the summary
    wfd: str  # located .wfd path (branch / approval state already in it)
    args: List[str]  # everything after the .wfd: -o ... -c ... -dif... (unquoted)


@dataclass
class JobResult:
    job: PscliJob
    formatter: str  # name of the server it ran on ("" if none)
    exit_code: int
    seconds: float = 0.0

    @property
    def ok(self) -> bool:
        return is_success(self.exit_code)


@dataclass
class _Slot:
    formatter: FormatterConfig
    capacity: int
    running: int = 0
    down: bool = False
    used: bool = False
    warmed: bool = False  # one job finished here -> the workflow is open, use full capacity

    @property
    def limit(self) -> int:
        return self.capacity if self.warmed else 1


@dataclass(frozen=True)
class _Outcome:
    """How one InspirePSCLI process ended (see Dispatcher._execute)."""

    code: int
    seconds: float
    cache_busy: bool  # printed "0166 ... cannot be created"
    ended_by_us: bool  # Stop or job timeout
    aborted: bool  # ...and the job was aborted on the server
    connection_lost: bool = False  # printed "Lost connection to server"

    @property
    def server_failed(self) -> bool:
        """The Formatter, not the job, is the problem."""
        return self.connection_lost or self.code == PROCESS_START_FAILED or self.code in SERVER_FAILURE_CODES


def to_process_args(batch_tokens: Sequence[str]) -> List[str]:
    """`create_batch_command` output -> plain argv items for subprocess:
    the literal "..." wrapping is removed (subprocess quotes by itself) and
    -tempdir is dropped (not supported by InspirePSCLI - IPS uses its own
    working directory)."""
    tokens = [t[1:-1] if len(t) >= 2 and t[0] == '"' and t[-1] == '"' else t for t in batch_tokens]
    result: List[str] = []
    skip_next = False
    for token in tokens:
        if skip_next:
            skip_next = False
            continue
        if token.lower() == "-tempdir":
            skip_next = True
            continue
        result.append(token)
    return result


StopCheck = Callable[[], Optional[int]]
# runner(command, on_line, should_stop) -> exit code; should_stop is None for
# the short -close calls.
ProcessRunner = Callable[[List[str], Callable[[str], None], Optional[StopCheck]], int]


def run_process(command: List[str], on_line: Callable[[str], None], should_stop: Optional[StopCheck] = None) -> int:
    """Runs one PSCLI process, streams its output lines, returns its exit
    code - PROCESS_START_FAILED if it could not be started, or the code
    `should_stop` returned when it was ended early."""
    def forward(line: str) -> None:
        if line:
            on_line(line)

    try:
        return run_streaming(command, forward, should_stop)
    except OSError as e:
        on_line(f"✗ Cannot start InspirePSCLI: {e}")
        return PROCESS_START_FAILED


@dataclass
class Dispatcher:
    pscli_path: str
    formatters: Sequence[FormatterConfig]
    emit: LogCallback
    runner: ProcessRunner = run_process
    check: Callable[..., FormatterStatus] = check_formatter
    poll_seconds: float = 0.5
    stop_event: threading.Event = field(default_factory=threading.Event)
    # End a job's InspirePSCLI client after this long (None = no limit).
    job_timeout_seconds: Optional[float] = None
    # True once the DataCacher file exists; None = cannot tell (only the
    # first job then runs alone).
    cache_ready: Optional[Callable[[], bool]] = None

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._slots: List[_Slot] = []
        self._cache_retry: List[Tuple[int, int]] = []
        self._moved: Set[int] = set()  # jobs already moved to another server once
        self._left_running = 0  # jobs ended here but not aborted on their server

    # ---------------------------------------------------------------- setup

    def _prepare_slots(self) -> List[_Slot]:
        slots = []
        for formatter in self.formatters:
            status = self.check(formatter, pscli_path=self.pscli_path)
            summary = status.summary(formatter.max_threads)
            if not status.ready:
                self.emit(f"Formatter {formatter.label}: {summary} - not used this run", "WARNING")
                continue
            free = status.free_threads(formatter.max_threads)
            capacity = formatter.max_threads if free is None else free
            if capacity <= 0:
                self.emit(f"Formatter {formatter.label}: {summary} - no free thread, not used this run", "WARNING")
                continue
            self.emit(f"Formatter {formatter.label}: {summary} - up to {capacity} job(s) at once", "INFO")
            slots.append(_Slot(formatter, capacity))
        return slots

    def close_workflows(self, wfds: Sequence[str]) -> None:
        """`-close` each workflow on every Formatter - before the DataCacher
        files are cleared: a workflow left open (e.g. by a stopped run)
        keeps its .tsd file locked. Waits for jobs still running on it;
        Stop ends the wait."""
        self._close_on(self.formatters, wfds, "release")

    def _close_workflows(self, slots: Sequence[_Slot], wfds: Sequence[str], when: str) -> None:
        self._close_on([slot.formatter for slot in slots], wfds, when)

    def _close_on(self, formatters: Sequence[FormatterConfig], wfds: Sequence[str], when: str) -> None:
        def stop_requested() -> Optional[int]:
            return ABORTED_BY_USER if self.stop_event.is_set() else None

        for formatter in formatters:
            for wfd in wfds:
                command = [*pscli_base_args(self.pscli_path, formatter), "-close", wfd]
                lines: List[str] = []
                code = self.runner(command, lines.append, stop_requested)
                if code != EXIT_OK:
                    # Not fatal: nothing was open, or the server went away.
                    log.info("close on %s (%s) returned %s: %s", formatter.name, when, code, lines[-1:])

    # ---------------------------------------------------------------- run

    def run(self, jobs: Sequence[PscliJob], first_job_alone: bool = False) -> List[JobResult]:
        """Runs every job; returns one JobResult per job in `jobs` order."""
        if not jobs:
            return []
        self._slots = self._prepare_slots()
        if not self._slots:
            self.emit("✗ No Formatter is ready - nothing was sent to Inspire Production Server.", "ERROR")
            return [JobResult(job, "", NOT_RUN) for job in jobs]

        wfds = list(dict.fromkeys(job.wfd for job in jobs))
        self._close_workflows(self._slots, wfds, "before run")

        results: Dict[int, JobResult] = {}
        pending: List[Tuple[int, int]] = [(i, 0) for i in range(len(jobs))]  # (job index, attempt)
        if first_job_alone:
            self._run_until_cache_ready(jobs, pending, results)
        self._run_until_done(jobs, pending, results)
        self._rerun_cache_busy_jobs(jobs, results)
        self._finish(wfds)
        return [results[i] for i in range(len(jobs))]

    def _run_until_cache_ready(
        self, jobs: Sequence[PscliJob], pending: List[Tuple[int, int]], results: Dict[int, JobResult]
    ) -> None:
        self.emit("DataCacher in use - running jobs one at a time until the cache file(s) exist.", "INFO")
        ready = False
        while pending and not self.stop_event.is_set():
            self._run_until_done(jobs, [pending.pop(0)], results)
            ready = self.cache_ready is None or self.cache_ready()
            if ready:
                break
        if self.stop_event.is_set():
            return
        if pending:
            self.emit("Cache ready - running the remaining jobs in parallel.", "INFO")
        elif not ready:
            self.emit(
                "⚠ Every job ran one at a time - the cache file(s) to wait for never appeared. "
                "Untick 'Wait' on a Cacher this run does not build.",
                "WARNING",
            )

    def _rerun_cache_busy_jobs(self, jobs: Sequence[PscliJob], results: Dict[int, JobResult]) -> None:
        if not self._cache_retry:
            return
        retry, self._cache_retry = self._cache_retry, []
        if not self.stop_event.is_set():
            self.emit(f"Re-running {len(retry)} job(s) that could not use the DataCacher file earlier.", "WARNING")
        for slot in self._slots:
            slot.warmed = False  # one job first again - see the module docstring
        self._run_until_done(jobs, retry, results)  # marks them aborted when stopped

    def _finish(self, wfds: Sequence[str]) -> None:
        if not self.stop_event.is_set():
            used = [slot for slot in self._slots if slot.used and not slot.down]
            self._close_workflows(used, wfds, "after run")
            return
        if self._left_running:
            detail = (
                f"{self._left_running} job(s) could not be aborted on their Formatter and may still finish "
                "there (check with InspirePSCLI -api qallt)."
            )
        else:
            detail = "Jobs that were running were aborted on their Formatter."
        self.emit(f"⏹ Stopped - no further jobs were sent. {detail}", "WARNING")

    def _run_until_done(
        self, jobs: Sequence[PscliJob], pending: List[Tuple[int, int]], results: Dict[int, JobResult]
    ) -> None:
        threads: List[threading.Thread] = []
        while True:
            with self._lock:
                if self.stop_event.is_set():
                    self._give_up(jobs, pending, results, ABORTED_BY_USER)
                threads.extend(self._start_jobs(jobs, pending, results))
                if all(slot.down for slot in self._slots):
                    self._give_up(jobs, pending, results, NOT_RUN)
                if not pending and not any(slot.running for slot in self._slots):
                    break
            time.sleep(self.poll_seconds)
        for thread in threads:
            thread.join()

    @staticmethod
    def _give_up(
        jobs: Sequence[PscliJob], pending: List[Tuple[int, int]], results: Dict[int, JobResult], code: int
    ) -> None:
        for index, _ in pending:
            results[index] = JobResult(jobs[index], "", code)
        pending.clear()

    def _start_jobs(
        self, jobs: Sequence[PscliJob], pending: List[Tuple[int, int]], results: Dict[int, JobResult]
    ) -> List[threading.Thread]:
        """Starts pending jobs while a server has room (caller holds the lock)."""
        started = []
        while pending:
            slot = self._free_slot()
            if slot is None:
                break
            index, attempt = pending.pop(0)
            slot.running += 1
            slot.used = True
            thread = threading.Thread(
                target=self._run_job, args=(jobs, index, attempt, slot, pending, results),
                name=f"pscli-{slot.formatter.name}-{index}", daemon=True,
            )
            started.append(thread)
            thread.start()
        return started

    def _free_slot(self) -> Optional[_Slot]:
        """The usable server with the most free capacity (caller holds the lock)."""
        candidates = [s for s in self._slots if not s.down and s.running < s.limit]
        if not candidates:
            return None
        return max(candidates, key=lambda s: s.limit - s.running)

    def _run_job(
        self,
        jobs: Sequence[PscliJob],
        index: int,
        attempt: int,
        slot: _Slot,
        pending: List[Tuple[int, int]],
        results: Dict[int, JobResult],
    ) -> None:
        job = jobs[index]
        outcome = self._execute(job, slot)
        with self._lock:
            done = self._settle(job, index, attempt, slot, outcome, pending)
            if done:
                results[index] = JobResult(job, slot.formatter.name, outcome.code, outcome.seconds)
        if done:
            ok = is_success(outcome.code)
            self.emit(
                f"{'✓' if ok else '✗'} [{slot.formatter.name}] {job.label}: "
                f"{describe_exit_code(outcome.code)} ({outcome.seconds:.1f}s)",
                "INFO" if ok else "ERROR",
            )

    def _execute(self, job: PscliJob, slot: _Slot) -> "_Outcome":
        """Runs one job's InspirePSCLI process; aborts the server job when it
        was ended by Stop or the job timeout."""
        name = slot.formatter.name
        command = [*pscli_base_args(self.pscli_path, slot.formatter), "-noclose", job.wfd, *job.args]
        self.emit(f"▶ [{name}] {job.label}", "INFO")
        started = time.monotonic()
        cache_busy = []
        connection_lost = []
        server_job_ids: List[str] = []
        server_codes: List[int] = []

        def on_line(line: str) -> None:
            if all(marker in line for marker in CACHE_BUSY_MARKERS):
                cache_busy.append(line)
            if CONNECTION_LOST_MARKER in line:
                connection_lost.append(line)
            match = JOB_ID_PATTERN.search(line)
            if match:
                server_job_ids.append(match.group(1))
            result = SERVER_RESULT_PATTERN.search(line)
            if result:
                server_codes.append(int(result.group(1)))
            self.emit(f"  [{name}] {line}", "INFO")

        code = self.runner(command, on_line, self._stop_check(started))
        seconds = time.monotonic() - started
        ended_by_us = code in (ABORTED_BY_USER, JOB_TIMED_OUT)
        aborted = ended_by_us and bool(server_job_ids) and self._abort_on_server(slot.formatter, server_job_ids[-1])
        if server_codes and not ended_by_us and code != server_codes[-1]:
            log.info("%s: client exit code %s, server result %s - using the server's", job.label, code, server_codes[-1])
            code = server_codes[-1]
        lost = bool(connection_lost) and not server_codes
        return _Outcome(code, seconds, bool(cache_busy), ended_by_us, aborted, lost)

    def _settle(
        self, job: PscliJob, index: int, attempt: int, slot: _Slot, outcome: "_Outcome",
        pending: List[Tuple[int, int]],
    ) -> bool:
        """Books a finished job (caller holds the lock). False when the job
        was queued again (other server / cache retry) instead of finished."""
        slot.running -= 1
        slot.warmed = True
        if outcome.ended_by_us and not outcome.aborted:
            self._left_running += 1
        if outcome.code == JOB_TIMED_OUT:
            self._timed_out(slot, job, outcome.aborted)
        if outcome.server_failed:
            slot.down = True
            if self._may_retry_elsewhere(index):
                self._moved.add(index)
                reason = "Lost connection to server" if outcome.connection_lost else describe_exit_code(outcome.code)
                self.emit(
                    f"⚠ [{slot.formatter.name}] {reason} - Formatter taken out of this run, "
                    f"retrying {job.label} on another one",
                    "WARNING",
                )
                pending.insert(0, (index, attempt + 1))
                return False
        if outcome.cache_busy and not is_success(outcome.code) and attempt == 0 and not outcome.ended_by_us:
            self.emit(f"⚠ [{slot.formatter.name}] {job.label}: DataCacher file busy - will run again at the end",
                      "WARNING")
            self._cache_retry.append((index, attempt + 1))
            return False
        return True

    def _may_retry_elsewhere(self, index: int) -> bool:
        return index not in self._moved and not self.stop_event.is_set() and any(not s.down for s in self._slots)

    def _stop_check(self, started: float) -> StopCheck:
        deadline = None if not self.job_timeout_seconds else started + self.job_timeout_seconds

        def should_stop() -> Optional[int]:
            if self.stop_event.is_set():
                return ABORTED_BY_USER
            if deadline is not None and time.monotonic() >= deadline:
                return JOB_TIMED_OUT
            return None

        return should_stop

    def _abort_on_server(self, formatter: FormatterConfig, job_id: str) -> bool:
        """`-api "abort <id>"` - True when the server answered ok."""
        command = [*pscli_base_args(self.pscli_path, formatter), "-api", f"abort {job_id}"]
        lines: List[str] = []
        self.runner(command, lines.append, None)
        # Server answers are lower case ("ok;..." / "error;..."); "OK" is the client's connect line.
        answer = next((line for line in reversed(lines) if line.startswith(("ok", "error"))), "(no answer)")
        ok = answer.startswith("ok")
        self.emit(f"  [{formatter.name}] abort job {job_id} on the server: {answer}", "INFO" if ok else "WARNING")
        return ok

    def _timed_out(self, slot: _Slot, job: PscliJob, aborted: bool) -> None:
        """Caller holds the lock. A job that could not be aborted may still
        hold a thread on the server: use one thread less there for the rest
        of the run."""
        name = slot.formatter.name
        minutes = (self.job_timeout_seconds or 0) / 60
        if aborted:
            self.emit(f"⚠ [{name}] {job.label} timed out after {minutes:g} min - aborted on the server", "WARNING")
            return
        slot.capacity -= 1
        if slot.capacity <= 0:
            slot.down = True
            self.emit(f"⚠ [{name}] {job.label} timed out after {minutes:g} min - no thread left, "
                      "Formatter taken out of this run", "WARNING")
        else:
            self.emit(f"⚠ [{name}] {job.label} timed out after {minutes:g} min - "
                      f"up to {slot.capacity} job(s) at once there from now on", "WARNING")
