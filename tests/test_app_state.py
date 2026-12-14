"""Tests for app_state.py - the "last opened config.yaml" memory used by
gui.py's _try_load_default_config. Every test runs with cwd pointed at a
throwaway tmp_path (via monkeypatch.chdir) since app_state.json is read/
written next to the current working directory, same as
config_loader.resolve_config_file().
"""


from inspirecli import app_state


def test_load_returns_none_when_no_state_file_exists(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert app_state.load_last_config_path() is None


def test_save_then_load_round_trips_the_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "somewhere" / "config.yaml"

    app_state.save_last_config_path(config_path)

    assert app_state.load_last_config_path() == config_path
    assert (tmp_path / app_state.STATE_FILE_NAME).is_file()


def test_load_ignores_a_corrupt_json_file(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / app_state.STATE_FILE_NAME).write_text("{not valid json", encoding="utf-8")

    assert app_state.load_last_config_path() is None


def test_load_ignores_a_json_file_that_is_not_an_object(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / app_state.STATE_FILE_NAME).write_text("[1, 2, 3]", encoding="utf-8")

    assert app_state.load_last_config_path() is None


def test_load_ignores_missing_or_wrong_typed_key(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    state_file = tmp_path / app_state.STATE_FILE_NAME

    state_file.write_text('{"some_other_key": "x"}', encoding="utf-8")
    assert app_state.load_last_config_path() is None

    state_file.write_text('{"last_config_path": 123}', encoding="utf-8")
    assert app_state.load_last_config_path() is None

    state_file.write_text('{"last_config_path": ""}', encoding="utf-8")
    assert app_state.load_last_config_path() is None


def test_save_preserves_other_keys_already_in_the_state_file(tmp_path, monkeypatch):
    """Flat-dict-on-purpose (per app_state.py's docstring) so a future key
    can be added without this one having to know about it - saving
    last_config_path should not clobber whatever else is already there.
    """
    monkeypatch.chdir(tmp_path)
    state_file = tmp_path / app_state.STATE_FILE_NAME
    state_file.write_text('{"some_future_key": "keep-me"}', encoding="utf-8")

    app_state.save_last_config_path(tmp_path / "config.yaml")

    import json

    on_disk = json.loads(state_file.read_text(encoding="utf-8"))
    assert on_disk["some_future_key"] == "keep-me"
    assert on_disk["last_config_path"] == str(tmp_path / "config.yaml")


def test_save_overwrites_a_previously_saved_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    first = tmp_path / "first.yaml"
    second = tmp_path / "second.yaml"

    app_state.save_last_config_path(first)
    app_state.save_last_config_path(second)

    assert app_state.load_last_config_path() == second


# ---------------------------------------------------------- expanded_sections


def test_load_expanded_sections_returns_empty_dict_when_nothing_saved(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert app_state.load_expanded_sections() == {}


def test_save_then_load_expanded_sections_round_trips(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    states = {"settings": False, "path": True, "icm": False}

    app_state.save_expanded_sections(states)

    assert app_state.load_expanded_sections() == states


def test_expanded_sections_and_last_config_path_do_not_clobber_each_other(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config_path = tmp_path / "config.yaml"

    app_state.save_last_config_path(config_path)
    app_state.save_expanded_sections({"settings": False})
    app_state.save_last_config_path(config_path)  # saved again, after sections

    assert app_state.load_last_config_path() == config_path
    assert app_state.load_expanded_sections() == {"settings": False}


def test_load_expanded_sections_drops_non_bool_values(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / app_state.STATE_FILE_NAME).write_text(
        '{"expanded_sections": {"settings": false, "path": "yes", "icm": 1}}', encoding="utf-8"
    )

    assert app_state.load_expanded_sections() == {"settings": False}


def test_load_expanded_sections_ignores_wrong_shaped_value(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / app_state.STATE_FILE_NAME).write_text(
        '{"expanded_sections": ["settings", "path"]}', encoding="utf-8"
    )

    assert app_state.load_expanded_sections() == {}
