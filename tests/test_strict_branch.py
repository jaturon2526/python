"""ICM "Strict branch (FBNI)": branches go into vcs paths as FBNI:<branch>
(no fallback to Main) instead of B:<branch>. On InspireCLI R17 SP5 only the
FBNI form gave an External Workflow the same Develop version as the parent."""

from inspirecli.app_config import IcmConfig
from inspirecli.config_loader import resolve_value
from inspirecli.inspire_service import describe_icm, icm_location_path

PATH = "vcs://Work/5_KTC (TKTC)/X/KTC_STM_GROUP-G_EXTERNAL_PART.wfd"


def _icm(**kw):
    base = {"server": "s", "user": "u", "password": "p", "approval_state": "DEV", "preferred_branches": "Develop"}
    base.update(kw)
    return IcmConfig(**base)


def test_strict_branch_needs_an_explicit_true():
    assert IcmConfig.from_dict({"server": "s", "user": "u", "password": "p"}).strict_branch is False
    assert IcmConfig.from_dict({"server": "s", "user": "u", "password": "p", "strictBranch": True}).strict_branch


def test_default_mode_keeps_b():
    assert icm_location_path(PATH, _icm()).startswith("vcs:B:Develop:S:DEV//Work/")


def test_strict_mode_uses_fbni_for_every_branch():
    assert icm_location_path(PATH, _icm(strict_branch=True)).startswith("vcs:FBNI:Develop:S:DEV//Work/")
    two = _icm(strict_branch=True, preferred_branches="Develop, Hotfix")
    assert icm_location_path(PATH, two).startswith("vcs:FBNI:Develop:FBNI:Hotfix:S:DEV//")


def test_strict_mode_with_only_main_or_no_branch_adds_no_branch():
    assert icm_location_path(PATH, _icm(strict_branch=True, preferred_branches="Main")).startswith("vcs:S:DEV//")
    assert icm_location_path(PATH, _icm(strict_branch=True, preferred_branches="", approval_state="")) == PATH


def test_placeholder_follows_the_mode():
    tree = {"icm": {"preferredBranches": "Develop", "approvalState": "DEV", "strictBranch": True}}
    assert resolve_value("vcs:${icm.location}PI//Work/x.wfd", tree) == "vcs:FBNI:Develop:S:DEV:PI//Work/x.wfd"


def test_log_line_says_strict():
    assert "strict - FBNI" in describe_icm(_icm(strict_branch=True))
    assert "strict" not in describe_icm(_icm())
