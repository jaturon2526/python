"""Small persisted "app state" file - *not* part of config.yaml's schema.

Currently holds exactly one thing: the path of the config.yaml the user had
open last time, so the GUI can reopen it automatically next launch instead of
always falling back to `config_loader.resolve_config_file()`'s fixed search
locations (see `gui.InspireCliApp._try_load_default_config`).

Deliberately its own tiny JSON file rather than a new config.yaml section:
this is state *about* which config.yaml to use, so it has to exist
independently of any particular one (in particular, before any config.yaml
has ever been chosen). Stored as `app_state.json` next to wherever
`config_loader.resolve_config_file()` looks for config.yaml (the current
working directory) - the same place `config/`, `job-config/` and `secret.key`
already live, so this doesn't introduce a new "per-OS-user profile folder"
convention that nothing else in this app uses.

Also holds, under the `expanded_sections` key, whether each collapsible
Configuration group (Settings/Path/ICM/Database/Inputs/Param Inputs/Outputs)
was left expanded (▼) or collapsed (▶) - purely a screen-layout preference,
same reasoning as `last_config_path`: it isn't part of config.yaml's schema
and needs to exist independently of any one config file.

`gui` picks the window `python main.py` / the exe opens with no arguments:
"tk" (the CustomTkinter window, the default) or "qt" (the PySide6 window).
Switched by editing app_state.json by hand; anything else means "tk". So it
can be found there, the program adds `"gui": "tk"` (as the first key) when
the key is missing - on start (ensure_gui_choice) and whenever it saves the
file - and never changes a value that is there.

Tolerant of a missing, empty, or corrupt/unrecognized-shape file - same
philosophy as `AppConfig.from_dict` ignoring unknown config.yaml fields: a
problem here should never stop the app from starting, it should just mean
"nothing remembered yet". Layout is a flat dict on purpose so a future key
(last window size, last sash width, ...) can be added later without
disturbing `last_config_path` or `expanded_sections`.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, Optional

from .fs_utils import atomic_write_text

log = logging.getLogger("app_state")

STATE_FILE_NAME = "app_state.json"

GUI_TK = "tk"
GUI_QT = "qt"
GUI_CHOICES = (GUI_TK, GUI_QT)


def _state_file_path() -> Path:
    return Path.cwd() / STATE_FILE_NAME


def _read_state() -> Dict[str, Any]:
    path = _state_file_path()
    if not path.is_file():
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:  # noqa: BLE001 - corrupt/unreadable file is never fatal
        log.warning("Ignoring unreadable %s: %s", path, e)
        return {}
    return data if isinstance(data, dict) else {}


def _write_state(data: Dict[str, Any]) -> None:
    if "gui" not in data:  # always written, first, so the window choice can be found and edited
        data = {"gui": GUI_TK, **data}
    path = _state_file_path()
    try:
        atomic_write_text(path, json.dumps(data, indent=2))
    except (OSError, TypeError, ValueError) as e:  # failing to remember is never fatal
        log.warning("Could not write %s: %s", path, e)


def load_last_config_path() -> Optional[Path]:
    """Returns the last-used config.yaml path, or None if nothing's been
    remembered yet (first-ever run, state file missing/corrupt, or the
    field just isn't there). Does *not* check whether the path still exists
    on disk - that's the caller's job (see gui.py), since "remembered but
    gone" and "never remembered" call for different log messages.
    """
    value = _read_state().get("last_config_path")
    if not isinstance(value, str) or not value:
        return None
    return Path(value)


def save_last_config_path(path: Path) -> None:
    state = _read_state()
    state["last_config_path"] = str(path)
    _write_state(state)


def load_expanded_sections() -> Dict[str, bool]:
    """Returns {section_key: was_expanded} for whichever collapsible
    Configuration sections have a remembered state. A key simply missing
    means "never toggled from its own default yet" - callers fall back to
    each section's own `start_expanded` default (see gui.py), so a state
    file from before this feature existed (or one missing a key because a
    new section was added later) behaves exactly like "nothing remembered".

    Any entry whose value isn't a plain bool is dropped rather than raising -
    same tolerate-and-ignore approach as load_last_config_path.
    """
    value = _read_state().get("expanded_sections")
    if not isinstance(value, dict):
        return {}
    return {k: v for k, v in value.items() if isinstance(k, str) and isinstance(v, bool)}


def save_expanded_sections(states: Dict[str, bool]) -> None:
    state = _read_state()
    state["expanded_sections"] = dict(states)
    _write_state(state)



def load_gui_choice() -> str:
    """The window to open: `gui` in app_state.json ("tk" / "qt", any case),
    else "tk". Read only - set by hand."""
    value = _read_state().get("gui")
    choice = value.strip().lower() if isinstance(value, str) else ""
    return choice if choice in GUI_CHOICES else GUI_TK


def ensure_gui_choice() -> None:
    """Adds `"gui": "tk"` to app_state.json when the key is missing (or
    there is no file yet). A file that cannot be read is left alone - it may
    be a hand edit with a typo, still to be fixed."""
    path = _state_file_path()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict) or "gui" in data:
            return
    else:
        data = {}
    _write_state(data)
