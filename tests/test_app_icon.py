"""The program icon (inspirecli/assets/app.ico) and the window title."""

import pytest
from PIL import Image

from inspirecli import resources
from inspirecli.ui_core.icons import APP_ICON_SIZES, render_app_icon, save_app_icon


def test_icon_file_is_there_with_every_size():
    icon = resources.find_app_icon()
    assert icon is not None and icon.name == "app.ico"
    with Image.open(icon) as image:
        assert sorted(image.info["sizes"]) == [(size, size) for size in APP_ICON_SIZES]


def test_checked_in_icon_matches_the_painter(tmp_path):
    """Regenerate with `python -m inspirecli.ui_core.icons` after changing render_app_icon."""
    fresh = tmp_path / "app.ico"
    save_app_icon(fresh)
    with Image.open(fresh) as new, Image.open(resources.APP_ICON) as checked_in:
        for size in (16, 48, 256):
            new.size = checked_in.size = (size, size)
            assert new.convert("RGBA").tobytes() == checked_in.convert("RGBA").tobytes(), size


def test_icon_has_a_see_through_background_and_thumb_hole():
    image = render_app_icon(256)
    assert image.getpixel((2, 2))[3] == 0  # corner
    assert image.getpixel((180, 166))[3] == 0  # thumb hole
    assert image.getpixel((128, 132))[3] == 255  # palette


def test_missing_icon_is_not_an_error(monkeypatch, tmp_path):
    monkeypatch.setattr(resources, "APP_ICON", tmp_path / "missing.ico")
    assert resources.find_app_icon() is None


def test_set_windows_app_id_never_raises():
    resources.set_windows_app_id()


def test_qt_window_title_and_icon(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from inspirecli import __version__
    from inspirecli.gui_qt.window import MainWindow

    QApplication.instance() or QApplication([])
    monkeypatch.chdir(tmp_path)
    window = MainWindow()
    try:
        assert window.windowTitle() == f"Inspire CLI Generator v{__version__}"  # no "(Qt preview)"
    finally:
        window.close()
    assert not QIcon(str(resources.APP_ICON)).isNull()
