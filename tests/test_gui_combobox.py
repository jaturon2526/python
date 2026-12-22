"""SearchableComboBox pure logic: the search filter and the popup's
placement on the field's own monitor."""

from inspirecli.gui_combobox import _SearchPopup, monitor_work_area, popup_position
from inspirecli.ui_core.display import filter_choices

VALUES = [
    "CreditCardWfd-CC_PickupReport",
    "CreditCardWfd-CC_ReturnFile",
    "CreditCardWfd-CC_Preview",
    "PreviewOnly",
]


def test_empty_query_returns_everything_in_order():
    assert filter_choices(VALUES, "") == VALUES
    assert filter_choices(VALUES, "   ") == VALUES


def test_match_is_case_insensitive_substring():
    assert filter_choices(VALUES, "RETURN") == ["CreditCardWfd-CC_ReturnFile"]


def test_every_word_must_match():
    assert filter_choices(VALUES, "cc report") == ["CreditCardWfd-CC_PickupReport"]
    assert filter_choices(VALUES, "cc nothing") == []


def test_names_starting_with_the_query_come_first():
    assert filter_choices(VALUES, "preview") == ["PreviewOnly", "CreditCardWfd-CC_Preview"]


# ------------------------------------------------- popup placement (multi-monitor)

PRIMARY = (0, 0, 1920, 1040)
RIGHT_MONITOR = (1920, 0, 4480, 1400)
LEFT_MONITOR = (-1680, 0, 0, 1010)


def test_popup_opens_right_under_the_field():
    assert popup_position((100, 200, 300, 228), 260, 300, PRIMARY) == (100, 230)


def test_popup_stays_on_a_secondary_monitor_to_the_right():
    # Regression: clamping to the primary screen's width pulled it back to monitor 1.
    assert popup_position((2500, 300, 2700, 328), 260, 300, RIGHT_MONITOR) == (2500, 330)


def test_popup_stays_on_a_monitor_with_negative_coordinates():
    assert popup_position((-1500, 100, -1300, 128), 260, 300, LEFT_MONITOR) == (-1500, 130)


def test_popup_opens_above_when_no_room_below():
    assert popup_position((100, 900, 300, 928), 260, 300, PRIMARY) == (100, 598)


def test_popup_is_pushed_left_at_the_monitors_right_edge():
    assert popup_position((4400, 100, 4470, 128), 260, 300, RIGHT_MONITOR) == (4220, 130)


def test_unknown_monitor_keeps_the_popup_under_the_field():
    assert popup_position((2500, 300, 2700, 328), 260, 300, None) == (2500, 330)


def test_monitor_work_area_is_none_off_windows(monkeypatch):
    monkeypatch.setattr("inspirecli.gui_combobox.sys.platform", "linux")
    assert monitor_work_area(10, 10) is None

class _FakePopup:
    """Stands in for `_SearchPopup` so its focus rule runs without a display."""

    def __init__(self, focused):
        self._closed = False
        self._focused = focused
        self.closed = False
        self.refocused = False
        self._search = self
        self.child = object()

    def focus_get(self):
        return self._focused

    def _is_inside(self, widget):
        return widget is self.child

    def close(self):
        self.closed = True

    def focus_force(self):
        self.refocused = True


def test_popup_closes_when_another_program_takes_the_focus():
    popup = _FakePopup(focused=None)
    _SearchPopup._close_if_focus_left(popup)
    assert popup.closed


def test_popup_stays_open_when_focus_goes_back_to_the_main_window():
    # First open after a file dialog: Windows gives the focus back to the
    # main window right after the popup appears - it must not close.
    popup = _FakePopup(focused=object())
    _SearchPopup._close_if_focus_left(popup)
    assert not popup.closed
    assert popup.refocused


def test_popup_keeps_focus_inside_itself():
    popup = _FakePopup(focused=None)
    popup._focused = popup.child
    _SearchPopup._close_if_focus_left(popup)
    assert not popup.closed and not popup.refocused
