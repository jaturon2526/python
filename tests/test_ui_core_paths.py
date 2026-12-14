"""slash_path: a picked path is written with / on every OS (both windows use it)."""

from inspirecli.ui_core.display import slash_path


def test_backslashes_become_slashes_on_any_os():
    assert slash_path("C:\\data\\new.csv") == "C:/data/new.csv"
    assert slash_path("\\\\server\\share\\in") == "//server/share/in"


def test_slashes_stay():
    assert slash_path("D:/in/data") == "D:/in/data"
