"""pscli_dispatch: argv conversion, exit codes and spreading jobs over the
Formatters (PSCLI processes and the health check are faked)."""

import threading
import time

from inspirecli.app_config import FormatterConfig
from inspirecli.ips_client import FormatterStatus
from inspirecli.pscli_dispatch import (
    JOB_TIMED_OUT,
    NOT_RUN,
    PROCESS_START_FAILED,
    Dispatcher,
    PscliJob,
    describe_exit_code,
    is_success,
    to_process_args,
)

PSCLI = "C:/Quadient/InspirePSCLI.exe"


def _formatter(name, port, max_threads=2):
    return FormatterConfig(name=name, host="127.0.0.1", port=port, http_port=8000 + port % 100, max_threads=max_threads)


def _ready(thread_count=4, running=0):
    return FormatterStatus(True, True, "http", thread_count, running, 0)


class FakeServers:
    """Records PSCLI calls; job runs take `delay` seconds and return the
    exit code chosen by `code_for(port, args)`."""

    def __init__(self, code_for=lambda port, args: 0, delay=0.05):
        self.code_for = code_for
        self.delay = delay
        self.calls = []
        self.lock = threading.Lock()
        self.running = {}
        self.max_running = {}

    def __call__(self, command, on_line, should_stop=None):
        port = int(command[command.index("-p") + 1])
        args = command[command.index("-p") + 2:]
        with self.lock:
            self.calls.append((port, args))
        if "-close" in args or "-api" in args:
            return 0
        with self.lock:
            self.running[port] = self.running.get(port, 0) + 1
            self.max_running[port] = max(self.max_running.get(port, 0), self.running[port])
        on_line("Status message 0964:Job finished.")
        time.sleep(self.delay)
        with self.lock:
            self.running[port] -= 1
        return self.code_for(port, args)

    def jobs_on(self, port):
        return [args for p, args in self.calls if p == port and "-noclose" in args]


def _jobs(n, wfd="vcs:FBNI:Develop:S:DEV//Work/main.wfd"):
    return [PscliJob(f"Out{i}", wfd, ["-o", f"Out{i}", "-f", f"D:/out/{i}.pdf"]) for i in range(n)]


def _dispatcher(servers, formatters, statuses=None, logs=None, **kwargs):
    statuses = statuses or {}
    return Dispatcher(
        pscli_path=PSCLI,
        formatters=formatters,
        emit=lambda message, level: (logs if logs is not None else []).append((level, message)),
        runner=servers,
        check=lambda f, pscli_path="": statuses.get(f.name, _ready()),
        poll_seconds=0.01,
        **kwargs,
    )


def test_to_process_args_unquotes_and_drops_tempdir():
    tokens = ['-o', '"Out 1"', '-c', '"G:/job/a b.job"', '-tempdir', '"D:/temp"', '-useincluded', '"*"', '-x', '""']
    assert to_process_args(tokens) == ['-o', 'Out 1', '-c', 'G:/job/a b.job', '-useincluded', '*', '-x', '']


def test_exit_codes():
    assert is_success(0)
    assert is_success(2000)
    assert not is_success(1022)
    # runw (open workflow) jobs return the basic codes
    assert is_success(2)
    assert not is_success(3)
    assert not is_success(1)
    assert describe_exit_code(2) == "2 Warnings logged"
    assert describe_exit_code(3) == "3 Errors logged"
    assert describe_exit_code(1022) == "1022 Unknown or no output"
    assert describe_exit_code(2000) == "2000 Warnings logged"
    assert describe_exit_code(PROCESS_START_FAILED) == "InspirePSCLI could not be started"
    assert describe_exit_code(5555) == "5555 Unknown exit code"
    assert describe_exit_code(JOB_TIMED_OUT).startswith("Timed out")
    assert describe_exit_code(NOT_RUN).startswith("Not run")


def test_jobs_are_spread_and_never_exceed_each_servers_capacity():
    servers = FakeServers(delay=0.05)
    f1, f2 = _formatter("IPS-1", 30354, 2), _formatter("IPS-2", 30355, 2)
    results = _dispatcher(servers, [f1, f2]).run(_jobs(8))

    assert [r.job.label for r in results] == [f"Out{i}" for i in range(8)]  # input order kept
    assert all(r.ok for r in results)
    assert servers.max_running[30354] <= 2
    assert servers.max_running[30355] <= 2
    assert len(servers.jobs_on(30354)) + len(servers.jobs_on(30355)) == 8
    assert servers.jobs_on(30354)
    assert servers.jobs_on(30355)  # both servers used


