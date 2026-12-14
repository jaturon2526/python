"""browse_entry_row helpers: which folder the picker opens in, which picker."""

from unittest.mock import patch

import pytest

gui_widgets = pytest.importorskip("inspirecli.gui_widgets")


def test_initial_dir_is_the_folder_or_the_files_folder(tmp_path):
    file = tmp_path / "a.txt"
    file.write_text("x", encoding="utf-8")
    assert gui_widgets._initial_dir(str(tmp_path)) == str(tmp_path)
    assert gui_widgets._initial_dir(str(file)) == str(tmp_path)


def test_initial_dir_is_none_when_empty_or_missing(tmp_path):
    assert gui_widgets._initial_dir("") is None
    assert gui_widgets._initial_dir(str(tmp_path / "nope" / "x.txt")) is None


@pytest.mark.parametrize(
    ("kind", "dialog"),
    [("dir", "askdirectory"), ("save_file", "asksaveasfilename"), ("open_file", "askopenfilename")],
)
def test_ask_path_uses_the_picker_for_the_kind(kind, dialog):
    with patch.object(gui_widgets.filedialog, dialog, return_value="C:/x") as picker:
        assert gui_widgets._ask_path(kind, "Select X", None, [gui_widgets.ALL_FILES]) == "C:/x"
    picker.assert_called_once()
