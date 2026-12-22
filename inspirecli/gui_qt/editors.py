"""Row-list editors of the Qt window - the Qt counterparts of gui_editors.py.
Each one has the same small contract the window relies on: `load(<yaml
value>)` fills the rows, `to_dict()` / `to_list()` reads them back (through
the ui_core.display helpers the CustomTkinter editors use too).

Step 5a: Inputs, External Workflows, External Tools. Step 5b: Cacher, Formatters.
Step 5c: Param Inputs and the Read from .wfd bar. Step 5d: Outputs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..config_loader import to_placeholder_path
from ..output_file_type import is_data_output_type
from ..ui_core.command_line import (
    PASTE_COMMAND_TEXT,
    PASTE_COMMAND_TIP,
    PASTE_COMMAND_TITLE,
    PasteCommandError,
    parse_pasted_command,
)
from ..ui_core.display import (
    CODEC_CHOICES,
    NO_CODEC,
    NO_FILE_TYPE,
    cacher_to_dict,
    external_tool_to_dict,
    file_type_choices,
    file_type_mismatch,
    format_timeout_for_display,
    formatter_row_to_dict,
    initial_dir_for,
    inputs_to_dict,
    output_to_dict,
    param_input_to_dict,
    ParamChoices,
    slash_path,
)
from .combobox import SearchableComboBox
from .widgets import ALL_FILES, ask_path, file_filter_text

ResolveValue = Callable[[str], str]  # "${path.input}/x.csv" -> "D:/in/x.csv"

_SMALL_BUTTON_STYLE = """
QPushButton {{ background: {color}; color: white; border: none; border-radius: 4px; min-width: 26px; padding: 3px 4px; }}
QPushButton:hover {{ background: {hover}; }}
"""


def small_button(text: str, color: str, hover: str, tooltip: str, command: Callable[[], None]) -> QPushButton:
    button = QPushButton(text)
    button.setStyleSheet(_SMALL_BUTTON_STYLE.format(color=color, hover=hover))
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(command)
    return button


def remove_button(command: Callable[[], None]) -> QPushButton:
    """The red ✕ every row editor uses."""
    return small_button("✕", "#c0392b", "#922b21", "Remove this row", command)


def picker_button(tooltip: str, command: Callable[[], None]) -> QToolButton:
    button = QToolButton()
    button.setText("...")
    button.setToolTip(tooltip)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(command)
    return button


class RowListEditor(QWidget):
    """Rows stacked above a "+ Add ..." button. A subclass builds one row
    widget in `_build_row`; this class adds, removes and reorders them."""

    ADD_TEXT = "+ Add"

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.rows: List[QWidget] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout = QVBoxLayout()
        self._rows_layout.setSpacing(4)
        layout.addLayout(self._rows_layout)
        self.add_button = QPushButton(self.ADD_TEXT)
        self.add_button.setProperty("primary", True)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.clicked.connect(lambda: self.add_row())
        # A subclass may add its own buttons after "+ Add ..." (External Tools: Paste command).
        self.buttons_layout = QHBoxLayout()
        self.buttons_layout.addWidget(self.add_button)
        self.buttons_layout.addStretch(1)
        layout.addLayout(self.buttons_layout)

    def add_row(self, *values: Any) -> QWidget:
        row = self._build_row(*values)
        self.rows.append(row)
        self._rows_layout.addWidget(row)
        return row

    def _build_row(self, *values: Any) -> QWidget:
        raise NotImplementedError

    def remove_row(self, row: QWidget) -> None:
        self.rows.remove(row)
        self._rows_layout.removeWidget(row)
        row.deleteLater()

    def move_row(self, row: QWidget, direction: int) -> None:
        """Swaps `row` with its neighbour (-1 up, +1 down); the screen order
        is the order saved - and for External Tools the order they run in."""
        index = self.rows.index(row)
        new_index = index + direction
        if not 0 <= new_index < len(self.rows):
            return
        self.rows[index], self.rows[new_index] = self.rows[new_index], self.rows[index]
        self._rows_layout.removeWidget(row)
        self._rows_layout.insertWidget(new_index, row)

    def clear_rows(self) -> None:
        while self.rows:
            self.remove_row(self.rows[-1])


# ----------------------------------------------------------------- Inputs


class _InputRow(QWidget):
    def __init__(self, editor: "InputsEditor", name: str, value: str) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.name = SearchableComboBox(editor.known_names)
        self.name.setFixedWidth(170)
        self.name.set_text(name)
        self.value = QLineEdit(value)
        self.value.setPlaceholderText(editor.VALUE_PLACEHOLDER)
        layout.addWidget(self.name)
        layout.addWidget(self.value, 1)
        layout.addWidget(picker_button("Select file", lambda: editor.pick_file(self)))
        layout.addWidget(remove_button(lambda: editor.remove_row(self)))


class InputsEditor(RowListEditor):
    """`parameters.inputs` (name -> path, run as `-dif<name> "<path>"`). The
    name dropdown is filled with the workflow's -dif inputs by Read from .wfd
    (`set_known_inputs`)."""

    ADD_TEXT = "+ Add input"
    VALUE_PLACEHOLDER = "path"

    def __init__(self, resolve_value: Optional[ResolveValue] = None, parent: Optional[QWidget] = None) -> None:
        self.known_names: List[str] = []
        self._resolve_value = resolve_value or (lambda value: value)
        super().__init__(parent)

    def _build_row(self, name: str = "", value: str = "") -> QWidget:
        return _InputRow(self, name, value)

    def pick_file(self, row: _InputRow) -> None:
        """The "..." of a row: a -dif value is always a file. Opens in the
        folder the value points to (${...} resolved); writes / separators."""
        start = initial_dir_for(self._resolve_value(row.value.text())) or ""
        chosen = ask_path(self, "open_file", "Select file", start, [ALL_FILES])
        if chosen:
            row.value.setText(slash_path(chosen))

    def set_known_inputs(self, names: Sequence[str]) -> None:
        """New dropdown choices for every row (and rows added later); what is typed stays."""
        self.known_names = list(names)
        for row in self.rows:
            row.name.set_values(self.known_names)  # type: ignore[attr-defined]

    def load(self, inputs: Dict[str, Any]) -> None:
        self.clear_rows()
        for name, value in inputs.items():
            self.add_row(str(name), "" if value is None else str(value))

    def to_dict(self) -> Dict[str, str]:
        return inputs_to_dict((row.name.text(), row.value.text()) for row in self.rows)  # type: ignore[attr-defined]


class ExternalWorkflowsEditor(InputsEditor):
    """`parameters.externalWorkflows` (module -> child .wfd, run as
    `-extwfd<module> "<path>"`). Same rows as Inputs; vcs paths get the ICM
    branch / approval state added at Generate."""

    ADD_TEXT = "+ Add external workflow"
    VALUE_PLACEHOLDER = "vcs://Work/.../Child.wfd"


# ----------------------------------------------------------- External Tools

PROGRAM_FILTERS = [("Programs", "*.exe *.bat *.cmd"), ALL_FILES]


class _ToolRow(QWidget):
    """Two lines, so the buttons never get pushed off a narrow panel:
    path ... ▲ ▼ ✕ / arguments  timeout."""

    def __init__(self, editor: "ExternalToolsEditor", path: str, arguments: str, timeout_seconds: Optional[float]) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 8)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.path = QLineEdit(path)
        self.path.setPlaceholderText("Path to .exe / cmd.exe / powershell.exe")
        top.addWidget(self.path, 1)
        top.addWidget(picker_button("Select program", lambda: editor.pick_program(self)))
        top.addSpacing(6)
        top.addWidget(small_button("▲", "#8e8e8e", "#6e6e6e", "Move up (runs earlier)", lambda: editor.move_row(self, -1)))
        top.addWidget(small_button("▼", "#8e8e8e", "#6e6e6e", "Move down (runs later)", lambda: editor.move_row(self, 1)))
        top.addWidget(remove_button(lambda: editor.remove_row(self)))
        layout.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.arguments = QLineEdit(arguments or "")
        self.arguments.setPlaceholderText("arguments (e.g. -flag value)")
        bottom.addWidget(self.arguments, 1)
        # Optional safety net per tool - empty = no limit.
        self.timeout = QLineEdit("" if timeout_seconds is None else format_timeout_for_display(timeout_seconds))
        self.timeout.setPlaceholderText("timeout (sec)")
        self.timeout.setFixedWidth(110)
        bottom.addWidget(self.timeout)
        layout.addLayout(bottom)


class ExternalToolsEditor(RowListEditor):
    """`externalTools` ({path, arguments, timeoutSeconds}) - programs run
    after generation, in the order shown."""

    ADD_TEXT = "+ Add tool"

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.paste_button = QPushButton(PASTE_COMMAND_TEXT)
        self.paste_button.setToolTip(PASTE_COMMAND_TIP)
        self.paste_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.paste_button.clicked.connect(self.paste_command)
        self.buttons_layout.insertWidget(1, self.paste_button)

    def paste_command(self) -> None:
        """Adds a row from a PowerShell / cmd command on the clipboard
        (`ui_core.command_line`)."""
        try:
            pasted = parse_pasted_command(QApplication.clipboard().text())
        except PasteCommandError as e:
            QMessageBox.warning(self, PASTE_COMMAND_TITLE, str(e))
            return
        self.add_row(pasted.path, pasted.arguments)
        if pasted.warnings:
            QMessageBox.warning(self, PASTE_COMMAND_TITLE, "\n\n".join(pasted.warnings))

    def _build_row(self, path: str = "", arguments: str = "", timeout_seconds: Optional[float] = None) -> QWidget:
        return _ToolRow(self, path, arguments, timeout_seconds)

    def pick_program(self, row: _ToolRow) -> None:
        start = initial_dir_for(row.path.text()) or ""
        chosen = ask_path(self, "open_file", "Select program", start, PROGRAM_FILTERS)
        if chosen:
            row.path.setText(chosen)

    def load(self, tools: List[Dict[str, Any]]) -> None:
        self.clear_rows()
        for item in tools:
            self.add_row(item.get("path", ""), item.get("arguments", ""), item.get("timeoutSeconds"))

    def to_list(self) -> List[Dict[str, Any]]:
        entries = (
            external_tool_to_dict(row.path.text(), row.arguments.text(), row.timeout.text())  # type: ignore[attr-defined]
            for row in self.rows
        )
        return [entry for entry in entries if entry is not None]


# ----------------------------------------------------------------- Cacher

CACHER_HINT = (
    "Clear = delete the .tsd before every Generate.\n"
    "Wait = InspirePSCLI engine only: run jobs one at a time until every ticked .tsd exists, then in parallel "
    "(none ticked = until the first .tsd appears)."
)
CACHE_FILTERS = [("DataCacher cache", "*.tsd"), ALL_FILES]


class _CacherRow(QWidget):
    """Use | name | cache file | Clear | Wait | ... | ✕"""

    def __init__(self, editor: "CacherEditor", name: str, enabled: bool, path: str, clear: bool, wait: bool) -> None:
        super().__init__()
        self._editor = editor
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.use = QCheckBox("Use")
        self.use.setChecked(enabled)
        self.use.toggled.connect(lambda _checked: self.refresh_state())
        self.name = SearchableComboBox(editor.known_names)
        self.name.setFixedWidth(170)
        self.name.set_text(name)
        self.path = QLineEdit(path)
        self.path.setPlaceholderText("cache file (.tsd)")
        self.clear = QCheckBox("Clear")
        self.clear.setChecked(clear)
        self.wait = QCheckBox("Wait")
        self.wait.setChecked(wait)
        self.browse = picker_button("Cache file location (.tsd)", lambda: editor.pick_cache_file(self))
        layout.addWidget(self.use)
        layout.addWidget(self.name)
        layout.addWidget(self.path, 1)
        for widget in (self.clear, self.wait, self.browse, remove_button(lambda: editor.remove_row(self))):
            layout.addWidget(widget)
        self.refresh_state()

    def refresh_state(self) -> None:
        """The cache file only matters while "Use" is ticked - greyed out
        otherwise (kept and saved). "Wait" also needs the InspirePSCLI engine."""
        used = self.use.isChecked()
        for widget in (self.path, self.browse, self.clear):
            widget.setEnabled(used)
        self.wait.setEnabled(used and self._editor.wait_enabled)


class CacherEditor(RowListEditor):
    """`parameters.cachers` - the workflow's DataCacher modules, run as
    `-usecache<name> "true"` + `-dif<name> "<file>"` (or just "false" when
    Use is off). Clear = delete the .tsd before every Generate; Wait = with
    InspirePSCLI, one job at a time until the .tsd exists."""

    ADD_TEXT = "+ Add cacher"

    def __init__(self, resolve_value: Optional[ResolveValue] = None, parent: Optional[QWidget] = None) -> None:
        self.known_names: List[str] = []
        self.wait_enabled = True  # False while the engine is InspireCLI (set_wait_enabled)
        self._resolve_value = resolve_value or (lambda value: value)
        super().__init__(parent)
        hint = QLabel(CACHER_HINT)
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #666666; font-size: 8pt;")
        self.layout().addWidget(hint)

    def _build_row(
        self, name: str = "", enabled: bool = True, path: str = "", clear: bool = True, wait: bool = False
    ) -> QWidget:
        return _CacherRow(self, name, enabled, path, clear, wait)

    def set_wait_enabled(self, enabled: bool) -> None:
        """Greys "Wait" out on every row (and rows added later) unless the engine is InspirePSCLI; ticks are kept."""
        self.wait_enabled = enabled
        for row in self.rows:
            row.refresh_state()  # type: ignore[attr-defined]

    def set_known_cachers(self, names: Sequence[str]) -> None:
        self.known_names = list(names)
        for row in self.rows:
            row.name.set_values(self.known_names)  # type: ignore[attr-defined]

    def pick_cache_file(self, row: _CacherRow) -> None:
        """Save-style picker: the DataCacher creates the .tsd on its first
        run, so a new name is fine - and picking an existing file must not
        ask to overwrite it. No extension typed: .tsd is added."""
        current = self._resolve_value(row.path.text()).strip()
        chosen = self._ask_cache_file(current)
        if not chosen:
            return
        if not Path(chosen).suffix:
            chosen += ".tsd"
        row.path.setText(slash_path(chosen))

    def _ask_cache_file(self, start: str) -> str:
        return QFileDialog.getSaveFileName(
            self, "Cache file location (.tsd)", start, file_filter_text(CACHE_FILTERS),
            options=QFileDialog.Option.DontConfirmOverwrite,
        )[0]

    def load(self, cachers: List[Dict[str, Any]]) -> None:
        self.clear_rows()
        for item in cachers:
            self.add_row(
                str(item.get("name") or ""),
                item.get("enabled") is True,
                str(item.get("path") or ""),
                item.get("clearBeforeRun") is True,
                item.get("waitBeforeParallel") is True,
            )

    def to_list(self) -> List[Dict[str, Any]]:
        entries = (
            cacher_to_dict(row.name.text(), row.use.isChecked(), row.path.text(), row.clear.isChecked(), row.wait.isChecked())  # type: ignore[attr-defined]
            for row in self.rows
        )
        return [entry for entry in entries if entry is not None]


# ------------------------------------------------------------- Formatters

# Test result colours, by ui_core.session FormatterTestResult.kind.
FORMATTER_STATUS_COLORS = {"ok": "#2e7d32", "warn": "#1565c0", "error": "#b71c1c", "busy": "#666666"}
SetStatus = Callable[[str, str], None]  # (text, kind)
OnTest = Callable[[Dict[str, Any], SetStatus], None]


class _FormatterRow(QWidget):
    """Use | name | host | Test | ✕ / Port | HTTP | Threads | test result"""

    def __init__(self, editor: "FormattersEditor", item: Dict[str, Any]) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 8)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.enabled = QCheckBox("Use")
        self.enabled.setChecked(item.get("enabled", True) is not False)
        self.name = self._field(item.get("name"), "name (e.g. IPS-DEV-01)", 170)
        self.host = self._field(item.get("host"), "host / IP")
        self.test = small_button("Test", "#3b8ed0", "#36719f", "Check this Formatter now", lambda: editor.test_row(self))
        top.addWidget(self.enabled)
        top.addWidget(self.name)
        top.addWidget(self.host, 1)
        top.addWidget(self.test)
        top.addWidget(remove_button(lambda: editor.remove_row(self)))
        layout.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.port = self._field(item.get("port"), "30354", 70)
        self.http_port = self._field(item.get("httpPort"), "8080", 64)
        self.max_threads = self._field(item.get("maxThreads"), "4", 44)
        for caption, field in (("Port", self.port), ("HTTP", self.http_port), ("Threads", self.max_threads)):
            bottom.addWidget(QLabel(caption))
            bottom.addWidget(field)
            bottom.addSpacing(6)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        bottom.addWidget(self.status, 1)
        layout.addLayout(bottom)

    @staticmethod
    def _field(value: Any, placeholder: str, width: int = 0) -> QLineEdit:
        field = QLineEdit("" if value in (None, "") else str(value))
        field.setPlaceholderText(placeholder)
        if width:
            field.setFixedWidth(width)
        return field

    def values(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled.isChecked(),
            "name": self.name.text(),
            "host": self.host.text(),
            "port": self.port.text(),
            "httpPort": self.http_port.text(),
            "maxThreads": self.max_threads.text(),
        }

    def set_status(self, text: str, kind: str) -> None:
        self.status.setText(text)
        self.status.setStyleSheet(f"color: {FORMATTER_STATUS_COLORS.get(kind, '#333333')};")


class FormattersEditor(RowListEditor):
    """`formatters[]` - the Inspire Production Servers the InspirePSCLI
    engine sends jobs to. Test calls `on_test(entry, set_status)`; the window
    runs the check off the UI thread and calls set_status back on it."""

    ADD_TEXT = "+ Add formatter"

    def __init__(self, on_test: Optional[OnTest] = None, parent: Optional[QWidget] = None) -> None:
        self.on_test = on_test
        super().__init__(parent)

    def _build_row(self, item: Optional[Dict[str, Any]] = None) -> QWidget:
        return _FormatterRow(self, item or {})

    def test_row(self, row: _FormatterRow) -> None:
        def set_status(text: str, kind: str) -> None:
            if row in self.rows:  # the row may have been removed while the check ran
                row.set_status(text, kind)

        entry = formatter_row_to_dict(row.values())
        if entry is None:
            set_status("Enter a host first", "error")
            return
        if self.on_test is not None:
            set_status("Checking…", "busy")
            self.on_test(entry, set_status)

    def load(self, formatters: List[Dict[str, Any]]) -> None:
        self.clear_rows()
        for item in formatters:
            self.add_row(item)

    def to_list(self) -> List[Dict[str, Any]]:
        entries = (formatter_row_to_dict(row.values()) for row in self.rows)  # type: ignore[attr-defined]
        return [entry for entry in entries if entry is not None]


# ----------------------------------------------------------- Param Inputs


class _ParamRow(QWidget):
    """module | command | value | ... | ✕"""

    def __init__(self, editor: "ParamInputsEditor", module_name: str, command: str, value: str) -> None:
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self.module = SearchableComboBox(editor.choices.modules)
        self.module.setFixedWidth(150)
        self.module.set_text(module_name)
        self.command = SearchableComboBox(editor.choices.commands_for(module_name))
        self.command.setFixedWidth(160)
        self.command.set_text(command)
        self.value = QLineEdit(value)
        self.value.setPlaceholderText("value")
        # A typed or picked module re-filters the command list.
        self.module.lineEdit().textChanged.connect(lambda _text: editor.refresh_commands(self))
        self.command.chosen.connect(lambda chosen: editor.on_command_chosen(self, chosen))
        layout.addWidget(self.module)
        layout.addWidget(self.command)
        layout.addWidget(self.value, 1)
        layout.addWidget(self._value_picker(editor))
        layout.addWidget(remove_button(lambda: editor.remove_row(self)))

    def _value_picker(self, editor: "ParamInputsEditor") -> QToolButton:
        """A value may be a folder (like InputPath) or a file: "..." offers both."""
        button = picker_button("Select a folder or a file", lambda: None)
        menu = QMenu(button)
        menu.addAction("📁 Select folder...", lambda: editor.pick_value(self, folder=True))
        menu.addAction("📄 Select file...", lambda: editor.pick_value(self, folder=False))
        button.setMenu(menu)
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        return button


class ParamInputsEditor(RowListEditor):
    """`parameters.paramInputs` ({moduleName, command, value}, run as
    `-<command><moduleName> "<value>"`). Read from .wfd fills the dropdowns
    (`set_known_params`): the command list follows the row's module, and
    picking a command fills an empty module when only one module has it."""

    ADD_TEXT = "+ Add param input"

    def __init__(self, resolve_value: Optional[ResolveValue] = None, parent: Optional[QWidget] = None) -> None:
        self.choices = ParamChoices()
        self._resolve_value = resolve_value or (lambda value: value)
        super().__init__(parent)

    def _build_row(self, module_name: str = "", command: str = "", value: str = "") -> QWidget:
        return _ParamRow(self, module_name, command, value)

    def refresh_commands(self, row: _ParamRow) -> None:
        row.command.set_values(self.choices.commands_for(row.module.text()))

    def on_command_chosen(self, row: _ParamRow, command: str) -> None:
        module = self.choices.only_module_for(command)
        if module is not None and not row.module.text().strip():
            row.module.set_text(module)  # textChanged refreshes the command list

    def set_known_params(self, params: Sequence[Tuple[str, str]]) -> None:
        """(command, moduleName) pairs read from the workflow; what is typed stays."""
        self.choices = ParamChoices(params)
        for row in self.rows:
            row.module.set_values(self.choices.modules)  # type: ignore[attr-defined]
            self.refresh_commands(row)  # type: ignore[arg-type]

    def pick_value(self, row: _ParamRow, folder: bool) -> None:
        start = initial_dir_for(self._resolve_value(row.value.text())) or ""
        if folder:
            chosen = ask_path(self, "dir", "Select folder", start, [ALL_FILES])
        else:
            chosen = ask_path(self, "open_file", "Select file", start, [ALL_FILES])
        if chosen:
            row.value.setText(slash_path(chosen))

    def load(self, param_inputs: List[Dict[str, Any]]) -> None:
        self.clear_rows()
        for item in param_inputs:
            self.add_row(str(item.get("moduleName") or ""), str(item.get("command") or ""), str(item.get("value") or ""))

    def to_list(self) -> List[Dict[str, str]]:
        entries = (param_input_to_dict(row.module.text(), row.command.text(), row.value.text()) for row in self.rows)  # type: ignore[attr-defined]
        return [entry for entry in entries if entry is not None]


# ---------------------------------------------------------- Read from .wfd


class ReadFromWfdBar(QWidget):
    """"🔍 Read from .wfd" button + status text. One read fills the Cacher,
    Inputs, External Workflows, Param Inputs and Outputs dropdowns."""

    LABEL = "🔍 Read from .wfd"

    def __init__(self, command: Callable[[], None], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 2)
        self.button = QPushButton(self.LABEL)
        self.button.setProperty("primary", True)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.setMinimumWidth(170)
        self.button.clicked.connect(command)
        # One line, cut at the panel edge (full text in the tooltip), so a long
        # summary never makes the bar taller or the panel wider.
        self.status = QLabel("")
        self.status.setStyleSheet("color: #666666;")
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        layout.addWidget(self.button)
        layout.addWidget(self.status, 1)

    def set_reading(self, reading: bool, status: str = "") -> None:
        self.button.setEnabled(not reading)
        self.button.setText("⏳ Reading..." if reading else self.LABEL)
        self.status.setText(status)
        self.status.setToolTip(status)


# ---------------------------------------------------------------- Outputs

JOB_FILTERS = [("Inspire job config (*.job)", "*.job")]


class _OutputRow(QWidget):
    """Two lines, so the buttons never get pushed off a narrow panel:
    module | File type | Codec (Data Output types only) | ▲ ▼ ✕ /
    config (.job) | ... | filename."""

    def __init__(
        self,
        editor: "OutputsEditor",
        module_name: str,
        file_type: Optional[str],
        config: str,
        filename: Optional[str],
        data_codec: Optional[str],
    ) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 8)
        layout.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.module = SearchableComboBox(editor.known_names)
        self.module.setMinimumWidth(110)
        self.module.set_text(module_name)
        # Picked from the list: re-filter File type and clear a type that no longer fits.
        self.module.chosen.connect(lambda _name: editor.refresh_file_types(self, reset_invalid=True))
        # Typed by hand: re-filter when leaving the field (the type is kept as is).
        self.module.lineEdit().editingFinished.connect(lambda: editor.refresh_file_types(self))
        self.file_type = SearchableComboBox(editable=False)
        self.file_type.setMinimumWidth(95)
        self.file_type.chosen.connect(lambda _type: self.refresh_codec())
        # A hand-edited codec that is not in the list is kept, not reset.
        codec = data_codec or NO_CODEC
        self.codec = SearchableComboBox(CODEC_CHOICES if codec in CODEC_CHOICES else [*CODEC_CHOICES, codec], editable=False)
        self.codec.setMinimumWidth(110)
        self.codec.set_text(codec)
        top.addWidget(self.module, 1)
        top.addWidget(self.file_type)
        top.addWidget(self.codec)
        top.addSpacing(4)
        top.addWidget(small_button("▲", "#8e8e8e", "#6e6e6e", "Move up (generated earlier)", lambda: editor.move_row(self, -1)))
        top.addWidget(small_button("▼", "#8e8e8e", "#6e6e6e", "Move down (generated later)", lambda: editor.move_row(self, 1)))
        top.addWidget(remove_button(lambda: editor.remove_row(self)))
        layout.addLayout(top)

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        self.config = QLineEdit(config)
        self.config.setPlaceholderText("config (.job path)")
        self.filename = QLineEdit(filename or "")
        self.filename.setPlaceholderText("filename (optional)")
        self.filename.setFixedWidth(150)
        bottom.addWidget(self.config, 1)
        bottom.addWidget(picker_button("Select .job config", lambda: editor.pick_job_config(self)))
        bottom.addWidget(self.filename)
        layout.addLayout(bottom)

        editor.set_file_type_choices(self, file_type or NO_FILE_TYPE)

    def refresh_codec(self) -> None:
        """Codec (-datacodec) only means something for a Data Output type:
        shown only then; its value is kept while hidden."""
        self.codec.setVisible(is_data_output_type(self.file_type.text().strip()))


class OutputsEditor(RowListEditor):
    """`parameters.outputs` ({moduleName, fileType, config, filename,
    dataCodec}) - generated in the order shown.

    File type only offers the types that fit the output's kind read from the
    .wfd ("Output" -> PDF/PS/AFP..., "Data Output" -> JSON/CSV/...; unknown ->
    all). A saved type that does not fit is kept, never silently changed - it
    stays in the list and Read from .wfd reports it (`file_type_mismatches`)."""

    ADD_TEXT = "+ Add output"

    def __init__(self, get_job_config_dir: Optional[Callable[[], str]] = None, parent: Optional[QWidget] = None) -> None:
        self.known_names: List[str] = []
        self.known_kinds: Dict[str, str] = {}  # moduleName -> "Output" / "Data Output"
        # The resolved path.jobConfig of the current form: where the config "..." opens.
        self._get_job_config_dir = get_job_config_dir or (lambda: "")
        super().__init__(parent)

    def _build_row(
        self,
        module_name: str = "",
        file_type: Optional[str] = None,
        config: str = "",
        filename: Optional[str] = None,
        data_codec: Optional[str] = None,
    ) -> QWidget:
        return _OutputRow(self, module_name, file_type, config, filename, data_codec)

    def file_type_choices_for(self, module_name: str) -> List[str]:
        return file_type_choices(self.known_kinds.get(module_name.strip()))

    def set_file_type_choices(self, row: _OutputRow, current: str, reset_invalid: bool = False) -> None:
        """Offers the types for the row's output; `current` stays chosen even
        when it does not fit (listed after them) unless `reset_invalid`."""
        choices = self.file_type_choices_for(row.module.text())
        if current not in choices:
            if reset_invalid or not current:
                current = NO_FILE_TYPE
            else:
                choices = [*choices, current]
        row.file_type.set_values(choices)
        row.file_type.set_text(current)
        row.refresh_codec()

    def refresh_file_types(self, row: _OutputRow, reset_invalid: bool = False) -> None:
        self.set_file_type_choices(row, row.file_type.text(), reset_invalid)

    def set_known_outputs(self, names: Sequence[str], kinds: Optional[Dict[str, str]] = None) -> None:
        """Outputs read from the .wfd: every row's name dropdown (and rows added
        later), and each output's kind for the File type choices. Nothing typed
        or chosen changes."""
        self.known_names = list(names)
        self.known_kinds = dict(kinds or {})
        for row in self.rows:
            row.module.set_values(self.known_names)  # type: ignore[attr-defined]
            self.refresh_file_types(row)  # type: ignore[arg-type]

    def file_type_mismatches(self) -> List[str]:
        problems = (
            file_type_mismatch(row.module.text().strip(), self.known_kinds.get(row.module.text().strip()), row.file_type.text())  # type: ignore[attr-defined]
            for row in self.rows
        )
        return [problem for problem in problems if problem]

    def pick_job_config(self, row: _OutputRow) -> None:
        """A *.job file, starting in path.jobConfig; one inside it is written as ${path.jobConfig}/name.job."""
        base_dir = self._get_job_config_dir().strip()
        start = base_dir if base_dir and Path(base_dir).is_dir() else ""
        chosen = ask_path(self, "open_file", "Select .job config", start, JOB_FILTERS)
        if chosen:
            row.config.setText(to_placeholder_path(chosen, base_dir))

    def load(self, outputs: List[Dict[str, Any]]) -> None:
        self.clear_rows()
        for item in outputs:
            self.add_row(
                str(item.get("moduleName") or ""),
                item.get("fileType"),
                str(item.get("config") or ""),
                item.get("filename"),
                item.get("dataCodec"),
            )

    def to_list(self) -> List[Dict[str, Any]]:
        entries = (
            output_to_dict(row.module.text(), row.file_type.text(), row.config.text(), row.filename.text(), row.codec.text())  # type: ignore[attr-defined]
            for row in self.rows
        )
        return [entry for entry in entries if entry is not None]
