"""ips_client: /isready + /metrics and `InspirePSCLI -api ping` checks
(network and subprocess mocked)."""

import subprocess
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from inspirecli.app_config import FormatterConfig
from inspirecli.ips_client import (
    FormatterStatus,
    check_formatter,
    check_via_http,
    parse_metrics,
)

# Captured from IPS 17.0 SP8 during the Phase 0 tests.
METRICS = """# HELP ips_number_of_connections Number of active connections.
# TYPE ips_number_of_connections gauge
ips_number_of_connections 6
ips_thread_count 4
ips_running_thread_count 3
ips_job_count 18
ips_scheduled_jobs_count 9
ips_5m_utilization 0.33
"""


def _formatter(**kw):
    base = {"name": "IPS-1", "host": "127.0.0.1", "port": 30354, "http_port": 8080, "max_threads": 4}
    base.update(kw)
    return FormatterConfig(**base)


def _response(status, body=""):
    response = MagicMock()
    response.status = status
    response.read.return_value = body.encode()
    response.__enter__.return_value = response
    return response


def test_parse_metrics_skips_comments_and_garbage():
    metrics = parse_metrics(METRICS + "broken\nips_x notanumber\n")
    assert metrics["ips_thread_count"] == 4
    assert metrics["ips_5m_utilization"] == pytest.approx(0.33)
    assert "broken" not in metrics
    assert "ips_x" not in metrics


def test_http_check_reads_ready_and_load():
    def fake_urlopen(url, timeout):
        return _response(200, METRICS if url.endswith("/metrics") else "")

    with patch("inspirecli.ips_client.urllib.request.urlopen", side_effect=fake_urlopen) as mocked:
        status = check_via_http(_formatter())
    assert [c.args[0] for c in mocked.call_args_list] == [
        "http://127.0.0.1:8080/isready", "http://127.0.0.1:8080/metrics",
    ]
    assert status == FormatterStatus(True, True, "http", 4, 3, 9, "")
    assert status.free_threads(4) == 1
    assert status.free_threads(2) == 0  # our own limit is lower than the instance's
    assert "3/4 busy, 1 free" in status.summary(4)
    assert status.short_summary(4) == "✓ 3/4 busy · 1 free"


def test_http_400_on_isready_means_reachable_but_not_ready():
    def fake_urlopen(url, timeout):
        if url.endswith("/isready"):
            raise urllib.error.HTTPError(url, 400, "Bad Request", {}, None)
        return _response(200, METRICS)

    with patch("inspirecli.ips_client.urllib.request.urlopen", side_effect=fake_urlopen):
        status = check_via_http(_formatter())
    assert status.reachable
    assert not status.ready
    assert "HTTP 400" in status.summary(4)


def test_connection_refused_means_not_reachable():
    with patch("inspirecli.ips_client.urllib.request.urlopen",
               side_effect=urllib.error.URLError(ConnectionRefusedError("refused"))):
        status = check_via_http(_formatter())
    assert not status.reachable
    assert status.free_threads(4) is None
    assert status.summary(4).startswith("✗ not reachable")
    assert status.short_summary(4) == "✗ not reachable"


@pytest.mark.parametrize("host", ["evil.com/x?", "user@host", "host:9999", "a b", ""])
def test_host_that_would_change_the_url_is_refused_without_a_request(host):
    with patch("inspirecli.ips_client.urllib.request.urlopen") as mocked:
        status = check_via_http(_formatter(host=host))
    mocked.assert_not_called()
    assert not status.reachable
    assert "Invalid formatter host" in status.error


def test_bracketed_ipv6_host_is_allowed():
    with patch("inspirecli.ips_client.urllib.request.urlopen", return_value=_response(200, METRICS)) as mocked:
        check_via_http(_formatter(host="[::1]"))
    assert mocked.call_args_list[0].args[0] == "http://[::1]:8080/isready"


def test_without_http_port_falls_back_to_pscli_ping():
    completed = subprocess.CompletedProcess([], 0, stdout=b"Connecting to 127.0.0.1:30354\r\nOK\r\nping\r\nok;\r\n")
    with patch("inspirecli.ips_client.subprocess.run", return_value=completed) as run:
        status = check_formatter(_formatter(http_port=None), pscli_path="C:/x/InspirePSCLI.exe")
    assert run.call_args.args[0] == ["C:/x/InspirePSCLI.exe", "-s", "127.0.0.1", "-p", "30354", "-api", "ping"]
    assert status.reachable
    assert status.ready
    assert status.via == "pscli"
    assert "load unknown" in status.summary(4)


def test_pscli_ping_failure_and_timeout():
    failed = subprocess.CompletedProcess([], 1, stdout=b"Connecting to 127.0.0.1:30354\r\nCannot connect\r\n")
    with patch("inspirecli.ips_client.subprocess.run", return_value=failed):
        assert check_formatter(_formatter(http_port=None), "p.exe").error == "Cannot connect"
    with patch("inspirecli.ips_client.subprocess.run", side_effect=subprocess.TimeoutExpired("p", 10)):
        assert "no answer" in check_formatter(_formatter(http_port=None), "p.exe").error


def test_nothing_to_check_with():
    status = check_formatter(_formatter(http_port=None), pscli_path="")
    assert not status.reachable
    assert "no HTTP port" in status.error