def test_job_command_line_keeps_workflow_open_and_passes_args():
    servers = FakeServers()
    _dispatcher(servers, [_formatter("IPS-1", 30354)]).run(_jobs(1))
    job_args = servers.jobs_on(30354)[0]
    assert job_args == ["-noclose", "vcs:FBNI:Develop:S:DEV//Work/main.wfd", "-o", "Out0", "-f", "D:/out/0.pdf"]


def test_workflow_is_closed_before_and_after_the_run():
    servers = FakeServers()
    _dispatcher(servers, [_formatter("IPS-1", 30354)]).run(_jobs(2))
    kinds = ["close" if "-close" in args else "job" for _, args in servers.calls]
    assert kinds[0] == "close"
    assert kinds[-1] == "close"
    assert kinds.count("job") == 2
    assert servers.calls[0][1] == ["-close", "vcs:FBNI:Develop:S:DEV//Work/main.wfd"]


def test_busy_threads_of_other_users_reduce_capacity():
    servers = FakeServers(delay=0.03)
    f1 = _formatter("IPS-1", 30354, max_threads=4)
    _dispatcher(servers, [f1], statuses={"IPS-1": _ready(thread_count=4, running=3)}).run(_jobs(4))
    assert servers.max_running[30354] == 1


def test_not_ready_server_is_skipped():
    servers = FakeServers()
    f1, f2 = _formatter("IPS-1", 30354), _formatter("IPS-2", 30355)
    logs = []
    statuses = {"IPS-2": FormatterStatus(False, False, "http", error="refused")}
    results = _dispatcher(servers, [f1, f2], statuses, logs).run(_jobs(3))
    assert all(r.formatter == "IPS-1" for r in results)
    assert not [c for c in servers.calls if c[0] == 30355]
    assert any("not used this run" in m for _, m in logs)


def test_no_ready_server_fails_every_job_without_running_anything():
    servers = FakeServers()
    statuses = {"IPS-1": FormatterStatus(False, False, "http", error="refused")}
    results = _dispatcher(servers, [_formatter("IPS-1", 30354)], statuses).run(_jobs(2))
    assert servers.calls == []
    assert [r.exit_code for r in results] == [NOT_RUN, NOT_RUN]


def test_first_job_alone_when_cacher_is_used():
    order = []

    def code_for(port, args):
        order.append(args[args.index("-o") + 1])
        return 0

    servers = FakeServers(code_for=code_for, delay=0.05)
    _dispatcher(servers, [_formatter("IPS-1", 30354, 4)]).run(_jobs(4), first_job_alone=True)
    assert order[0] == "Out0"
    # Out0 finished before anything else started -> it ran alone
    first_start = [i for i, (_, a) in enumerate(servers.calls) if "-noclose" in a]
    assert servers.calls[first_start[0]][1][-3] == "Out0"
    assert servers.max_running[30354] >= 2  # the rest still ran in parallel


def test_server_failure_moves_the_job_to_another_server_once():
    def code_for(port, args):
        return 1027 if port == 30354 else 0  # IPS-1 drops the connection

    servers = FakeServers(code_for=code_for)
    f1, f2 = _formatter("IPS-1", 30354, 1), _formatter("IPS-2", 30355, 1)
    logs = []
    results = _dispatcher(servers, [f1, f2], logs=logs).run(_jobs(3))
    assert all(r.ok and r.formatter == "IPS-2" for r in results)
    assert len(servers.jobs_on(30354)) == 1  # taken out after its first failure
    assert any("retrying" in m for _, m in logs)


def test_job_error_is_reported_not_retried():
    servers = FakeServers(code_for=lambda port, args: 1022)
    results = _dispatcher(servers, [_formatter("IPS-1", 30354), _formatter("IPS-2", 30355)]).run(_jobs(1))
    assert results[0].exit_code == 1022
    assert not results[0].ok
    assert len(servers.jobs_on(30354)) + len(servers.jobs_on(30355)) == 1


