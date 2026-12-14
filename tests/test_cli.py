"""inspirecli.cli.main: a missing config.yaml is reported, not raised."""

from pathlib import Path
from unittest.mock import patch

from inspirecli import cli
from inspirecli.config_loader import ConfigNotFoundError


def test_missing_config_returns_1_with_one_clear_line(caplog):
    with patch.object(cli, "resolve_config_file", side_effect=ConfigNotFoundError([Path("nope.yaml")])), \
            patch.object(cli, "generate") as generate:
        code = cli.main(["nope.yaml"])
    assert code == 1
    generate.assert_not_called()
    assert "Failed to load configuration" in caplog.text
    assert "nope.yaml" in caplog.text
    assert "Traceback" not in caplog.text
