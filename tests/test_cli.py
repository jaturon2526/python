"""inspirecli.cli.main: the config path is required and must exist - a
missing one is reported, never raised and never replaced by another
config.yaml."""

from unittest.mock import patch

import pytest

from inspirecli import cli


def test_missing_config_returns_1_with_one_clear_line(caplog):
    with patch.object(cli, "generate") as generate:
        code = cli.main(["nope.yaml"])
    assert code == 1
    generate.assert_not_called()
    assert "Failed to load configuration" in caplog.text
    assert "nope.yaml" in caplog.text
    assert "Traceback" not in caplog.text


@pytest.mark.parametrize("argv", [[], [""], ["  "]])
def test_no_config_path_is_an_error_with_usage(argv, caplog, tmp_path, monkeypatch):
    # A config.yaml where the old fallback search looked must not be used.
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "config.yaml").write_text("settings: {}\n", encoding="utf-8")
    (tmp_path / "config.yaml").write_text("settings: {}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    with patch.object(cli, "generate") as generate:
        code = cli.main(argv)
    assert code == 2
    generate.assert_not_called()
    assert "No configuration file given" in caplog.text
    assert "Usage:" in caplog.text


def test_a_folder_is_not_a_config_file(caplog, tmp_path):
    with patch.object(cli, "generate") as generate:
        code = cli.main([str(tmp_path)])
    assert code == 1
    generate.assert_not_called()


def test_an_existing_config_path_is_generated(tmp_path):
    config = tmp_path / "my.yaml"
    config.write_text("settings: {}\n", encoding="utf-8")
    with patch.object(cli, "generate") as generate:
        generate.return_value.success = True
        code = cli.main([str(config)])
    assert code == 0
    assert generate.call_args.args[0] == config


def test_cli_imports_no_window_library():
    # The Linux build (build_cli_linux.spec) leaves Tk, Qt and Pillow out:
    # anything the CLI imports must work without them.
    import subprocess
    import sys

    code = (
        "import sys, inspirecli.cli; "
        "print([m for m in sys.modules if m.split('.')[0] in "
        "('tkinter', 'customtkinter', 'PySide6', 'PIL') or m.startswith('inspirecli.gui')])"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"