def test_stop_marks_remaining_jobs_aborted():
    servers = FakeServers(delay=0.1)
    dispatcher = _dispatcher(servers, [_formatter("IPS-1", 30354, 1)])
    threading.Timer(0.05, dispatcher.stop_event.set).start()
    results = dispatcher.run(_jobs(4))
    assert results[0].ok
    assert {r.exit_code for r in results[1:]} == {3007}


def test_each_server_warms_up_with_one_job_before_running_in_parallel():
    events = []  # (port, "start"/"end") in the order they happened
    servers = FakeServers(delay=0.05)

    def recording(command, on_line, should_stop=None):
        if "-close" in command:
            return servers(command, on_line, should_stop)
        port = int(command[command.index("-p") + 1])
        with servers.lock:
            events.append((port, "start"))
        code = servers(command, on_line, should_stop)
        with servers.lock:
            events.append((port, "end"))
        return code

    _dispatcher(recording, [_formatter("IPS-1", 30354, 4), _formatter("IPS-2", 30355, 4)]).run(_jobs(10))
    for port in (30354, 30355):
        mine = [kind for p, kind in events if p == port]
        assert mine[:2] == ["start", "end"]  # first job ran alone on this server
        assert servers.max_running[port] > 1  # then full capacity


def test_jobs_run_one_at_a_time_until_the_cache_file_exists():
    finished = []

    def code_for(port, args):
        finished.append(args[args.index("-o") + 1])
        return 0

    servers = FakeServers(code_for=code_for, delay=0.03)
    dispatcher = _dispatcher(servers, [_formatter("IPS-1", 30354, 4), _formatter("IPS-2", 30355, 4)])
    dispatcher.cache_ready = lambda: "Out2" in finished  # Out0, Out1 don't use the cacher
    dispatcher.run(_jobs(8), first_job_alone=True)
    order = [args[args.index("-o") + 1] for _, args in servers.calls if "-noclose" in args]
    assert order[:3] == ["Out0", "Out1", "Out2"]
    assert finished[:3] == ["Out0", "Out1", "Out2"]  # each finished before the next started


def test_job_that_hit_a_busy_cache_file_runs_again_at_the_end():
    attempts = {}

    def runner(command, on_line, should_stop=None):
        if "-close" in command:
            return 0
        out = command[command.index("-o") + 1]
        attempts[out] = attempts.get(out, 0) + 1
        if out == "Out1" and attempts[out] == 1:
            on_line("Critical error 0166:Internal Data Input: Data file D:\\c\\cc.tsd cannot be created. (CacherCC)")
            return 3
        return 0

    logs = []
    results = _dispatcher(runner, [_formatter("IPS-1", 30354, 2)], logs=logs).run(_jobs(3))
    assert attempts["Out1"] == 2
    assert all(r.ok for r in results)
    assert any("will run again at the end" in m for _, m in logs)


def test_other_failures_are_not_retried():
    attempts = []

    def runner(command, on_line, should_stop=None):
        if "-close" in command:
            return 0
        attempts.append(command[command.index("-o") + 1])
        on_line("Critical error 0044:Reading of data failed")
        return 3

    results = _dispatcher(runner, [_formatter("IPS-1", 30354, 2)]).run(_jobs(2))
    assert sorted(attempts) == ["Out0", "Out1"]
    assert not any(r.ok for r in results)


def _waits_for_stop(command, on_line, should_stop=None):
    """A job that only ends when should_stop says so (as a hung job would)."""
    if "-close" in command:
        return 0
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        code = should_stop() if should_stop else None
        if code is not None:
            return code
        time.sleep(0.005)
    raise AssertionError("job was never stopped")


def test_stop_ends_running_jobs_and_leaves_the_workflow_open():
    calls = []

    def runner(command, on_line, should_stop=None):
        calls.append(command)
        return _waits_for_stop(command, on_line, should_stop)

    logs = []
    dispatcher = _dispatcher(runner, [_formatter("IPS-1", 30354, 2)], logs=logs)
    threading.Timer(0.05, dispatcher.stop_event.set).start()
    results = dispatcher.run(_jobs(3))

    assert {r.exit_code for r in results} == {3007}
    closes = [c for c in calls if "-close" in c]
    assert len(closes) == 1  # only the one before the run - a close now would wait for the server's job
    assert any("Stopped" in m for _, m in logs)


