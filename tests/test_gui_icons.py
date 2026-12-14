"""Header-button icons (gui_icons.render_icon) - pure Pillow, no Tk window."""

import pytest

from inspirecli.ui_core.icons import _SOURCE_SCALE, PAINTERS, render_icon


@pytest.mark.parametrize("name", sorted(PAINTERS))
def test_every_icon_renders_with_bottom_padding(name):
    image = render_icon(name, size=18, bottom_pad=5)

    assert image.mode == "RGBA"
    assert image.size == (18 * _SOURCE_SCALE, (18 + 5) * _SOURCE_SCALE)
    alpha = image.getchannel("A")
    assert alpha.getbbox() is not None, "glyph should not be empty"
    # The padding rows under the glyph stay fully transparent - that is what
    # lifts the glyph onto the text baseline.
    pad_top = 18 * _SOURCE_SCALE
    assert alpha.crop((0, pad_top, image.width, image.height)).getbbox() is None


def test_unknown_icon_name_raises_key_error():
    with pytest.raises(KeyError):
        render_icon("does-not-exist")


def test_invalid_colour_raises_value_error():
    with pytest.raises(ValueError):
        render_icon("save", color="white")
