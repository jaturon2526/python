"""Tests for resources.find_manual / manual_candidates."""

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from inspirecli import resources


def test_from_source_the_manual_is_in_the_project_folder():
    expected = Path(resources.__file__).resolve().parent.parent / "manual" / "index.html"
    assert resources.manual_candidates() == [expected]


def test_the_shipped_manual_exists():
    assert resources.find_manual().is_file()


def test_frozen_exe_prefers_the_copy_next_to_the_exe_then_the_bundle(tmp_path):
    exe = tmp_path / "dist" / "InspireCliGenerator.exe"
    with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", str(exe)), patch.object(
        sys, "_MEIPASS", str(tmp_path / "bundle"), create=True
    ):
        assert resources.manual_candidates() == [
            exe.parent / "manual" / "index.html",
            tmp_path / "bundle" / "manual" / "index.html",
        ]


def test_missing_manual_raises_with_the_places_it_looked(tmp_path):
    with patch.object(resources, "manual_candidates", return_value=[tmp_path / "nope.html"]):
        with pytest.raises(FileNotFoundError, match="nope.html"):
            resources.find_manual()