def test_job_running_past_the_timeout_is_ended_and_uses_up_a_thread():
    def runner(command, on_line, should_stop=None):
        if "Out0" in command:
            return _waits_for_stop(command, on_line, should_stop)
        return 0

    logs = []
    dispatcher = _dispatcher(runner, [_formatter("IPS-1", 30354, 2)], logs=logs, job_timeout_seconds=0.05)
    results = dispatcher.run(_jobs(4))

    assert results[0].exit_code == JOB_TIMED_OUT
    assert not results[0].ok
    assert all(r.ok for r in results[1:])
    assert any("timed out" in m and "up to 1 job" in m for _, m in logs)


def test_timeout_on_the_only_thread_takes_the_formatter_out():
    runner_calls = []

    def runner(command, on_line, should_stop=None):
        runner_calls.append(command)
        return _waits_for_stop(command, on_line, should_stop)

    dispatcher = _dispatcher(runner, [_formatter("IPS-1", 30354, 1)], job_timeout_seconds=0.03)
    results = dispatcher.run(_jobs(3))

    assert results[0].exit_code == JOB_TIMED_OUT
    assert [r.exit_code for r in results[1:]] == [NOT_RUN, NOT_RUN]
    assert len([c for c in runner_calls if "-noclose" in c]) == 1


def test_no_timeout_by_default():
    seen = []

    def runner(command, on_line, should_stop=None):
        if "-noclose" in command:
            seen.append(should_stop())
        return 0

    _dispatcher(runner, [_formatter("IPS-1", 30354)]).run(_jobs(1))
    assert seen == [None]


def test_stop_during_the_cache_phase_does_not_announce_the_parallel_phase():
    logs = []
    dispatcher = _dispatcher(_waits_for_stop, [_formatter("IPS-1", 30354, 2)], logs=logs)
    dispatcher.cache_ready = lambda: False
    threading.Timer(0.05, dispatcher.stop_event.set).start()
    dispatcher.run(_jobs(3), first_job_alone=True)
    assert not any("Cache ready" in m for _, m in logs)


def test_close_workflows_closes_on_every_formatter_without_a_health_check():
    servers = FakeServers()
    checked = []
    dispatcher = _dispatcher(servers, [_formatter("IPS-1", 30354), _formatter("IPS-2", 30355)])
    dispatcher.check = lambda f, pscli_path="": checked.append(f.name)
    dispatcher.close_workflows(["a.wfd"])
    assert [(port, args) for port, args in servers.calls] == [(30354, ["-close", "a.wfd"]), (30355, ["-close", "a.wfd"])]
    assert checked == []


def _server_with_abort(answer):
    """Job prints its server job id, then waits to be stopped; `-api abort`
    answers `answer`."""
    calls = []

    def runner(command, on_line, should_stop=None):
        calls.append(command)
        if "-api" in command:
            on_line("OK")
            on_line(answer)
            return 0
        if "-close" in command:
            return 0
        on_line("4.11.2026 20:08:40.586 wfjrc 142")
        return _waits_for_stop(command, on_line, should_stop)

    return runner, calls


def test_stop_aborts_the_running_job_on_the_server():
    runner, calls = _server_with_abort("ok;142 aborted")
    logs = []
    dispatcher = _dispatcher(runner, [_formatter("IPS-1", 30354, 1)], logs=logs)
    threading.Timer(0.05, dispatcher.stop_event.set).start()
    results = dispatcher.run(_jobs(2))

    assert [c[c.index("-api") + 1] for c in calls if "-api" in c] == ["abort 142"]
    assert {r.exit_code for r in results} == {3007}
    assert any("were aborted on their Formatter" in m for _, m in logs)


def test_job_that_cannot_be_aborted_is_reported_as_left_running():
    runner, _ = _server_with_abort("error;Invalid job id 142")
    logs = []
    dispatcher = _dispatcher(runner, [_formatter("IPS-1", 30354, 1)], logs=logs)
    threading.Timer(0.05, dispatcher.stop_event.set).start()
    dispatcher.run(_jobs(1))

    assert any(level == "WARNING" and "error;Invalid job id 142" in m for level, m in logs)
    assert any("1 job(s) could not be aborted" in m for _, m in logs)


