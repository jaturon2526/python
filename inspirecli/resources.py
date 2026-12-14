"""Locating files that ship with the app (currently the HTML user manual),
both when running from source and from the PyInstaller-built .exe."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional

MANUAL_RELATIVE = Path("manual") / "index.html"


def manual_candidates() -> List[Path]:
    """Where the user manual may live, in priority order.

    - Built .exe: a `manual/` folder next to the .exe first (build_exe.bat
      and CI copy it there, so it stays openable after the app exits), then
      the copy bundled inside the .exe (extracted to sys._MEIPASS at runtime).
    - From source: `<project>/manual/index.html`.
    """
    if getattr(sys, "frozen", False):
        candidates = [Path(sys.executable).resolve().parent / MANUAL_RELATIVE]
        bundle_dir = getattr(sys, "_MEIPASS", None)
        if bundle_dir:
            candidates.append(Path(bundle_dir) / MANUAL_RELATIVE)
        return candidates
    return [Path(__file__).resolve().parent.parent / MANUAL_RELATIVE]


def find_manual() -> Path:
    """First existing manual file; raises FileNotFoundError listing where it looked."""
    candidates = manual_candidates()
    for path in candidates:
        if path.is_file():
            return path
    tried = "\n".join(f"  - {p}" for p in candidates)
    raise FileNotFoundError(f"User manual not found. Looked in:\n{tried}")


APP_ICON = Path(__file__).resolve().parent / "assets" / "app.ico"  # bundled at the same place in the exe
APP_USER_MODEL_ID = "Chanwanich.InspireCliGenerator"


def find_app_icon() -> Optional[Path]:
    """The program icon (inspirecli/assets/app.ico), or None if it is missing -
    a window then simply keeps its toolkit's default icon."""
    return APP_ICON if APP_ICON.is_file() else None


def set_windows_app_id() -> None:
    """Groups the windows under the program's own taskbar button and icon -
    run from source they would otherwise show as python.exe. Windows only;
    harmless anywhere else."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError):
        pass
