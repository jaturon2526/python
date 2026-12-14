"""Configuration : Execution split (gui.split_weights / left_ratio_for)."""

import pytest

from inspirecli.gui import DEFAULT_LEFT_RATIO, MIN_PANEL_WIDTH, PANEL_PAD, SASH_WIDTH, left_ratio_for, split_weights


def test_default_split_is_40_60():
    assert DEFAULT_LEFT_RATIO == 0.40
    left, right = split_weights(DEFAULT_LEFT_RATIO)
    assert left / (left + right) == pytest.approx(0.40)


@pytest.mark.parametrize("ratio", [0.0, 1.0, -1.0, 2.0])
def test_weights_are_always_positive(ratio):
    left, right = split_weights(ratio)
    assert left >= 1
    assert right >= 1


def test_dragged_width_becomes_a_ratio():
    window = 1440
    columns = window - SASH_WIDTH
    assert left_ratio_for(window, round(columns * 0.5)) == pytest.approx(0.5, abs=0.001)


def test_drag_is_clamped_so_each_panel_keeps_its_minimum():
    window = 1200
    columns = window - SASH_WIDTH
    lo = (MIN_PANEL_WIDTH + PANEL_PAD) / columns
    assert left_ratio_for(window, 0) == pytest.approx(lo)
    assert left_ratio_for(window, columns) == pytest.approx(1 - lo)


def test_tiny_window_never_inverts_the_clamp():
    assert left_ratio_for(400, 100) == pytest.approx(0.5)