def test_timed_out_job_aborted_on_the_server_keeps_the_thread():
    runner, calls = _server_with_abort("ok")
    first = []

    def only_first_hangs(command, on_line, should_stop=None):
        if "-noclose" in command and first:
            return 0
        if "-noclose" in command:
            first.append(command)
        return runner(command, on_line, should_stop)

    logs = []
    dispatcher = _dispatcher(only_first_hangs, [_formatter("IPS-1", 30354, 1)], logs=logs, job_timeout_seconds=0.05)
    results = dispatcher.run(_jobs(3))

    assert results[0].exit_code == JOB_TIMED_OUT
    assert all(r.ok for r in results[1:])  # the only thread was not given up
    assert any("aborted on the server" in m for _, m in logs)


def test_server_result_wins_over_the_client_exit_code():
    """Seen Nov 2026: the job finished with 0 on the server, then the client
    could not write its log file and exited with 1."""
    def runner(command, on_line, should_stop=None):
        if "-close" in command:
            return 0
        on_line("5.11.2026 10:27:54.220 ok;finished;0")
        on_line("Cannot save log into file C:/ProgramData/Quadient/Inspire Designer/InspirePSCLI/default.log")
        return 1

    results = _dispatcher(runner, [_formatter("IPS-1", 30354)]).run(_jobs(1))
    assert results[0].exit_code == 0
    assert results[0].ok


def test_server_result_is_kept_when_the_job_failed():
    def runner(command, on_line, should_stop=None):
        if "-close" in command:
            return 0
        on_line("5.11.2026 10:24:42.381 ok;finished;3")
        return 1

    results = _dispatcher(runner, [_formatter("IPS-1", 30354)]).run(_jobs(1))
    assert results[0].exit_code == 3


def test_lost_connection_moves_the_job_to_another_server():
    ran = []

    def runner(command, on_line, should_stop=None):
        if "-close" in command:
            return 0
        port = int(command[command.index("-p") + 1])
        ran.append(port)
        if port == 30355:
            on_line("Lost connection to server. Jobs may need to be cleaned manually on server.")
            return 1
        on_line("ok;finished;0")
        return 0

    logs = []
    statuses = {"IPS-1": _ready(), "IPS-2": _ready()}
    dispatcher = _dispatcher(runner, [_formatter("IPS-2", 30355, 1), _formatter("IPS-1", 30354, 1)],
                             statuses=statuses, logs=logs)
    results = dispatcher.run(_jobs(1))
    assert ran == [30355, 30354]
    assert results[0].ok and results[0].formatter == "IPS-1"
    assert any("Lost connection to server - Formatter taken out" in m for _, m in logs)


def test_cache_rerun_can_still_move_to_another_server_and_warms_up_again():
    attempts = {}
    events = []

    def runner(command, on_line, should_stop=None):
        if "-close" in command:
            return 0
        port = int(command[command.index("-p") + 1])
        out = command[command.index("-o") + 1]
        attempts[out] = attempts.get(out, 0) + 1
        events.append((port, out, attempts[out]))
        if attempts[out] == 1 and out != "Out0":
            on_line("Critical error 0166:Internal Data Input: Data file D:\\c\\cc.tsd cannot be created. (CacherCC)")
            return 3
        if port == 30355 and attempts[out] == 2:
            on_line("Lost connection to server. Jobs may need to be cleaned manually on server.")
            return 1
        time.sleep(0.02)
        return 0

    f1, f2 = _formatter("IPS-1", 30354, 4), _formatter("IPS-2", 30355, 4)
    results = _dispatcher(runner, [f1, f2]).run(_jobs(4))
    assert all(r.ok for r in results)
    reruns_on_ips2 = [e for e in events if e[0] == 30355 and e[2] == 2]
    assert len(reruns_on_ips2) == 1  # warm-up: one re-run job first; it lost the server
    assert all(r.formatter == "IPS-1" for r in results)


def test_warns_when_the_cache_files_to_wait_for_never_appear():
    logs = []
    dispatcher = _dispatcher(FakeServers(), [_formatter("IPS-1", 30354, 2)], logs=logs)
    dispatcher.cache_ready = lambda: False
    dispatcher.run(_jobs(2), first_job_alone=True)
    assert any("never appeared" in m for _, m in logs)
    assert not any("Cache ready" in m for _, m in logs)
