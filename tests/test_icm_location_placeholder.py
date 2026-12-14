"""${icm.location}: the ICM section's branch / approval state as vcs location
parameters, for paths other than the .wfd template (e.g. External Workflow
paths passed in through a ParamInput - the global -icm... flags don't
reach those)."""

import pytest

from inspirecli.config_loader import config_from_raw_tree, resolve_value

CHILD = "vcs:${icm.location}PI//Work/5_KTC (TKTC)/TKTC-KTC-Credit_Card_Statement/KTC_STM_PROUD_EXTERNAL_ALL_PART.wfd"


@pytest.mark.parametrize(
    "icm, expected",
    [
        ({"preferredBranches": "Develop", "approvalState": "DEV"}, "vcs:B:Develop:S:DEV:PI//Work/"),
        ({"preferredBranches": "Develop", "approvalState": ""}, "vcs:B:Develop:PI//Work/"),
        ({"preferredBranches": "", "approvalState": "PROD"}, "vcs:S:PROD:PI//Work/"),
        ({"preferredBranches": "Main", "approvalState": ""}, "vcs:PI//Work/"),
        ({"preferredBranches": "Develop", "approvalState": "DEV", "useIcm": False}, "vcs:PI//Work/"),
        ({}, "vcs:PI//Work/"),  # defaults: Main / no state
    ],
)
def test_location_follows_the_icm_section(icm, expected):
    assert resolve_value(CHILD, {"icm": icm}).startswith(expected)


def test_without_pi_the_colon_before_slashes_is_harmless():
    tree = {"icm": {"preferredBranches": "Develop", "approvalState": "DEV"}}
    assert resolve_value("vcs:${icm.location}//Work/x.wfd", tree) == "vcs:B:Develop:S:DEV://Work/x.wfd"
    assert resolve_value("vcs:${icm.location}//Work/x.wfd", {"icm": {}}) == "vcs://Work/x.wfd"


def test_placeholder_is_resolved_in_param_inputs_for_generation():
    tree = {
        "settings": {"template": "vcs://Work/master.wfd", "inspireLog": "D:/l", "commandLine": "D:/c.txt", "temp": "D:/t"},
        "tools": {"inspireCLI": "InspireCLI.exe"},
        "path": {"input": "D:/in", "output": "D:/o", "jobConfig": "D:/j"},
        "icm": {"server": "s", "user": "u", "password": "p", "preferredBranches": "Develop", "approvalState": "DEV"},
        "parameters": {
            "paramInputs": [{"moduleName": "ParamInput1", "command": "ProudWfd", "value": CHILD}],
        },
    }
    value = config_from_raw_tree(tree).parameters.param_inputs[0].value
    assert value.startswith("vcs:B:Develop:S:DEV:PI//Work/5_KTC (TKTC)/")
