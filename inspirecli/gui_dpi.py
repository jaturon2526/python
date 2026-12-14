"""Rescale for a monitor's Scale only after the window stops moving
(CustomTkinter on Windows).

CustomTkinter checks every 100 ms which monitor the window is on. When it
moves to a monitor with another Scale (e.g. laptop 125 % <-> external 100 %)
it fades the window and redraws every widget for the new scale - with this
form's hundreds of widgets that froze the window in the middle of the drag
(reported Nov 2026, v1.16.5).

v1.16.6 fixed the scale after start-up instead; text was then too large or
too small on the other monitor (v1.16.7 feedback). Now the rescale still
happens - the window matches every monitor as before - but only once the
window has stayed in one place for SETTLE_SECONDS: dragging stays smooth and
the one redraw comes after the window is dropped.

ScalingTracker is CustomTkinter's internal class (customtkinter 5.2 - 6.x);
if it is not found the program keeps CustomTkinter's own behaviour.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional, Tuple

log = logging.getLogger("gui")

CHECK_MS = 100  # CustomTkinter's own check interval
SETTLE_SECONDS = 0.4  # the window must not move for this long before a rescale


def _scaling_tracker() -> Optional[Any]:
    try:
        from customtkinter.windows.widgets.scaling import ScalingTracker
    except ImportError:
        return None
    needed = ("check_dpi_scaling", "window_dpi_scaling_dict")
    return ScalingTracker if all(hasattr(ScalingTracker, name) for name in needed) else None


def _position(window: Any) -> Optional[Tuple[int, int]]:
    try:
        if not window.winfo_exists():
            return None
        return window.winfo_x(), window.winfo_y()
    except Exception:  # noqa: BLE001 - a window being destroyed: treat as not moving
        return None


def rescale_after_move(tracker: Optional[Any] = None) -> bool:
    """Patches the tracker as described above. False (nothing changed) when
    CustomTkinter's tracker is not the expected one."""
    tracker = tracker if tracker is not None else _scaling_tracker()
    if tracker is None:
        log.info("CustomTkinter ScalingTracker not found - it rescales while the window is dragged")
        return False
    original_check = tracker.check_dpi_scaling
    settle_ticks = max(1, round(SETTLE_SECONDS * 1000 / CHECK_MS))
    last_position: Dict[Any, Optional[Tuple[int, int]]] = {}
    state = {"still": 0}

    def check_dpi_scaling() -> None:
        windows = list(tracker.window_dpi_scaling_dict)
        moved = False
        for window in windows:
            position = _position(window)
            if position is not None and last_position.get(window) != position:
                moved = True
            last_position[window] = position
        state["still"] = 0 if moved else state["still"] + 1
        if state["still"] >= settle_ticks:
            original_check()  # rescales if the monitor changed, and schedules the next check itself
            return
        for window in windows:  # same hand-off as CustomTkinter: any live window runs the next check
            try:
                window.after(CHECK_MS, tracker.check_dpi_scaling)
                return
            except Exception:  # noqa: BLE001 - destroyed window, try the next one
                continue

    tracker.check_dpi_scaling = staticmethod(check_dpi_scaling)
    return True
