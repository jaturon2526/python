"""PSCLI engine config: app.defaultProcessType, tools.inspirePSCLI and
formatters[] (Inspire Production Server instances)."""

import pytest

from inspirecli.app_config import (
    DEFAULT_IPS_MAX_THREADS,
    DEFAULT_IPS_PORT,
    AppMeta,
    ConfigFieldError,
    FormatterConfig,
    ToolsConfig,
    _formatters_from,
)
from inspirecli.config_loader import new_config_tree


def test_engine_defaults_to_inspirecli_for_old_configs():
    assert AppMeta.from_dict(None).default_process_type == "InspireCLI"
    assert AppMeta.from_dict({}).uses_pscli is False
    assert AppMeta.from_dict({"defaultProcessType": "InspirePSCLI"}).uses_pscli is True


def test_unknown_engine_is_rejected():
    with pytest.raises(ConfigFieldError, match="defaultProcessType"):
        AppMeta.from_dict({"defaultProcessType": "InspirePSCLi"})


def test_pscli_path_is_optional():
    assert ToolsConfig.from_dict({"inspireCLI": "a.exe"}).inspire_pscli == ""
    assert ToolsConfig.from_dict({"inspireCLI": "a.exe", "inspirePSCLI": "b.exe"}).inspire_pscli == "b.exe"


def test_formatter_defaults():
    f = FormatterConfig.from_dict({"host": " 127.0.0.1 "})
    assert f == FormatterConfig(name="127.0.0.1", host="127.0.0.1", port=DEFAULT_IPS_PORT,
                                http_port=None, max_threads=DEFAULT_IPS_MAX_THREADS, enabled=True)
    assert f.label == "127.0.0.1 (127.0.0.1:30354)"


def test_formatter_full_entry_and_only_explicit_false_disables():
    f = FormatterConfig.from_dict(
        {"name": "IPS-DEV-02", "host": "srv", "port": "30355", "httpPort": 8081, "maxThreads": 2, "enabled": False}
    )
    assert (f.port, f.http_port, f.max_threads, f.enabled) == (30355, 8081, 2, False)
    assert FormatterConfig.from_dict({"host": "srv", "enabled": "no"}).enabled is True


@pytest.mark.parametrize("bad", [{"host": ""}, {"name": "x"}, {"host": "h", "port": "abc"},
                                 {"host": "h", "maxThreads": 0}, {"host": "h", "httpPort": -1}])
def test_invalid_formatter_entries_are_rejected(bad):
    with pytest.raises(ConfigFieldError):
        FormatterConfig.from_dict(bad)


def test_duplicate_formatter_names_are_rejected_case_insensitively():
    with pytest.raises(ConfigFieldError, match="more than once"):
        _formatters_from([{"name": "IPS-1", "host": "a"}, {"name": "ips-1", "host": "b"}])
    assert _formatters_from(None) == []


def test_new_config_copies_formatters():
    current = {"tools": {}, "formatters": [{"name": "IPS-1", "host": "a"}]}
    tree = new_config_tree(current)
    assert tree["formatters"] == current["formatters"]
    assert tree["formatters"] is not current["formatters"]
    assert new_config_tree({})["formatters"] == []


def test_formatters_editor_rows_to_yaml_entries():
    from inspirecli.ui_core.display import formatter_row_to_dict

    assert formatter_row_to_dict({"host": "  ", "name": "x"}) is None
    assert formatter_row_to_dict(
        {"enabled": True, "name": "", "host": " srv ", "port": "30355", "httpPort": "", "maxThreads": "4"}
    ) == {"name": "srv", "host": "srv", "enabled": True, "port": 30355, "maxThreads": 4}
    # Non-numeric text is kept so validation reports it rather than it vanishing on Save.
    assert formatter_row_to_dict({"host": "h", "port": "30x"})["port"] == "30x"


@pytest.mark.parametrize("path", [
    "C:/Program Files/Quadient/Inspire Designer/InspirePSCLI.exe",
    r"C:\Program Files\Quadient\Inspire Designer\inspirepscli.EXE",
    "InspirePSCLI.exe",
    "/opt/Quadient/InspirePSCLI",  # Linux: no .exe
    "InspirePSCLI",
])
def test_right_pscli_executable_is_accepted(path):
    from inspirecli.app_config import INSPIRE_PSCLI_EXE, wrong_executable

    assert wrong_executable(path, INSPIRE_PSCLI_EXE) == ""


def test_swapped_or_other_executable_is_reported():
    from inspirecli.app_config import INSPIRE_CLI_EXE, INSPIRE_PSCLI_EXE, wrong_executable

    pscli = r"C:\Program Files\Quadient\Inspire Designer\InspirePSCLI.exe"
    assert wrong_executable(pscli, INSPIRE_CLI_EXE) == "Expected InspireCLI.exe, got InspirePSCLI.exe"
    assert wrong_executable("C:/x/InspireProductionServer.exe", INSPIRE_PSCLI_EXE).startswith("Expected InspirePSCLI.exe")
    assert wrong_executable("", INSPIRE_PSCLI_EXE) == "Expected InspirePSCLI.exe, got (empty)"
    assert wrong_executable("/opt/Quadient/InspireCLI", INSPIRE_PSCLI_EXE) == "Expected InspirePSCLI.exe, got InspireCLI"


def test_job_timeout_minutes():
    from inspirecli.app_config import AppMeta, ConfigFieldError

    assert AppMeta.from_dict({}).job_timeout_seconds is None
    assert AppMeta.from_dict({"jobTimeoutMinutes": 0}).job_timeout_seconds is None
    assert AppMeta.from_dict({"jobTimeoutMinutes": "15"}).job_timeout_seconds == 900
    for bad in (-1, "abc"):
        try:
            AppMeta.from_dict({"jobTimeoutMinutes": bad})
        except ConfigFieldError as e:
            assert "jobTimeoutMinutes" in str(e)
        else:
            raise AssertionError(f"{bad!r} accepted")
