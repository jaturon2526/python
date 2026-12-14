"""ui_core.form_model: config tree <-> form field values, shared by every screen."""

from inspirecli.config_loader import new_config_tree
from inspirecli.ui_core.form_model import (
    CHECK_FIELDS,
    ENGINE_FIELD,
    LIST_FIELDS,
    PASSWORD_FIELDS,
    TEXT_FIELDS,
    fields_from_tree,
    tree_from_fields,
)


def test_every_field_key_is_listed_once():
    keys = list(TEXT_FIELDS) + list(CHECK_FIELDS) + list(LIST_FIELDS) + [ENGINE_FIELD]
    assert len(keys) == len(set(keys))
    assert set(keys) == set(fields_from_tree({}))
    assert set(PASSWORD_FIELDS) <= set(TEXT_FIELDS)


def test_empty_config_shows_the_defaults():
    fields = fields_from_tree({})
    assert fields["settings.enabled"] is True  # older configs without the key keep generating
    assert fields["icm.useIcm"] is True
    assert fields["icm.preferredBranches"] == "Main"
    assert fields["icm.strictBranch"] is False
    assert fields["externalToolsEnabled"] is False  # only an explicit true runs External Tools
    assert fields[ENGINE_FIELD] == "InspireCLI"
    assert fields["app.jobTimeoutMinutes"] == ""
    assert fields["parameters.inputs"] == {}
    assert fields["parameters.outputs"] == []


def test_unknown_engine_and_zero_timeout():
    fields = fields_from_tree({"app": {"defaultProcessType": "Other", "jobTimeoutMinutes": "0"}})
    assert fields[ENGINE_FIELD] == "InspireCLI"
    assert fields["app.jobTimeoutMinutes"] == ""


def test_passwords_go_through_reveal():
    seen = []

    def reveal(value, key):
        seen.append((value, key))
        return f"plain:{value}"

    fields = fields_from_tree({"icm": {"password": "ENC2:a"}, "database": {"password": "ENC2:b"}}, reveal)
    assert fields["icm.password"] == "plain:ENC2:a"
    assert seen == [("ENC2:a", "icm.password"), ("ENC2:b", "database.password")]


def test_text_is_trimmed_but_passwords_are_kept_as_typed():
    fields = fields_from_tree({})
    fields.update({"icm.server": "  icm  ", "icm.password": " pw ", "icm.preferredBranches": "  "})
    tree = tree_from_fields({}, fields)
    assert tree["icm"]["server"] == "icm"
    assert tree["icm"]["password"] == " pw "
    assert tree["icm"]["preferredBranches"] == "Main"  # blank -> the default


def test_timeout_number_text_and_blank():
    fields = fields_from_tree({"app": {"name": "x", "jobTimeoutMinutes": 30}})
    assert tree_from_fields({"app": {"name": "x", "jobTimeoutMinutes": 30}}, fields)["app"] == {
        "name": "x", "defaultProcessType": "InspireCLI", "jobTimeoutMinutes": 30,
    }
    fields["app.jobTimeoutMinutes"] = "soon"
    assert tree_from_fields({}, fields)["app"]["jobTimeoutMinutes"] == "soon"  # validation reports it later
    fields["app.jobTimeoutMinutes"] = ""
    assert "jobTimeoutMinutes" not in tree_from_fields({"app": {"jobTimeoutMinutes": 5}}, fields)["app"]


def test_sections_the_form_does_not_show_are_kept_in_place():
    raw = {"custom": {"keep": 1}, "settings": {"template": "a.wfd"}, "app": {"name": "gen"}}
    tree = tree_from_fields(raw, fields_from_tree(raw))
    assert list(tree)[:3] == ["custom", "settings", "app"]
    assert tree["custom"] == {"keep": 1}
    assert tree["app"]["name"] == "gen"


def test_a_new_config_round_trips_unchanged():
    form = tree_from_fields({}, fields_from_tree({"icm": {"server": "icm"}, "parameters": {"outputs": [{"moduleName": "O"}]}}))
    tree = new_config_tree(form)
    assert tree_from_fields(tree, fields_from_tree(tree)) == tree
