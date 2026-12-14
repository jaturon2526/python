"""Health / load checks for Inspire Production Server (IPS) instances - the
`formatters[]` of the InspirePSCLI engine.

Two ways to ask an instance how it is doing:

- HTTP (preferred), when the instance runs with ``-enablehttpconnections``
  and the formatter has an ``httpPort``: ``/isready`` (200 = running,
  licensed and its ICM reachable; 400 = not ready) and ``/metrics``
  (OpenMetrics text: ``ips_thread_count``, ``ips_running_thread_count``,
  ``ips_scheduled_jobs_count`` ...).
- ``InspirePSCLI -s <host> -p <port> -api ping`` otherwise - tells only
  whether the instance answers, nothing about its load.

Verified against IPS 17.0 SP8 (Phase 0 tests, Nov 2026). The metrics page is
served only over plain HTTP - the IPS manual states HTTPS "ends with an
error" - and it carries no credentials or job data, just counters.
"""

from __future__ import annotations

import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Dict, List, Optional

from .app_config import FormatterConfig
from .console_text import decode_console_text
from .inspire_service import _no_window_kwargs

DEFAULT_TIMEOUT_SECONDS = 5.0


@dataclass(frozen=True)
class FormatterStatus:
    """Result of one check. `reachable` False means the instance did not
    answer at all; `ready` False with `reachable` True means it answered but
    is not ready (e.g. not licensed, ICM down, still starting)."""

    reachable: bool
    ready: bool
    via: str  # "http" or "pscli"
    thread_count: Optional[int] = None
    running_threads: Optional[int] = None
    scheduled_jobs: Optional[int] = None
    error: str = ""

    def free_threads(self, max_threads: int) -> Optional[int]:
        """Threads this program may still use: the lower of our own limit
        and what the instance reports, minus what is running there now
        (other users' jobs included). None when the load is unknown."""
        if self.running_threads is None:
            return None
        capacity = max_threads if self.thread_count is None else min(max_threads, self.thread_count)
        return max(0, capacity - self.running_threads)

    def short_summary(self, max_threads: int) -> str:
        """Fits next to a Formatters row; `summary` (with the error) goes to the log."""
        if not self.reachable:
            return "✗ not reachable"
        if not self.ready:
            return "⚠ not ready"
        if self.running_threads is None:
            return "✓ answers"
        return f"✓ {self.running_threads}/{self.thread_count} busy · {self.free_threads(max_threads)} free"

    def summary(self, max_threads: int) -> str:
        if not self.reachable:
            return f"✗ not reachable - {self.error}" if self.error else "✗ not reachable"
        if not self.ready:
            return f"⚠ not ready - {self.error}" if self.error else "⚠ not ready"
        if self.running_threads is None:
            return "✓ answers (load unknown - set HTTP port for /metrics)"
        free = self.free_threads(max_threads)
        return (
            f"✓ ready - threads {self.running_threads}/{self.thread_count} busy, "
            f"{free} free for us, {self.scheduled_jobs} queued"
        )


def parse_metrics(text: str) -> Dict[str, float]:
    """`name value` lines of an OpenMetrics page; comments (# HELP / # TYPE)
    and anything malformed are skipped."""
    values: Dict[str, float] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            values[parts[0]] = float(parts[1])
        except ValueError:
            continue
    return values


def _metric_int(metrics: Dict[str, float], name: str) -> Optional[int]:
    value = metrics.get(name)
    return None if value is None else int(value)


def _http_get(url: str, timeout: float) -> tuple[int, str]:
    """(status, body); an HTTP error status is returned, not raised."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - fixed http:// URL built below
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


_FORBIDDEN_HOST_CHARS = frozenset("/\\@?# \t")


def _base_url(formatter: FormatterConfig) -> str:
    """Base URL (plain HTTP) for host:httpPort - the host must be a bare name, IPv4 or [IPv6]:
    never a URL with a path, credentials or its own port that would send the
    request somewhere else."""
    host = formatter.host.strip()
    bracketed_ipv6 = host.startswith("[") and host.endswith("]")
    if not host or any(c in _FORBIDDEN_HOST_CHARS for c in host) or (":" in host and not bracketed_ipv6):
        raise ValueError(f"Invalid formatter host {formatter.host!r} - use a host name or IP address only")
    return f"http://{host}:{formatter.http_port}"  # NOSONAR - IPS serves metrics over plain HTTP only


def check_via_http(formatter: FormatterConfig, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> FormatterStatus:
    try:
        base = _base_url(formatter)
        ready_status, _ = _http_get(f"{base}/isready", timeout)
        _, metrics_body = _http_get(f"{base}/metrics", timeout)
    except ValueError as e:
        return FormatterStatus(False, False, "http", error=str(e))
    except OSError as e:  # incl. urllib.error.URLError
        reason = getattr(e, "reason", e)
        return FormatterStatus(False, False, "http", error=str(reason))

    metrics = parse_metrics(metrics_body)
    return FormatterStatus(
        reachable=True,
        ready=ready_status == 200,
        via="http",
        thread_count=_metric_int(metrics, "ips_thread_count"),
        running_threads=_metric_int(metrics, "ips_running_thread_count"),
        scheduled_jobs=_metric_int(metrics, "ips_scheduled_jobs_count"),
        error="" if ready_status == 200 else f"/isready returned HTTP {ready_status}",
    )


def pscli_base_args(pscli_path: str, formatter: FormatterConfig) -> List[str]:
    return [pscli_path, "-s", formatter.host, "-p", str(formatter.port)]


def check_via_pscli(
    formatter: FormatterConfig, pscli_path: str, timeout: float = DEFAULT_TIMEOUT_SECONDS * 2
) -> FormatterStatus:
    command = [*pscli_base_args(pscli_path, formatter), "-api", "ping"]
    try:
        completed = subprocess.run(
            command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            timeout=timeout, check=False, **_no_window_kwargs(),
        )
    except subprocess.TimeoutExpired:
        return FormatterStatus(False, False, "pscli", error=f"no answer within {timeout:g}s")
    except OSError as e:
        return FormatterStatus(False, False, "pscli", error=f"cannot start InspirePSCLI ({e})")

    output = decode_console_text(completed.stdout or b"")
    tail = output.splitlines()[-3:]
    answered = completed.returncode == 0 and any(line.strip().lower().startswith("ok") for line in tail)
    last = (output.strip().splitlines() or ["(no output)"])[-1]
    return FormatterStatus(answered, answered, "pscli", error="" if answered else last)


def check_formatter(
    formatter: FormatterConfig, pscli_path: str = "", timeout: float = DEFAULT_TIMEOUT_SECONDS
) -> FormatterStatus:
    """HTTP when the formatter has an httpPort, otherwise a PSCLI ping."""
    if formatter.http_port:
        return check_via_http(formatter, timeout)
    if pscli_path:
        return check_via_pscli(formatter, pscli_path, timeout * 2)
    return FormatterStatus(False, False, "pscli", error="no HTTP port and no InspirePSCLI.exe configured")
