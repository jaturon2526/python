"""DataCacher support: config model, command flags, `-h` parsing and the
CacherEditor's row logic (bound onto a stub - no Tk window needed)."""

from types import SimpleNamespace

import pytest

from inspirecli.app_config import CacherEntry, ConfigFieldError, ParametersConfig
from inspirecli.gui_editors import CacherEditor
from inspirecli.inspire_service import (
    WorkflowCacher,
    cacher_args,
    create_batch_command,
    parse_workflow_cachers,
    parse_workflow_inputs,
    parse_workflow_param_inputs,
)

HELP_TEXT = """\
Usage: InspireCLI <workflow> [options]
Workflow parameters:
-difPostFunction Location
  Script file
-usecacheDataCacher9GovWfd Bool
  Use DataCacherDataCacher9
-difDataCacher9GovWfd Location
  Cache file locationDataCacher9
-jobNameParamInput1 String
  JobName
Outputs:
Print_PS (Output)
"""


# ------------------------------------------------------------------ config


def test_cacher_entry_defaults_to_disabled_and_empty_path():
    entry = CacherEntry.from_dict({"name": " DataCacher9GovWfd "})
    assert entry == CacherEntry("DataCacher9GovWfd", enabled=False, path="")


def test_only_an_explicit_true_enables_a_cacher():
    assert CacherEntry.from_dict({"name": "C", "enabled": True}).enabled is True
    assert CacherEntry.from_dict({"name": "C", "enabled": "true"}).enabled is False


def test_cacher_without_name_is_rejected():
    with pytest.raises(ConfigFieldError):
        CacherEntry.from_dict({"enabled": True})
    with pytest.raises(ConfigFieldError):
        CacherEntry.from_dict({"name": "  "})


def test_parameters_reads_cachers_and_old_configs_without_them():
    params = ParametersConfig.from_dict(
        {"cachers": [{"name": "DataCacher9GovWfd", "enabled": True, "path": "D:/cache/gov.tsd"}]}
    )
    assert params.cachers == [CacherEntry("DataCacher9GovWfd", True, "D:/cache/gov.tsd")]
    assert ParametersConfig.from_dict({"inputs": {"A": "a.csv"}}).cachers == []


def test_same_name_in_cacher_and_inputs_is_rejected():
    with pytest.raises(ConfigFieldError, match="both Cacher and Inputs"):
        ParametersConfig.from_dict({"inputs": {"C": "x.tsd"}, "cachers": [{"name": "C", "enabled": True}]})


def test_duplicate_cacher_names_are_rejected():
    with pytest.raises(ConfigFieldError, match="more than once"):
        ParametersConfig.from_dict({"cachers": [{"name": "C"}, {"name": "C"}]})


# ------------------------------------------------------------------ command


def test_enabled_cacher_passes_usecache_true_and_its_cache_file():
    assert cacher_args(CacherEntry("C9", True, "D:/cache/c9.tsd")) == [
        "-usecacheC9", '"true"', "-difC9", '"D:/cache/c9.tsd"',
    ]


def test_enabled_cacher_without_path_keeps_the_workflow_default_location():
    assert cacher_args(CacherEntry("C9", True, "")) == ["-usecacheC9", '"true"']


def test_disabled_cacher_passes_only_usecache_false():
    assert cacher_args(CacherEntry("C9", False, "D:/cache/c9.tsd")) == ["-usecacheC9", '"false"']


def test_batch_command_puts_cacher_flags_before_inputs():
    command = create_batch_command(
        wfd_path="t.wfd", output_name="Out", output_filename=None, config_path="Out.job",
        inputs={"PostFunction": "p.txt"}, param_inputs=[], output_type=None, working_path="w",
        cachers=[CacherEntry("C9", True, "c9.tsd")],
    )
    assert command.index("-usecacheC9") < command.index("-difC9") < command.index("-difPostFunction")


# ------------------------------------------------------------------ -h parsing


def test_parse_workflow_cachers_reads_usecache_flags_with_their_label():
    assert parse_workflow_cachers(HELP_TEXT) == [WorkflowCacher("DataCacher9GovWfd", "Use DataCacherDataCacher9")]


def test_cache_file_dif_is_not_listed_as_an_input():
    assert [i.name for i in parse_workflow_inputs(HELP_TEXT)] == ["PostFunction"]
    assert parse_workflow_inputs(HELP_TEXT)[0].kind == "Script file"


def test_usecache_flag_is_not_mistaken_for_a_param_input():
    assert [(p.command, p.module) for p in parse_workflow_param_inputs(HELP_TEXT)] == [("jobName", "ParamInput1")]


# ------------------------------------------------------------------ editor


class _Value:
    def __init__(self, value):
        self.value = value
        self.state = "normal"
        self.values = []

    def get(self):
        return self.value

    def configure(self, state=None, values=None):
        if state is not None:
            self.state = state
        if values is not None:
            self.values = list(values)


class _FakeEditor:
    to_list = CacherEditor.to_list
    set_known_cachers = CacherEditor.set_known_cachers
    _refresh_row_state = staticmethod(CacherEditor._refresh_row_state)

    def __init__(self, rows):
        self.known_cachers = []
        self.rows = [
            {
                "use": _Value(1 if enabled else 0), "name": _Value(name), "path": _Value(path),
                "browse": _Value(""), "clear": _Value(1 if clear else 0), "wait": _Value(1 if wait else 0),
            }
            for name, enabled, path, *rest in rows
            for clear, wait in [(rest[0] if rest else False, rest[1] if len(rest) > 1 else False)]
        ]


