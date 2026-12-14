"""ParamInputsEditor command filtering by module (pure logic, no Tk window).

The real methods are bound onto a stub, the same approach as
test_gui_encryption.py, so this runs without a display.
"""

from inspirecli.gui_editors import ParamInputsEditor


class _FakeCombo:
    def __init__(self, value=""):
        self.value = value
        self.values = []

    def get(self):
        return self.value

    def set(self, value):
        self.value = value

    def configure(self, values):
        self.values = list(values)


class _FakeEditor:
    def __init__(self, rows):
        self.rows = rows
        self.known_modules = []
        self.known_commands = []
        self._modules_by_command = {}
        self._commands_by_module = {}

    set_known_params = ParamInputsEditor.set_known_params
    commands_for = ParamInputsEditor.commands_for
    _refresh_row_commands = ParamInputsEditor._refresh_row_commands
    _on_command_chosen = ParamInputsEditor._on_command_chosen


PARAMS = [
    ("InputPath", "ParamInput1"),
    ("OutputPath", "ParamInput1"),
    ("InputPath2", "ParamInput2"),
    ("OutputPath2", "ParamInput2"),
    ("Shared", "ParamInput1"),
    ("Shared", "ParamInput2"),
]


def _row(module=""):
    return {"module": _FakeCombo(module), "command": _FakeCombo()}


def test_each_row_only_offers_its_own_modules_commands():
    row1, row2, empty = _row("ParamInput1"), _row("ParamInput2"), _row("")
    editor = _FakeEditor([row1, row2, empty])
    editor.set_known_params(PARAMS)

    assert row1["command"].values == ["InputPath", "OutputPath", "Shared"]
    assert row2["command"].values == ["InputPath2", "OutputPath2", "Shared"]
    # in the order they appear in `-h`
    assert empty["command"].values == ["InputPath", "OutputPath", "InputPath2", "OutputPath2", "Shared"]


def test_changing_the_module_refilters_the_commands():
    row = _row("ParamInput1")
    editor = _FakeEditor([row])
    editor.set_known_params(PARAMS)

    row["module"].set("ParamInput2")
    editor._refresh_row_commands(row)
    assert row["command"].values == ["InputPath2", "OutputPath2", "Shared"]


def test_unknown_module_falls_back_to_all_commands():
    editor = _FakeEditor([])
    editor.set_known_params(PARAMS)
    assert editor.commands_for("Typo1") == editor.known_commands


def test_picking_a_unique_command_fills_module_and_refilters():
    row = _row("")
    editor = _FakeEditor([row])
    editor.set_known_params(PARAMS)

    editor._on_command_chosen(row, "OutputPath2")
    assert row["module"].get() == "ParamInput2"
    assert row["command"].values == ["InputPath2", "OutputPath2", "Shared"]


def test_command_in_several_modules_leaves_module_empty():
    row = _row("")
    editor = _FakeEditor([row])
    editor.set_known_params(PARAMS)

    editor._on_command_chosen(row, "Shared")
    assert row["module"].get() == ""


# ------------------------------------------- "..." picker starting folder

def test_initial_dir_is_the_folder_itself(tmp_path):
    from inspirecli.ui_core.display import initial_dir_for

    assert initial_dir_for(str(tmp_path)) == str(tmp_path)


def test_initial_dir_for_a_file_is_its_folder(tmp_path):
    from inspirecli.ui_core.display import initial_dir_for

    assert initial_dir_for(str(tmp_path / "missing-or-file.txt")) == str(tmp_path)


def test_initial_dir_is_none_for_blank_vcs_or_unresolved_values():
    from inspirecli.ui_core.display import initial_dir_for

    assert initial_dir_for("") is None
    assert initial_dir_for("vcs://Work/ACME BANK/TCCode") is None
    assert initial_dir_for("${path.nope}/x") is None


def test_initial_dir_is_none_for_a_plain_word_value():
    from inspirecli.ui_core.display import initial_dir_for

    assert initial_dir_for("BANK_STM") is None


# ------------------------------------------------- header path elision

def test_elide_middle_keeps_short_text_and_trims_long_text_in_the_middle():
    from inspirecli.ui_core.display import elide_middle

    assert elide_middle("short.yaml", lambda s: len(s) <= 20) == "short.yaml"
    long_path = "G:/python-projects/inspire-cli-generator/python/config/config.yaml"
    result = elide_middle(long_path, lambda s: len(s) <= 30)
    assert len(result) == 30
    assert "…" in result
    assert long_path.startswith(result.split("…")[0])
    assert long_path.endswith(result.split("…")[1])
    assert result.endswith("config.yaml")
    assert elide_middle(long_path, lambda s: False) == "…"
