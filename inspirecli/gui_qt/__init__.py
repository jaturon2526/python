"""PySide6 (Qt) desktop window, built step by step next to the CustomTkinter
one (`gui.py`), which stays the default until this one does everything it
does. Open it with ``python main.py --qt`` or ``run_gui_qt.bat``.

Module layout:
  - window.py   main window: header, Configuration / Execution split, config IO
  - widgets.py  CollapsibleSection, ElidedLabel
Everything that is not drawing comes from `inspirecli.ui_core`, the same code
the CustomTkinter window uses.

Sections not moved here yet are shown as a note, and their values are saved
back exactly as they were loaded (see MainWindow.collect_form) - so a Save
from this window never drops a setting it cannot show yet.
"""

from __future__ import annotations


def run_qt() -> int:
    """Opens the Qt window and returns the exit code when it closes."""
    from .window import run

    return run()