def test_editor_to_list_skips_blank_names_and_keeps_path_when_disabled():
    editor = _FakeEditor([(" C9 ", True, " D:/c9.tsd ", True, True), ("", True, "x"), ("C10", False, "D:/c10.tsd")])
    assert editor.to_list() == [
        {"name": "C9", "enabled": True, "path": "D:/c9.tsd", "clearBeforeRun": True, "waitBeforeParallel": True},
        {"name": "C10", "enabled": False, "path": "D:/c10.tsd", "clearBeforeRun": False, "waitBeforeParallel": False},
    ]


def test_unticking_use_greys_out_the_cache_file():
    editor = _FakeEditor([("C9", False, "D:/c9.tsd")])
    row = editor.rows[0]
    editor._refresh_row_state(row)
    assert row["path"].state == "disabled"
    assert row["browse"].state == "disabled"
    assert row["clear"].state == "disabled"
    assert row["wait"].state == "disabled"
    row["use"].value = 1
    editor._refresh_row_state(row)
    assert row["path"].state == "normal"
    assert row["browse"].state == "normal"


def test_set_known_cachers_fills_existing_rows_dropdowns():
    editor = _FakeEditor([("", True, "")])
    editor.set_known_cachers(["DataCacher9GovWfd"])
    assert editor.rows[0]["name"].values == ["DataCacher9GovWfd"]
    assert editor.known_cachers == ["DataCacher9GovWfd"]


# ------------------------------------------------------------------ clear before run


def test_clear_before_run_needs_an_explicit_true():
    assert CacherEntry.from_dict({"name": "C"}).clear_before_run is False
    assert CacherEntry.from_dict({"name": "C", "clearBeforeRun": True}).clear_before_run is True
    assert CacherEntry.from_dict({"name": "C", "clearBeforeRun": "yes"}).clear_before_run is False


def test_wait_before_parallel_needs_an_explicit_true():
    assert CacherEntry.from_dict({"name": "C"}).wait_before_parallel is False
    assert CacherEntry.from_dict({"name": "C", "waitBeforeParallel": True}).wait_before_parallel is True
    assert CacherEntry.from_dict({"name": "C", "waitBeforeParallel": "yes"}).wait_before_parallel is False


def test_load_passes_wait_to_each_row():
    added = []
    editor = _FakeEditor([("Old", True, "D:/old.tsd")])
    editor.remove_row = lambda row: editor.rows.remove(row)
    editor.add_row = lambda *args: added.append(args)
    CacherEditor.load(editor, [
        {"name": "Main", "enabled": True, "path": "D:/m.tsd", "clearBeforeRun": True, "waitBeforeParallel": True},
        {"name": "Card", "enabled": True, "path": "D:/c.tsd"},
    ])
    assert editor.rows == []
    assert added == [("Main", True, "D:/m.tsd", True, True), ("Card", True, "D:/c.tsd", False, False)]


def test_add_row_builds_a_wait_checkbox_that_follows_use():
    from unittest.mock import MagicMock, patch

    import inspirecli.gui_editors as gui_editors

    boxes = []

    def checkbox(*args, **kwargs):
        box = MagicMock(name=kwargs.get("text"))
        box.text = kwargs.get("text")
        boxes.append(box)
        return box

    fake_ctk = MagicMock()
    fake_ctk.CTkCheckBox.side_effect = checkbox
    editor = SimpleNamespace(rows=[], rows_frame=None, known_cachers=[], _browse_cache_file=None, wait_enabled=True,
                             remove_row=None, _refresh_row_state=CacherEditor._refresh_row_state)
    with patch.object(gui_editors, "ctk", fake_ctk), \
            patch.object(gui_editors, "SearchableComboBox", MagicMock()), \
            patch.object(gui_editors, "attach_entry_context_menu", MagicMock()), \
            patch.object(gui_editors, "_remove_button", MagicMock()):
        CacherEditor.add_row(editor, "Main", True, "D:/m.tsd", clear=False, wait=True)
    row = editor.rows[0]
    by_text = {box.text: box for box in boxes}
    assert row["wait"] is by_text["Wait"]
    by_text["Wait"].select.assert_called_once()
    by_text["Clear"].deselect.assert_called_once()
    row["wait"].configure.assert_called_with(state="normal")


def test_hint_wraps_only_when_the_width_changes():
    from inspirecli.gui_editors import _wrap_to

    label = _Value("")
    calls = []
    label.configure = lambda **kwargs: calls.append(kwargs)
    _wrap_to(label, 400)
    _wrap_to(label, 400)
    _wrap_to(label, 50)
    assert calls == [{"wraplength": 392}, {"wraplength": 200}]


def test_wait_is_greyed_out_unless_the_engine_is_pscli():
    editor = _FakeEditor([("C9", True, "D:/c9.tsd", True, True), ("C10", False, "D:/c10.tsd")])
    editor.set_wait_enabled = CacherEditor.set_wait_enabled.__get__(editor)
    editor.set_wait_enabled(False)  # InspireCLI
    assert [row["wait"].state for row in editor.rows] == ["disabled", "disabled"]
    assert editor.rows[0]["clear"].state == "normal"  # only Wait follows the engine
    assert editor.to_list()[0]["waitBeforeParallel"] is True  # the tick is kept and saved
    editor.set_wait_enabled(True)  # InspirePSCLI
    assert [row["wait"].state for row in editor.rows] == ["normal", "disabled"]  # C10: "Use" is off
    assert editor.wait_enabled is True
