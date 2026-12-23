"""Text and choice helpers the screens show the same way: log line colours
and highlights, dropdown choices and filtering, shortening a long path,
picker start folders, and how a Formatters / timeout value is written back.

Moved out of gui_widgets.py / gui_combobox.py / gui_editors.py (no behaviour
change) so the CustomTkinter and the PySide6 window share one copy. Nothing
here draws anything.
"""

from __future__ import annotations

import queue
import re
from pathlib import Path, PureWindowsPath
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple, TypeVar

from ..output_file_type import DATA_CODECS, file_types_for_output_kind

T = TypeVar("T")

NO_FILE_TYPE = "(none)"
FILE_TYPE_CHOICES = [NO_FILE_TYPE] + file_types_for_output_kind(None)  # kind unknown: every type
NO_CODEC = "(default)"  # no -datacodec: the workflow's Data Output setting
CODEC_CHOICES = [NO_CODEC, *DATA_CODECS]

# Log colours: any line with the *word* Warning / Error (InspireCLI's
# "Warning 0114:...", "Error 1234:...", or our own WARNING/ERROR messages).
LOG_COLORS = {"ERROR": "#b71c1c", "WARNING": "#1565c0", "INFO": "#333333"}
_ERROR_WORD = re.compile(r"\berror\b", re.IGNORECASE)
_WARNING_WORD = re.compile(r"\bwarning\b", re.IGNORECASE)

LOG_MAX_LINES = 5000  # oldest lines leave the log panel beyond this (the run log file keeps every line)
# Log panel right-click item: jumps to the last line, and the log follows new
# lines again (it only follows while the view is at the end).
LOG_SCROLL_TO_END = "Scroll to end"


def log_tag_for(message: str, level: str) -> str:
    """Colour tag for one log line: ERROR (dark red) if the level is ERROR or
    the line contains the word "Error"; else WARNING (blue) for a WARNING
    level or the word "Warning"; else INFO. Whole words only, so names like
    `CC_ZipcodeError` or `-useerrorrecoveringLayout1` stay uncoloured."""
    if level == "ERROR" or _ERROR_WORD.search(message):
        return "ERROR"
    if level == "WARNING" or _WARNING_WORD.search(message):
        return "WARNING"
    return "INFO"


# Coloured spans inside a log line (text colour only, on top of the line's
# own colour): InspireCLI's progress through the batch file and which
# workflow version it actually opened - the quickest check that the ICM
# branch / approval state picked the right one.
HIGHLIGHT_COLORS = {"foreground": "#7b1fa2"}
_PROCESSING_LINE = re.compile(r"Processing line \d+ of \d+:", re.IGNORECASE)
_OPENING_WORKFLOW = re.compile(r"Opening workflow\b.*?\b(?P<version>version\s+\d+)", re.IGNORECASE)
# "Status message 0884:Running module Group_G_eMail-E_TaxReport." -> the module
# name (may contain spaces / parentheses), without the closing period - the
# end is found in code (_running_module_span), not by a backtracking regex.
_RUNNING_MODULE = re.compile(r"Running module (?=\S)", re.IGNORECASE)


def log_highlights(message: str) -> List[Tuple[int, int]]:
    """(start, end) character spans to colour in one log line:

    - "Processing line 3 of 5:" (any numbers)
    - "Opening workflow" and its "version <n>", e.g. in
      `Opening workflow vcs:B:Develop:S:DEV//Work/x.wfd version 31 27.10.2026`
    - the module name after "Running module", e.g. `Group_G_eMail-E_TaxReport`
    """
    spans: List[Tuple[int, int]] = []
    processing = _PROCESSING_LINE.search(message)
    if processing is not None:
        spans.append(processing.span())
    opening = _OPENING_WORKFLOW.search(message)
    if opening is not None:
        spans.append((opening.start(), opening.start() + len("Opening workflow")))
        spans.append(opening.span("version"))
    running = _running_module_span(message)
    if running is not None:
        spans.append(running)
    return spans


def _running_module_span(message: str) -> Optional[Tuple[int, int]]:
    """Span of the module name after "Running module", without trailing
    whitespace and one closing period."""
    match = _RUNNING_MODULE.search(message)
    if match is None:
        return None
    end = len(message.rstrip())
    if message[match.end():end].endswith("."):
        end -= 1
    return (match.end(), end) if end > match.end() else None


