"""Log-box colouring (Warning blue / Error dark red) and the ICM diagnostics
logged before a run: which branch/approval filters are sent, and a warning
for a .wfd pinned to one ICM version."""

import pytest

from inspirecli.app_config import IcmConfig
from inspirecli.ui_core.display import LOG_COLORS, log_highlights, log_tag_for
from inspirecli.inspire_service import (
    _icm_args,
    build_help_command,
    describe_icm,
    icm_location_path,
    pinned_vcs_version,
)


@pytest.mark.parametrize(
    "message",
    [
        "Warning 0114:Image page counter FCV: cannot load PDF file",
        "20261026 15:19:51.927 Warning 7882:Workflow: ... using included file.",
        "⚠ Warning: Unknown file type 'MULTI'",
    ],
)
def test_lines_with_the_word_warning_are_blue(message):
    assert log_tag_for(message, "INFO") == "WARNING"
    assert LOG_COLORS["WARNING"] == "#1565c0"


@pytest.mark.parametrize(
    "message",
    ["Error 0123:Cannot open file vcs://Work/x.wfd", "✗ InspireCLI error: Inspire Production failed with exit code 2"],
)
def test_lines_with_the_word_error_are_dark_red(message):
    assert log_tag_for(message, "INFO") == "ERROR"
    assert LOG_COLORS["ERROR"] == "#b71c1c"


def test_error_wins_over_warning_and_levels_still_count():
    assert log_tag_for("Warning: retry after Error 5", "INFO") == "ERROR"
    assert log_tag_for("⚠ Outputs not found in the workflow", "WARNING") == "WARNING"
    assert log_tag_for("anything", "ERROR") == "ERROR"


def test_names_containing_error_are_not_coloured():
    assert log_tag_for("Processing 3/7: CreditCardWfd-CC_ZipcodeError", "INFO") == "INFO"
    assert log_tag_for("-useerrorrecoveringLayout1 Bool", "INFO") == "INFO"
    assert log_tag_for("Failed: 0  errors: none", "INFO") == "INFO"


ICM = IcmConfig(server="icm:30353", user="u", password="secret", approval_state="Approved", preferred_branches="Develop")


def test_global_branch_and_approval_flags_are_no_longer_sent():
    # They had no effect in -multiple mode; the vcs path carries them now.
    assert _icm_args(ICM) == ["-icmaddress", "icm:30353", "-icmuser", "u", "-icmpassword", "secret"]


def test_describe_icm_shows_filters_but_never_the_password():
    line = describe_icm(ICM)
    assert "preferred branches: Develop" in line
    assert "approval states: Approved" in line
    assert "secret" not in line


def test_describe_icm_when_not_used():
    assert "not used" in describe_icm(IcmConfig("s", "u", "p", use_icm=False))


def test_pinned_vcs_path_is_detected_and_unpinned():
    path = "vcs:v:30:\\\\Work\\1_DIGITAL (ACME)\\INSURE\\ACME-INSURE-ePolicy\\PROGRAM\\ACME-INSURE-ePolicy.wfd"
    assert pinned_vcs_version(path) == (
        "30",
        "vcs://Work/1_DIGITAL (ACME)/INSURE/ACME-INSURE-ePolicy/PROGRAM/ACME-INSURE-ePolicy.wfd",
    )


@pytest.mark.parametrize("path", ["vcs://Work/A/B.wfd", "D:/local/B.wfd", ""])
def test_normal_paths_are_not_pinned(path):
    assert pinned_vcs_version(path) is None


def test_run_warns_about_a_pinned_template():
    from types import SimpleNamespace

    from inspirecli.runner import _warn_pinned_vcs_paths

    config = SimpleNamespace(
        icm=ICM,
        settings=SimpleNamespace(template="vcs:v:30:\\\\Work\\A\\B.wfd"),
        parameters=SimpleNamespace(inputs={"PostFunction": "vcs://Work/F/PostFunction.txt"}, external_workflows={}),
    )
    logged = []
    _warn_pinned_vcs_paths(config, lambda message, level: logged.append((level, message)))
    assert len(logged) == 1
    level, message = logged[0]
    assert level == "WARNING"
    assert "pinned to ICM version 30" in message
    assert "vcs://Work/A/B.wfd" in message


# ------------------------------------------- branch / approval state in the vcs path

DEV = IcmConfig(server="s", user="u", password="p", approval_state="DEV", preferred_branches="Develop")


