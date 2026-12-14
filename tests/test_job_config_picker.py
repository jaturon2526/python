"""Tests for the Outputs "config (.job)" picker helpers in config_loader."""

import os
import sys

import pytest

from inspirecli.config_loader import resolve_value, to_placeholder_path


def test_file_in_job_config_dir_becomes_a_placeholder_path(tmp_path):
    base = tmp_path / "job-config"
    picked = base / "JsonTransDataOutput.job"
    assert to_placeholder_path(str(picked), str(base)) == "${path.jobConfig}/JsonTransDataOutput.job"


def test_file_in_a_subfolder_keeps_the_subfolder_with_forward_slashes(tmp_path):
    base = tmp_path / "job-config"
    picked = base / "print" / "PrintPS.job"
    assert to_placeholder_path(str(picked), str(base) + os.sep) == "${path.jobConfig}/print/PrintPS.job"


def test_file_outside_job_config_dir_stays_absolute(tmp_path):
    base = tmp_path / "job-config"
    picked = tmp_path / "elsewhere" / "Other.job"
    assert to_placeholder_path(str(picked), str(base)) == picked.as_posix()


def test_sibling_folder_with_same_prefix_is_not_treated_as_inside(tmp_path):
    base = tmp_path / "job-config"
    picked = tmp_path / "job-config2" / "X.job"
    assert to_placeholder_path(str(picked), str(base)) == picked.as_posix()


def test_no_job_config_dir_keeps_absolute_path(tmp_path):
    picked = tmp_path / "X.job"
    assert to_placeholder_path(str(picked), "") == picked.as_posix()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows paths are case-insensitive")
def test_windows_match_is_case_insensitive_but_keeps_original_spelling():
    assert (
        to_placeholder_path("G:/Gradle-Project/Job-Config/RP00.job", "g:/gradle-project/job-config")
        == "${path.jobConfig}/RP00.job"
    )


def test_resolve_value_resolves_against_the_form_and_tolerates_unknowns():
    form = {"path": {"input": "D:/in", "jobConfig": "${path.input}/../job-config"}}
    assert resolve_value("${path.input}/jobs", form) == "D:/in/jobs"
    assert resolve_value("${path.nope}/x", form) == "${path.nope}/x"