def take_batch(source: "queue.Queue[T]", limit: int) -> List[T]:
    """Up to `limit` items from `source` without blocking."""
    items: List[T] = []
    while len(items) < limit:
        try:
            items.append(source.get_nowait())
        except queue.Empty:
            break
    return items


def filter_choices(values: List[str], query: str) -> List[str]:
    """Values matching `query`: every whitespace-separated term must be a
    case-insensitive substring. Values that *start* with the whole query
    come first; otherwise the original order is kept. Empty query -> all."""
    terms = query.lower().split()
    if not terms:
        return list(values)
    matches = [v for v in values if all(term in v.lower() for term in terms)]
    prefix = query.strip().lower()
    return [v for v in matches if v.lower().startswith(prefix)] + [
        v for v in matches if not v.lower().startswith(prefix)
    ]


def slash_path(chosen: str) -> str:
    """A path picked in a file dialog, written with / separators (as config.yaml
    keeps them). Windows rules on every OS, so "C:\\a\\b" -> "C:/a/b" in the
    Linux tests too (Path(...).as_posix() leaves the backslashes there)."""
    return PureWindowsPath(chosen).as_posix()


def elide_middle(text: str, fits: Callable[[str], bool], ellipsis: str = "…") -> str:
    """Longest "start…end" version of `text` for which `fits(candidate)` is
    true (e.g. "fits the label's pixel width"). Keeps the end - the file name
    - slightly favoured. Returns `text` unchanged if it already fits, and just
    the ellipsis if nothing does."""
    if fits(text):
        return text
    low, high = 0, len(text)  # number of original characters kept
    best = ellipsis
    while low <= high:
        keep = (low + high) // 2
        head = keep // 2
        tail = keep - head
        candidate = text[:head] + ellipsis + (text[-tail:] if tail else "")
        if fits(candidate):
            best, low = candidate, keep + 1
        else:
            high = keep - 1
    return best


def initial_dir_for(resolved_value: str) -> Optional[str]:
    """Folder a picker should open in for a field whose (placeholder-resolved)
    value is `resolved_value`: the value itself if it is a folder, else its
    parent folder if that exists, else None (let the OS choose)."""
    value = resolved_value.strip()
    if not value:
        return None
    path = Path(value)
    if path.is_dir():
        return str(path)
    # A bare word like "BANK_STM" has parent "." - that is not a location the
    # value points to, so don't open the app's working folder for it.
    if str(path.parent) not in ("", ".") and path.parent != path and path.parent.is_dir():
        return str(path.parent)
    return None


def format_timeout_for_display(seconds: float) -> str:
    """`45.0` -> "45" (not "45.0") when it's a whole number - the field is
    typed in seconds, and config.yaml's `timeoutSeconds` is stored as a plain
    number, so round-tripping a value the user typed as "45" shouldn't grow a
    ".0" it never had.
    """
    if seconds == int(seconds):
        return str(int(seconds))
    return str(seconds)


