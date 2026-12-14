"""Program version: one X.Y.Z value in inspirecli/__init__.py, used by the
GUI (title / About), the CLI and build_exe.spec."""

import re
from pathlib import Path

import inspirecli
from inspirecli import cli

ROOT = Path(__file__).resolve().parent.parent


def test_version_is_plain_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", inspirecli.__version__)


def test_cli_version_flag_prints_it_without_running(capsys):
    assert cli.main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == f"Inspire CLI Generator {inspirecli.__version__}"


def test_build_spec_reads_the_same_version_pattern():
    # build_exe.spec parses __init__.py with this regex (it can't import the
    # package); keep the assignment in a form it can find.
    init = (ROOT / "inspirecli" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__\s*=\s*"(\d+)\.(\d+)\.(\d+)"', init, re.MULTILINE)
    assert match is not None
    assert ".".join(match.groups()) == inspirecli.__version__
