"""The Configuration panel of the Qt window: one widget per form_model field
key, grouped in the same sections and order as the CustomTkinter window.

Step 3 moved the plain fields here (Tools, Settings, Path, ICM, Database,
Job timeout, Enable External Tools); step 5a the Inputs, External Workflows
and External Tools lists, 5b Cacher and Formatters, 5c Param Inputs and the
Read from .wfd bar, 5d Outputs (gui_qt/editors.py) - every field the
CustomTkinter window has.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QLineEdit, QVBoxLayout, QWidget

from ..app_config import ENGINE_INSPIRE_PSCLI, ENGINES, INSPIRE_CLI_EXE, INSPIRE_PSCLI_EXE, wrong_executable
from ..ui_core.form_model import ENGINE_FIELD, LIST_FIELDS
from .combobox import SearchableComboBox
from .editors import (
    CacherEditor,
    ExternalToolsEditor,
    ExternalWorkflowsEditor,
    FormattersEditor,
    InputsEditor,
    OnTest,
    OutputsEditor,
    ParamInputsEditor,
    ReadFromWfdBar,
    ResolveValue,
)
from .widgets import ALL_FILES, CollapsibleSection, FieldGrid, FileFilter, browse_button, title_label

# Collapsible sections, in order: (title, app_state key - shared with the CustomTkinter window).
SECTIONS: Tuple[Tuple[str, str], ...] = (
    ("Settings", "settings"),
    ("Path", "path"),
    ("ICM", "icm"),
    ("Formatters  (Inspire Production Server - InspirePSCLI engine)", "formatters"),
    ("Database", "database"),
    ('Cacher  (-usecache<name> / -dif<name> ".tsd")', "cachers"),
    ('Inputs  (-dif<name> "<path>")', "inputs"),
    ('External Workflows  (-extwfd<module> "<child .wfd>")', "external_workflows"),
    ('Param Inputs  (-<command><moduleName> "<value>")', "param_inputs"),
    ("Outputs", "outputs"),
    ("External Tools", "external_tools"),
)
SECTION_KEYS: Tuple[str, ...] = tuple(key for _, key in SECTIONS)
class ConfigForm(QWidget):
    """`load(fields)` shows form_model fields; `values()` reads the ones
    this form has widgets for back. `section_toggled(key, expanded)` fires
    when a section is collapsed or expanded."""

    section_toggled = Signal(str, bool)
    read_wfd_requested = Signal()  # the "Read from .wfd" button

    def __init__(
        self,
        section_states: Dict[str, bool],
        resolve_value: Optional[ResolveValue] = None,
        on_test_formatter: Optional[OnTest] = None,
        get_job_config_dir: Optional[Callable[[], str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._section_states = section_states
        self._on_test_formatter = on_test_formatter
        self._get_job_config_dir = get_job_config_dir
        # ${...} in a row value -> a real path, for where its "..." picker opens.
        self._resolve_value = resolve_value
        self.text_fields: Dict[str, QLineEdit] = {}
        self.check_fields: Dict[str, QCheckBox] = {}
        self.sections: Dict[str, CollapsibleSection] = {}
        # form_model list field key -> (editor, the method that reads it back)
        self.list_editors: Dict[str, Tuple[Any, str]] = {}

        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(4, 0, 10, 10)
        self._layout.setSpacing(4)
        self._build()
        self._layout.addStretch(1)

    # ------------------------------------------------------------ building

    def _build(self) -> None:
        tools = title_label("Tools", 1.5)
        tools.setContentsMargins(0, 6, 0, 2)
        self._layout.addWidget(tools)
        grid = FieldGrid()
        grid.setContentsMargins(0, 0, 0, 6)
        self._layout.addLayout(grid)
        # app.defaultProcessType: InspireCLI (local) or InspirePSCLI (Formatters).
        self.engine = SearchableComboBox(ENGINES, editable=False)
        self.engine.setMinimumWidth(160)
        grid.add_row("Engine", self.engine, stretch=False)
        # The picker only accepts the right console exe, so the two can't be swapped.
        for key, exe in (("tools.inspireCLI", INSPIRE_CLI_EXE), ("tools.inspirePSCLI", INSPIRE_PSCLI_EXE)):
            self._path_row(grid, key, exe, "open_file", [(exe.removesuffix(".exe"), exe)], _exe_check(exe))

        grid = self._section_grid("settings")
        self._check_row(grid, "settings.enabled", "Enable InspireCLI generation")
        self._path_row(grid, "settings.inspireLog", "Inspire log dir", "dir")
        self._path_row(grid, "settings.commandLine", "Batch file path", "save_file", [("Text files", "*.txt"), ALL_FILES])
        self._path_row(grid, "settings.temp", "Temp dir", "dir")
        self._path_row(grid, "settings.template", ".wfd template", "open_file", [("Inspire workflow", "*.wfd"), ALL_FILES])

        grid = self._section_grid("path")
        self._path_row(grid, "path.input", "Input dir", "dir")
        self._check_row(grid, "path.readSubFolders", "Read sub folders")
        self._path_row(grid, "path.output", "Output dir", "dir")
        self._path_row(grid, "path.jobConfig", "Job-config dir", "dir")

        grid = self._section_grid("icm")
        self._check_row(grid, "icm.useIcm", "Use ICM")
        self._text_row(grid, "icm.server", "Server")
        self._text_row(grid, "icm.user", "User")
        self._text_row(grid, "icm.password", "Password", password=True)
        self._text_row(grid, "icm.approvalState", "Approval state")
        self._text_row(grid, "icm.preferredBranches", "Preferred branches")
        # FBNI:<branch> instead of B:<branch> - see IcmConfig.strict_branch.
        self._check_row(grid, "icm.strictBranch", "Strict branch (FBNI)")

        self.formatters_editor = FormattersEditor(self._on_test_formatter)
        self._editor_section("formatters", "formatters", self.formatters_editor, "to_list")
        formatters = self.sections["formatters"]
        grid = FieldGrid()
        grid.setContentsMargins(0, 6, 0, 0)
        formatters.content_layout.addLayout(grid)
        # app.jobTimeoutMinutes - empty / 0 = no limit.
        self._text_row(grid, "app.jobTimeoutMinutes", "Job timeout (min)", placeholder="empty / 0 = no limit")

        grid = self._section_grid("database")
        self._text_row(grid, "database.driver", "Driver")
        self._text_row(grid, "database.server", "Server")
        self._text_row(grid, "database.db", "Database name")
        self._text_row(grid, "database.user", "User")
        self._text_row(grid, "database.password", "Password", password=True)

        # One "Read from .wfd" bar fills every name dropdown below it, so it
        # sits right above them and stays visible when they are collapsed.
        self.wfd_read_bar = ReadFromWfdBar(self.read_wfd_requested.emit)
        self._layout.addWidget(self.wfd_read_bar)

        self.cachers_editor = CacherEditor(self._resolve_value)
        self._editor_section("cachers", "parameters.cachers", self.cachers_editor, "to_list")
        self.engine.currentTextChanged.connect(self._on_engine_changed)
        self._on_engine_changed(self.engine.text())
        self.inputs_editor = InputsEditor(self._resolve_value)
        self._editor_section("inputs", "parameters.inputs", self.inputs_editor, "to_dict")
        self.external_workflows_editor = ExternalWorkflowsEditor(self._resolve_value)
        self._editor_section("external_workflows", "parameters.externalWorkflows", self.external_workflows_editor, "to_dict")
        self.param_inputs_editor = ParamInputsEditor(self._resolve_value)
        self._editor_section("param_inputs", "parameters.paramInputs", self.param_inputs_editor, "to_list")
        self.outputs_editor = OutputsEditor(self._get_job_config_dir)
        self._editor_section("outputs", "parameters.outputs", self.outputs_editor, "to_list")

        external_tools = self._section("external_tools")
        grid = FieldGrid()
        external_tools.content_layout.addLayout(grid)
        self._check_row(grid, "externalToolsEnabled", "Enable External Tools")
        self.external_tools_editor = ExternalToolsEditor()
        external_tools.content_layout.addWidget(self.external_tools_editor)
        self.list_editors["externalTools"] = (self.external_tools_editor, "to_list")

    def _section(self, key: str) -> CollapsibleSection:
        title = dict((k, t) for t, k in SECTIONS)[key]
        section = CollapsibleSection(title, key, expanded=self._section_states.get(key, True))
        section.toggled.connect(self.section_toggled)
        self.sections[key] = section
        self._layout.addWidget(section)
        return section

    def _on_engine_changed(self, engine: str) -> None:
        """Cacher "Wait" only matters to InspirePSCLI - greyed out for the other engine (ticks kept)."""
        self.cachers_editor.set_wait_enabled(engine == ENGINE_INSPIRE_PSCLI)

    def _editor_section(self, section_key: str, field_key: str, editor: QWidget, getter: str) -> None:
        self._section(section_key).content_layout.addWidget(editor)
        self.list_editors[field_key] = (editor, getter)

    def _section_grid(self, key: str) -> FieldGrid:
        grid = FieldGrid()
        self._section(key).content_layout.addLayout(grid)
        return grid

    def _text_row(self, grid: FieldGrid, key: str, label: str, password: bool = False, placeholder: str = "") -> QLineEdit:
        field = QLineEdit()
        if password:
            field.setEchoMode(QLineEdit.EchoMode.Password)
        if placeholder:
            field.setPlaceholderText(placeholder)
        self.text_fields[key] = field
        grid.add_row(label, field)
        return field

    def _path_row(
        self,
        grid: FieldGrid,
        key: str,
        label: str,
        kind: str,
        filters: Optional[List[FileFilter]] = None,
        validate: Optional[Callable[[str], str]] = None,
    ) -> None:
        field = QLineEdit()
        self.text_fields[key] = field
        grid.add_row(label, field, browse_button(field, label, kind, filters, validate))

    def _check_row(self, grid: FieldGrid, key: str, label: str) -> None:
        checkbox = QCheckBox()
        self.check_fields[key] = checkbox
        grid.add_row(label, checkbox, stretch=False)

    # ---------------------------------------------------------- values

    def load(self, fields: Dict[str, Any]) -> None:
        """Shows form_model.fields_from_tree values (keys this form has no widget for are ignored)."""
        for key, field in self.text_fields.items():
            value = fields.get(key)
            field.setText("" if value is None else str(value))
        for key, checkbox in self.check_fields.items():
            checkbox.setChecked(bool(fields.get(key)))
        self.engine.set_text(str(fields.get(ENGINE_FIELD) or ENGINES[0]))
        for key, (editor, _getter) in self.list_editors.items():
            editor.load(fields.get(key) or LIST_FIELDS[key]())
        self._on_engine_changed(self.engine.text())  # set_text() emits nothing when the engine did not change

    def values(self) -> Dict[str, Any]:
        """Field key -> value, for every field this form has a widget for."""
        result: Dict[str, Any] = {key: field.text() for key, field in self.text_fields.items()}
        result.update({key: checkbox.isChecked() for key, checkbox in self.check_fields.items()})
        result[ENGINE_FIELD] = self.engine.text()
        result.update({key: getattr(editor, getter)() for key, (editor, getter) in self.list_editors.items()})
        return result


def _exe_check(exe: str) -> Callable[[str], str]:
    return lambda path: wrong_executable(path, exe)