def formatter_row_to_dict(values: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One Formatters row (plain values) -> its `formatters[]` YAML entry, or
    None for a row without a host (skipped, like a blank Outputs row).
    Numbers stay as typed text when they are not whole numbers, so
    FormatterConfig.from_dict reports them on Generate / Test instead of the
    value silently disappearing on Save."""
    host = str(values.get("host", "")).strip()
    if not host:
        return None
    entry: Dict[str, Any] = {
        "name": str(values.get("name", "")).strip() or host,
        "host": host,
        "enabled": bool(values.get("enabled", True)),
    }
    for key in ("port", "httpPort", "maxThreads"):
        text = str(values.get(key, "")).strip()
        if text:
            entry[key] = int(text) if text.isdigit() else text
    return entry


def inputs_to_dict(rows: Iterable[Tuple[str, str]]) -> Dict[str, str]:
    """Inputs / External Workflows rows (name, value) -> their YAML map.
    Both trimmed; a row without a name is skipped; a repeated name keeps the
    last row's value."""
    result: Dict[str, str] = {}
    for name, value in rows:
        if name.strip():
            result[name.strip()] = value.strip()
    return result


def external_tool_to_dict(path: str, arguments: str, timeout_text: str) -> Optional[Dict[str, Any]]:
    """One External Tools row -> its `externalTools[]` entry, or None for a
    row without a path. An empty or non-numeric timeout means no limit
    (AppConfig.from_dict tolerates the same in a hand-edited file)."""
    path = path.strip()
    if not path:
        return None
    entry: Dict[str, Any] = {"path": path}
    if arguments.strip():
        entry["arguments"] = arguments.strip()
    if timeout_text.strip():
        try:
            entry["timeoutSeconds"] = float(timeout_text.strip())
        except ValueError:
            pass
    return entry


def cacher_to_dict(name: str, enabled: bool, path: str, clear: bool, wait: bool) -> Optional[Dict[str, Any]]:
    """One Cacher row -> its `parameters.cachers[]` entry, or None for a row
    without a name. The path is kept while "Use" is off (only greyed out)."""
    if not name.strip():
        return None
    return {
        "name": name.strip(),
        "enabled": bool(enabled),
        "path": path.strip(),
        "clearBeforeRun": bool(clear),
        "waitBeforeParallel": bool(wait),
    }


def param_input_to_dict(module_name: str, command: str, value: str) -> Optional[Dict[str, str]]:
    """One Param Inputs row -> its `parameters.paramInputs[]` entry, or None for a row without a module."""
    if not module_name.strip():
        return None
    return {"moduleName": module_name.strip(), "command": command.strip(), "value": value.strip()}


class ParamChoices:
    """The ParamInput (command, module) pairs read from a workflow, for the
    Param Inputs dropdowns. Same rules as the CustomTkinter ParamInputsEditor."""

    def __init__(self, params: Iterable[Tuple[str, str]] = ()) -> None:
        self.modules_by_command: Dict[str, List[str]] = {}
        self.commands_by_module: Dict[str, List[str]] = {}
        for command, module in params:
            modules = self.modules_by_command.setdefault(command, [])
            if module not in modules:
                modules.append(module)
            commands = self.commands_by_module.setdefault(module, [])
            if command not in commands:
                commands.append(command)

    @property
    def modules(self) -> List[str]:
        return list(self.commands_by_module)

    @property
    def commands(self) -> List[str]:
        return list(self.modules_by_command)

    def commands_for(self, module: str) -> List[str]:
        """That module's own commands, or every command when `module` is
        empty or not one of the workflow's ParamInput modules."""
        return list(self.commands_by_module.get(module.strip(), self.commands))

    def only_module_for(self, command: str) -> Optional[str]:
        """The module, when `command` exists in exactly one ParamInput module."""
        modules = self.modules_by_command.get(command, [])
        return modules[0] if len(modules) == 1 else None


def file_type_choices(kind: Optional[str]) -> List[str]:
    """File type dropdown values for an output of `kind` ("Output" / "Data
    Output" from the .wfd; None = unknown: every type), "(none)" first."""
    return [NO_FILE_TYPE] + file_types_for_output_kind(kind)


def file_type_mismatch(name: str, kind: Optional[str], file_type: str) -> Optional[str]:
    """"<name>: <type> is not a <kind> type" when a chosen File type does not
    fit the output's kind read from the .wfd, else None."""
    file_type = file_type.strip()
    if kind and file_type and file_type != NO_FILE_TYPE and file_type not in file_type_choices(kind):
        return f"{name}: {file_type} is not a {kind} type"
    return None


def output_to_dict(module_name: str, file_type: str, config: str, filename: str, codec: str) -> Optional[Dict[str, Any]]:
    """One Outputs row -> its `parameters.outputs[]` entry, or None for a row
    without a module. "(none)" / "(default)" are left out; the codec is kept
    even for a non-Data type (it is only sent with a Data Output type)."""
    module_name = module_name.strip()
    if not module_name:
        return None
    entry: Dict[str, Any] = {"moduleName": module_name, "config": config.strip()}
    if file_type.strip() and file_type.strip() != NO_FILE_TYPE:
        entry["fileType"] = file_type.strip()
    if filename.strip():
        entry["filename"] = filename.strip()
    if codec.strip() and codec.strip() != NO_CODEC:
        entry["dataCodec"] = codec.strip()
    return entry
