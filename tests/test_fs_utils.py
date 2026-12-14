"""Tests for fs_utils.atomic_write_text."""

from pathlib import Path
from unittest.mock import patch

import pytest

from inspirecli.fs_utils import atomic_write_text


def test_writes_new_file_and_creates_parent_dirs(tmp_path: Path) -> None:
    target = tmp_path / "a" / "b" / "config.yaml"
    atomic_write_text(target, "hello: ไทย\n")
    assert target.read_text(encoding="utf-8") == "hello: ไทย\n"


def test_replaces_existing_content(tmp_path: Path) -> None:
    target = tmp_path / "config.yaml"
    target.write_text("old", encoding="utf-8")
    atomic_write_text(target, "new")
    assert target.read_text(encoding="utf-8") == "new"


def test_failure_keeps_original_file_and_leaves_no_temp_file(tmp_path: Path) -> None:
    target = tmp_path / "config.yaml"
    target.write_text("original", encoding="utf-8")

    with patch("inspirecli.fs_utils.os.replace", side_effect=OSError("disk full")):
        with pytest.raises(OSError, match="disk full"):
            atomic_write_text(target, "half-written")

    assert target.read_text(encoding="utf-8") == "original"
    assert [p.name for p in tmp_path.iterdir()] == ["config.yaml"]