@pytest.mark.parametrize(
    "path",
    [
        "vcs://Work/1_DIGITAL (ACME)/INSURE/ACME-INSURE-ePolicy/PROGRAM/ACME-INSURE-ePolicy.wfd",
        "vcs:\\\\Work\\1_DIGITAL (ACME)\\INSURE\\ACME-INSURE-ePolicy\\PROGRAM\\ACME-INSURE-ePolicy.wfd",
    ],
)
def test_branch_and_state_go_into_the_vcs_path(path):
    assert icm_location_path(path, DEV) == (
        "vcs:B:Develop:S:DEV//Work/1_DIGITAL (ACME)/INSURE/ACME-INSURE-ePolicy/PROGRAM/ACME-INSURE-ePolicy.wfd"
    )


def test_lists_keep_their_order_and_special_characters_are_escaped():
    icm = IcmConfig("s", "u", "p", approval_state="Verified, Default", preferred_branches="Dev:1, Main")
    assert icm_location_path("vcs://W/x.wfd", icm) == "vcs:B:Dev\\:1:B:Main:S:Verified:S:Default//W/x.wfd"


@pytest.mark.parametrize(
    "path",
    ["vcs:v:30:\\\\Work\\x.wfd", "vcs:FBNI:Develop//Work/x.wfd", "D:/local/x.wfd", "Statement.wfd"],
)
def test_explicit_location_parameters_and_local_paths_are_left_alone(path):
    assert icm_location_path(path, DEV) == path


def test_nothing_is_added_without_filters_or_without_icm():
    assert icm_location_path("vcs://W/x.wfd", IcmConfig("s", "u", "p", preferred_branches=" ")) == "vcs://W/x.wfd"
    off = IcmConfig("s", "u", "p", approval_state="DEV", preferred_branches="Develop", use_icm=False)
    assert icm_location_path("vcs://W/x.wfd", off) == "vcs://W/x.wfd"


def test_read_from_wfd_uses_the_same_path():
    command = build_help_command("InspireCLI.exe", "vcs://W/x.wfd", DEV)
    assert command[-2:] == ["vcs:B:Develop:S:DEV//W/x.wfd", "-h"]


def test_no_branch_adds_no_b_parameter():
    states_only = IcmConfig("s", "u", "p", approval_state="DEV", preferred_branches="")
    assert icm_location_path("vcs://W/x.wfd", states_only) == "vcs:S:DEV//W/x.wfd"
    nothing = IcmConfig("s", "u", "p", approval_state="", preferred_branches="")
    assert icm_location_path("vcs://W/x.wfd", nothing) == "vcs://W/x.wfd"


def test_default_main_branch_alone_adds_nothing():
    main_only = IcmConfig("s", "u", "p", preferred_branches="Main")
    assert icm_location_path("vcs://W/x.wfd", main_only) == "vcs://W/x.wfd"
    assert icm_location_path("vcs://W/x.wfd", IcmConfig("s", "u", "p", approval_state="PROD")) == "vcs:S:PROD//W/x.wfd"


# ------------------------------------------------- "Opening workflow ... version N" highlight


def test_opening_workflow_and_its_version_are_highlighted():
    line = (
        "20261027 10:01:02.708 Opening workflow vcs:B:Develop:S:DEV//Work/1_DIGITAL (ACME)/x.wfd "
        "version 31 27.10.2026 10:01:02.708."
    )
    spans = log_highlights(line)
    assert [line[start:end] for start, end in spans] == ["Opening workflow", "version 31"]


def test_processing_line_counter_is_coloured_for_any_numbers():
    line = "20261027 10:01:02.649 Processing line 3 of 5: '\"vcs:B:Develop//Work/x.wfd\" -o \"Print_PS\"'."
    assert [line[start:end] for start, end in log_highlights(line)] == ["Processing line 3 of 5:"]
    line = "Processing line 12 of 120: '...'"
    assert [line[start:end] for start, end in log_highlights(line)] == ["Processing line 12 of 120:"]


def test_highlight_is_text_colour_only():
    from inspirecli.ui_core.display import HIGHLIGHT_COLORS

    assert set(HIGHLIGHT_COLORS) == {"foreground"}


def test_module_name_after_running_module_is_coloured():
    line = "Status message 0884:Running module Group_G_eMail-E_TaxReport."
    assert [line[a:b] for a, b in log_highlights(line)] == ["Group_G_eMail-E_TaxReport"]
    line = "Status message 0884:Running module SUMMARY_REPORT(%f.%e)  Split by group1."
    assert [line[a:b] for a, b in log_highlights(line)] == ["SUMMARY_REPORT(%f.%e)  Split by group1"]


def test_other_lines_have_no_highlight():
    assert log_highlights("Status message 0881:Reading config file G:/job-config/gen-pdf.job.") == []
    assert log_highlights("Opening workflow without a version number") == []
