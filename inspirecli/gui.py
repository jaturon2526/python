"""Desktop GUI - main window (`InspireCliApp`) and `run_gui()`.

Module layout:
  - gui.py         window, layout, and wiring the widgets to ui_core
  - gui_widgets.py form-row helpers, context menus, CollapsibleSection
  - gui_editors.py row-list editors (Inputs / Param Inputs / Outputs / External Tools)
  - ui_core/       what every screen shares, no Tk: form_model (config tree <->
                   form fields), config_document (open / save / passwords),
                   session (Generate, Read from .wfd, Formatter Test)

Replaces the Kotlin project's Spring Boot Web UI
(`WebServer.kt` + `ConfigController.kt` + `static/index.html`) with a native
CustomTkinter window. No browser, no local web server.

Design notes / how this differs from the original Web UI (documented here the
same way the Kotlin port's README documented its own deliberate changes):

- The original web UI's "parameters" editor operated on the raw top-level
  `parameters` map generically (add/edit/delete arbitrary key -> string), which
  does not actually match the structured `parameters.inputs` /
  `parameters.paramInputs` / `parameters.outputs` schema that generation
  (`ConfigController.generateOutput` / `Main.kt`) really reads - editing a
  generic parameter there did not do anything a real generation run would see.
  This GUI instead edits the *real* structure directly: Settings / Tools /
  Path / ICM / Database as plain fields, and Inputs / Param Inputs / Outputs
  as editable row lists - so what you edit here is exactly what Generate uses.
- `database` has fields here even though nothing in this codebase reads it
  (see the original project's README "Findings" #4 and `DatabaseConfig`'s own
  docstring) - it's presumably consumed by another tool sharing config.yaml,
  so the GUI still needs to be able to edit/save it. `app` is the only
  section still read from and written back to config.yaml unchanged, with no
  fields in this GUI.
- Settings / Path / ICM / Database / Inputs / Param Inputs / Outputs are each
  wrapped in `CollapsibleSection` so they can be collapsed independently (a
  config screen with every field expanded at once gets long) - see that class
  for how a section's own field rows grid into `.content`. The plain-field
  sections (Settings/Path/ICM/Database) use a *local* row counter starting at
  0, separate from the rest of the Configuration panel's shared one; the
  row-list sections (Inputs/Param Inputs/Outputs) just grid their one editor
  widget into `.content` at row 0. Tools is the only section left as a plain,
  non-collapsible title + field - it's a single row, so collapsing it buys
  nothing.
- Like `ConfigController`, editing reads/writes the *raw* YAML (placeholders
  such as `${path.input}` are kept literal, not resolved) so the file stays
  human-editable and DRY. Only "Generate" resolves placeholders, via
  `config_loader.load()`, exactly like `ConfigLoader.load()` did in Kotlin.
- Generate auto-saves the form to config.yaml first (so a forgotten "Save"
  click can't silently run stale config) - the original web UI didn't need
  this because its parameter edits were already saved immediately on each
  Add/Edit/Delete click.
- `icm.password` / `database.password` are optionally encrypted at rest (see
  `encryption.py`) - saving encrypts them with the `secret.key` next to the
  config path (ui_core.config_document), and `_populate_form` decrypts them
  back for display (both fields already render as `*` via `show="*"`, so this is
  purely about what's stored/editable, not what's visible on screen). No key
  file next to a config means encryption is simply off for it - everything
  behaves exactly like before this feature existed.
"""

from __future__ import annotations

import logging
import queue
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import customtkinter as ctk
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

from . import __version__, app_state
from .app_config import (
    ENGINE_INSPIRE_PSCLI,
    ENGINES,
    INSPIRE_CLI_EXE,
    INSPIRE_PSCLI_EXE,
    AppConfig,
    wrong_executable,
)
from .config_loader import resolve_value
from .gui_editors import CacherEditor, ExternalToolsEditor, FormattersEditor, ExternalWorkflowsEditor, InputsEditor, OutputsEditor, ParamInputsEditor, ReadFromWfdBar
from .gui_dpi import rescale_after_move
from .gui_icons import ctk_icon
from .gui_widgets import (
    ALL_FILES,
    YAML_FILES,
    HIGHLIGHT_TAG,
    LABEL_WIDTH,
    LOG_BATCH_LINES,
    CollapsibleSection,
    attach_textbox_context_menu,
    browse_entry_row,
    checkbox_row,
    entry_row,
    excess_log_lines,
)
from .inspire_service import WorkflowInfo
from .resources import find_app_icon, find_manual
from .runner import GenerationResult
from .ui_core import session
from .ui_core.display import (
    HIGHLIGHT_COLORS,
    LOG_COLORS,
    LOG_MAX_LINES,
    elide_middle,
    log_highlights,
    log_tag_for,
    take_batch,
)
from .ui_core.config_document import ConfigDocument, ConfigDocumentError
from .ui_core.form_model import ENGINE_FIELD, fields_from_tree, tree_from_fields
from .ui_core.session import format_elapsed

log = logging.getLogger("gui")


DEFAULT_LEFT_RATIO = 0.40  # Configuration 40% : Execution 60%
STOP_COLOR = "#e53935"
USER_MANUAL = "User Manual"
STOP_DISABLED_COLOR = "#b0b0b0"
SASH_WIDTH = 8
PANEL_PAD = 15  # outer padx of each panel (left of Configuration, right of Execution)
MIN_PANEL_WIDTH = 320
_WEIGHT_SCALE = 1000  # grid weights are ints: 0.40 -> 400 : 600


def split_weights(ratio: float) -> Tuple[int, int]:
    """Grid weights for the Configuration / Execution columns at `ratio`.
    Both columns share a `uniform` group, which makes Tk keep their widths
    in exactly this proportion at any window size (each column holds one
    panel + the same 15px outer pad, so the visible panels split the same)."""
    left = round(min(max(ratio, 0.0), 1.0) * _WEIGHT_SCALE)
    return max(1, left), max(1, _WEIGHT_SCALE - left)


def left_ratio_for(window_width: int, column_width: int) -> float:
    """The ratio a sash dragged to `column_width` (column 0, pad included)
    means, clamped so each panel keeps at least 320px."""
    columns = max(1, window_width - SASH_WIDTH)
    lo = min(0.5, (MIN_PANEL_WIDTH + PANEL_PAD) / columns)
    return min(max(column_width / columns, lo), 1 - lo)



def _set_entry(entry: ctk.CTkEntry, value: Any) -> None:
    text = "" if value is None else str(value)
    if not text and not entry.get():
        return  # already empty - leave CTkEntry's placeholder showing
    entry.delete(0, "end")
    if text:
        entry.insert(0, text)  # insert("") would hide the placeholder


def _set_checked(checkbox: ctk.CTkCheckBox, checked: bool) -> None:
    if checked:
        checkbox.select()
    else:
        checkbox.deselect()

# form_model field key -> the widget attribute that shows it.
_TEXT_WIDGETS: Tuple[Tuple[str, str], ...] = (
    ("settings.inspireLog", "entry_inspire_log"),
    ("settings.commandLine", "entry_command_line"),
    ("settings.temp", "entry_temp"),
    ("settings.template", "entry_template"),
    ("tools.inspireCLI", "entry_inspire_cli"),
    ("tools.inspirePSCLI", "entry_inspire_pscli"),
    ("app.jobTimeoutMinutes", "entry_job_timeout"),
    ("path.input", "entry_path_input"),
    ("path.output", "entry_path_output"),
    ("path.jobConfig", "entry_path_job_config"),
    ("icm.server", "entry_icm_server"),
    ("icm.user", "entry_icm_user"),
    ("icm.password", "entry_icm_password"),
    ("icm.approvalState", "entry_icm_approval_state"),
    ("icm.preferredBranches", "entry_icm_preferred_branches"),
    ("database.driver", "entry_db_driver"),
    ("database.server", "entry_db_server"),
    ("database.db", "entry_db_name"),
    ("database.user", "entry_db_user"),
    ("database.password", "entry_db_password"),
)
_CHECK_WIDGETS: Tuple[Tuple[str, str], ...] = (
    ("settings.enabled", "checkbox_settings_enabled"),
    ("path.readSubFolders", "checkbox_read_sub_folders"),
    ("icm.useIcm", "checkbox_use_icm"),
    ("icm.strictBranch", "checkbox_icm_strict_branch"),
    ("externalToolsEnabled", "checkbox_external_tools_enabled"),
)
# (field key, editor attribute, its getter)
_EDITOR_WIDGETS: Tuple[Tuple[str, str, str], ...] = (
    ("parameters.cachers", "cachers_editor", "to_list"),
    ("parameters.inputs", "inputs_editor", "to_dict"),
    ("parameters.externalWorkflows", "external_workflows_editor", "to_dict"),
    ("parameters.paramInputs", "param_inputs_editor", "to_list"),
    ("parameters.outputs", "outputs_editor", "to_list"),
    ("externalTools", "external_tools_editor", "to_list"),
    ("formatters", "formatters_editor", "to_list"),
)


class InspireCliApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title(f"Inspire CLI Generator v{__version__}")
        # Before CustomTkinter's own (it sets its logo 200 ms after start unless this was called).
        self._app_icon = find_app_icon()
        if self._app_icon is not None:
            self.iconbitmap(str(self._app_icon))
        # Wide enough that 40% (Configuration) still fits its two-column
        # rows comfortably; never larger than the screen.
        width = min(1440, self.winfo_screenwidth() - 80)
        height = min(880, self.winfo_screenheight() - 120)
        self.geometry(f"{width}x{height}")
        self.minsize(1000, 650)
        # Configuration : Execution split; dragging the sash changes it.
        self._left_ratio = DEFAULT_LEFT_RATIO

        # The open config.yaml: load / save / password encryption (shared with other screens).
        self.document = ConfigDocument(log=self.append_log)
        self._log_queue: "queue.Queue[tuple[str, str]]" = queue.Queue()
        # Hand-off from the generate worker thread back to the Tk main
        # thread. Tkinter is not thread-safe: the worker must never call
        # widget methods or `self.after()` itself - it only puts its result
        # here, and `_drain_log_queue` (always on the main thread) picks it
        # up after flushing the remaining log lines.
        self._done_queue: "queue.Queue[Optional[GenerationResult]]" = queue.Queue()
        # Generic worker -> main-thread hand-off: a worker thread puts a
        # zero-arg callable here; `_drain_log_queue` runs it on the Tk thread.
        self._ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        self._generating = False
        # Set by the Stop button; a fresh Event for every run.
        self._stop_event = threading.Event()
        self._reading_workflow = False
        self._generate_start_time: float = 0.0
        # Remembered expand/collapse state per Configuration section (see
        # CollapsibleSection.key/on_toggle and _on_section_toggle below) -
        # loaded before _build_layout() so each section can be *built*
        # already in its last-used state instead of starting expanded and
        # visibly snapping shut a moment later.
        self._section_states: Dict[str, bool] = app_state.load_expanded_sections()

        self._build_layout()
        self._try_load_default_config()
        self.after(150, self._drain_log_queue)

    # ------------------------------------------------------------------ UI

    def _build_layout(self) -> None:
        # Column 0 (Configuration) and column 2 (Execution) split the width
        # 40 : 60 (DEFAULT_LEFT_RATIO) through proportional weights in one
        # `uniform` group - Tk then keeps that proportion at every window
        # size by itself. Dragging the sash in column 1 changes the ratio
        # (_apply_split). minsize stops either panel being squeezed out.
        self.grid_columnconfigure(1, weight=0, minsize=SASH_WIDTH)
        self._apply_split(self._left_ratio)
        self.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, columnspan=3, sticky="ew", padx=15, pady=(15, 5))
        ctk.CTkLabel(header, text="🎨 Inspire CLI Generator", font=ctk.CTkFont(size=22, weight="bold")).pack(
            side="left"
        )
        # The config path label is created here but packed AFTER the buttons
        # below: pack hands out space in packing order, so a long path must
        # not get its full width first and push the buttons off the window.
        # It shows the path middle-elided to whatever width is left.
        self._config_path_text = "(no config loaded)"
        self.config_path_label = ctk.CTkLabel(header, text=self._config_path_text, text_color="gray", anchor="w")
        # Icons are CTkImages (see gui_icons.py), not emoji in the text:
        # Tk draws emoji small and off the text baseline on Windows.
        # pack(side="right") places each later button further LEFT, so the
        # visual order is: Save | New Config | Open Config | User Manual | About.
        header_buttons = (
            ("About", "info", 96, self.show_about),
            (USER_MANUAL, "book", 136, self.open_manual),
            ("Open Config...", "folder", 136, self.browse_config),
            ("New Config", "new", 124, self.new_config),
            ("Save Config", "save", 124, self.save_config),
        )
        for text, icon, width, command in header_buttons:
            ctk.CTkButton(
                header, text=text, image=ctk_icon(icon), compound="left", width=width, command=command
            ).pack(side="right", padx=(6, 0))
        self.config_path_label.pack(side="left", padx=15, fill="x", expand=True)
        header.bind("<Configure>", lambda _e: self._refresh_config_path_label(), add="+")

        # Left panel: configuration, scrollable (mirrors the "Configuration" panel of the old web UI)
        self.left_panel = ctk.CTkScrollableFrame(self, label_text="Configuration")
        self.left_panel.grid(row=1, column=0, sticky="nsew", padx=(15, 0), pady=(5, 15))
        self.left_panel.grid_columnconfigure(1, weight=1)
        self._build_settings_section(self.left_panel)

        # Sash: thin draggable strip between Configuration and Execution.
        # Drag it left/right to resize the Configuration panel - Execution
        # simply takes up whatever width is left (its column has weight=1).
        # Plain tk.Frame, not CTkFrame - a CTkFrame draws itself through an
        # internal CTkCanvas child that sits on top and swallows clicks
        # before they ever reach bindings on the frame itself.
        self.sash = tk.Frame(self, width=8, background="gray65", cursor="sb_h_double_arrow")
        self.sash.grid(row=1, column=1, sticky="ns", pady=(5, 15))
        self.sash.bind("<ButtonPress-1>", self._on_sash_press)
        self.sash.bind("<B1-Motion>", self._on_sash_drag)
        self.sash.bind("<ButtonRelease-1>", self._on_sash_release)

        # Thin preview line shown *on top of* everything else while actively
        # dragging (see _on_sash_drag) - placed with place(), independent of
        # the grid, so it can slide freely without forcing every widget in
        # Configuration to re-layout and redraw on each pixel of mouse
        # movement. The real resize (grid_columnconfigure, which *does*
        # trigger that full relayout) only happens once, on mouse release -
        # this is the same "preview line, commit on drop" approach editors
        # like VS Code use for exactly this reason: CustomTkinter widgets
        # draw themselves via an internal Canvas (for rounded corners etc.),
        # which is noticeably more expensive to redraw than plain Tk widgets,
        # so resizing live on every motion event visibly stutters once a
        # panel has more than a handful of them - continuously re-laying-out
        # the whole Configuration panel (a couple dozen entries/labels/
        # buttons) on every single pixel of drag is the actual cost, not
        # something a few more optimizations inside the loop can fix.
        self._sash_ghost = tk.Frame(self, width=2, background="#5b4fdb")

        # Right panel: actions + live logs (mirrors the "Execution Logs" panel of the old web UI)
        right = ctk.CTkFrame(self)
        right.grid(row=1, column=2, sticky="nsew", padx=(0, 15), pady=(5, 15))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(2, weight=1)
        self._build_actions_section(right)

    # A real mouse click is never perfectly still - between button-down and
    # button-up the pointer typically drifts a pixel or two, which still
    # fires <B1-Motion>. Without a dead zone, that jitter alone nudged
    # Configuration a couple of pixels narrower on every plain click on the
    # sash, even with no dragging intended - reported as the panel "shrinking
    # left a little" just from clicking it. Motion has to exceed this many
    # pixels (from the initial press point) before it's treated as an actual
    # drag; below that, the panel width is left untouched.
    _SASH_DRAG_THRESHOLD = 4

    def _on_sash_press(self, event: Any) -> None:
        self._sash_drag_start_x = event.x_root
        self._sash_drag_start_width = self._current_left_column_width()
        self._sash_dragging = False

    def _current_left_column_width(self) -> int:
        # The column's real rendered width (pad included) - the drag
        # baseline. Not left_panel.winfo_width(): the panel sits 15px inside
        # its column (padx), and starting from that made every drag first
        # snap the panel 15px narrower.
        return int(self.grid_bbox(0, 1)[2])

    def _on_sash_drag(self, event: Any) -> None:
        delta = event.x_root - self._sash_drag_start_x

        if not self._sash_dragging:
            if abs(delta) < self._SASH_DRAG_THRESHOLD:
                return  # still within click jitter - not a real drag yet
            # The pointer just crossed the dead zone - but a real hand
            # doesn't move in a straight line: it often overshoots a few
            # pixels in one direction before settling into the intended
            # drag direction. If we kept using the original press point as
            # the reference, that overshoot itself would be applied as a
            # (small but visible) resize the instant the threshold was
            # crossed - e.g. a brief flick left before dragging right would
            # still shrink Configuration for a moment before it grows, which
            # is exactly the "shifts left before it can move right" symptom.
            # Re-baseline to *this* point instead, so only movement beyond
            # the threshold crossing counts - the jitter that triggered the
            # drag is discarded rather than applied.
            self._sash_dragging = True
            self._sash_drag_start_x = event.x_root
            self._sash_drag_start_width = self._current_left_column_width()
            self._sash_pending_width = self._sash_drag_start_width
            self._show_sash_ghost(self._sash_drag_start_width)
            return

        delta = event.x_root - self._sash_drag_start_x
        new_width = self._sash_drag_start_width + delta
        # Never let either panel get dragged down to something unusable -
        # Configuration keeps at least 320px, and at least 320px is always
        # left over for Execution (+ the 8px sash + outer padding).
        columns = max(1, self.winfo_width() - SASH_WIDTH)
        new_width = round(left_ratio_for(self.winfo_width(), new_width) * columns)
        # Only move the lightweight preview line here - not the real panels.
        # See the comment on self._sash_ghost above for why.
        self._sash_pending_width = new_width
        self._show_sash_ghost(new_width)

    def _show_sash_ghost(self, x: int) -> None:
        self._sash_ghost.place(
            in_=self, x=x, y=self.sash.winfo_y(), width=2, height=self.sash.winfo_height()
        )
        self._sash_ghost.lift()

    def _on_sash_release(self, event: Any) -> None:
        # Nothing to do for a plain click that never crossed the drag
        # threshold - _on_sash_drag never ran far enough to set these.
        if not getattr(self, "_sash_dragging", False):
            return
        self._sash_dragging = False
        self._sash_ghost.place_forget()
        # This is the one point where the real (expensive) relayout happens -
        # once, for the final width, instead of once per pixel of motion.
        # Applied as a ratio, so a later window resize keeps this split.
        self._apply_split(left_ratio_for(self.winfo_width(), self._sash_pending_width))

    def _apply_split(self, ratio: float) -> None:
        self._left_ratio = ratio
        left, right = split_weights(ratio)
        self.grid_columnconfigure(0, weight=left, uniform="split", minsize=MIN_PANEL_WIDTH + PANEL_PAD)
        self.grid_columnconfigure(2, weight=right, uniform="split", minsize=MIN_PANEL_WIDTH + PANEL_PAD)

    def _collapsible(self, parent: Any, title: str, key: str) -> "CollapsibleSection":
        """CollapsibleSection factory that wires in expand/collapse memory -
        every section in Configuration (Settings/Path/ICM/Database/Inputs/
        Param Inputs/Outputs) is built through this rather than constructing
        CollapsibleSection directly, so remembering state is automatic and
        can't be forgotten on a future section.
        """
        return CollapsibleSection(
            parent,
            title,
            start_expanded=self._section_states.get(key, True),
            key=key,
            on_toggle=self._on_section_toggle,
        )

    def _on_section_toggle(self, key: str, expanded: bool) -> None:
        self._section_states[key] = expanded
        app_state.save_expanded_sections(self._section_states)

    def _build_settings_section(self, parent: Any) -> None:
        row = 0

        def section_title(text: str) -> None:
            nonlocal row
            ctk.CTkLabel(parent, text=text, font=ctk.CTkFont(size=15, weight="bold"), text_color="#5b4fdb").grid(
                row=row, column=0, columnspan=2, sticky="w", padx=10, pady=(16, 4)
            )
            row += 1

        section_title("Tools")
        ctk.CTkLabel(parent, text="Engine", width=LABEL_WIDTH, anchor="w").grid(
            row=row, column=0, sticky="w", padx=(10, 5), pady=4
        )
        # app.defaultProcessType: InspireCLI (local) or InspirePSCLI (Formatters).
        self.option_engine = ctk.CTkOptionMenu(
            parent, values=list(ENGINES), width=160, command=self._on_engine_changed
        )
        self.option_engine.grid(row=row, column=1, sticky="w", padx=(0, 10), pady=4)
        row += 1
        # The picker only lists the right console exe; a name typed into the
        # dialog is still checked, so InspireCLI / InspirePSCLI can't be swapped.
        self.entry_inspire_cli = browse_entry_row(
            parent, row, INSPIRE_CLI_EXE, kind="open_file",
            filetypes=[("InspireCLI", INSPIRE_CLI_EXE)],
            validate=lambda path: wrong_executable(path, INSPIRE_CLI_EXE),
        )
        row += 1
        self.entry_inspire_pscli = browse_entry_row(
            parent, row, INSPIRE_PSCLI_EXE, kind="open_file",
            filetypes=[("InspirePSCLI", INSPIRE_PSCLI_EXE)],
            validate=lambda path: wrong_executable(path, INSPIRE_PSCLI_EXE),
        )
        row += 1

        self.settings_section = settings_section = self._collapsible(parent, "Settings", "settings")
        settings_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        sr = 0
        self.checkbox_settings_enabled = checkbox_row(
            settings_section.content, sr, "Enable InspireCLI generation"
        )
        sr += 1
        self.entry_inspire_log = browse_entry_row(settings_section.content, sr, "Inspire log dir", kind="dir")
        sr += 1
        self.entry_command_line = browse_entry_row(
            settings_section.content, sr, "Batch file path", kind="save_file",
            filetypes=[("Text files", "*.txt"), ALL_FILES],
        )
        sr += 1
        self.entry_temp = browse_entry_row(settings_section.content, sr, "Temp dir", kind="dir")
        sr += 1
        self.entry_template = browse_entry_row(
            settings_section.content, sr, ".wfd template", kind="open_file",
            filetypes=[("Inspire workflow", "*.wfd"), ALL_FILES],
        )
        sr += 1

        self.path_section = path_section = self._collapsible(parent, "Path", "path")
        path_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        sr = 0
        self.entry_path_input = browse_entry_row(path_section.content, sr, "Input dir", kind="dir")
        sr += 1
        self.checkbox_read_sub_folders = checkbox_row(path_section.content, sr, "Read sub folders")
        sr += 1
        self.entry_path_output = browse_entry_row(path_section.content, sr, "Output dir", kind="dir")
        sr += 1
        self.entry_path_job_config = browse_entry_row(path_section.content, sr, "Job-config dir", kind="dir")
        sr += 1

        self.icm_section = icm_section = self._collapsible(parent, "ICM", "icm")
        icm_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        sr = 0
        self.checkbox_use_icm = checkbox_row(icm_section.content, sr, "Use ICM")
        sr += 1
        self.entry_icm_server = entry_row(icm_section.content, sr, "Server")
        sr += 1
        self.entry_icm_user = entry_row(icm_section.content, sr, "User")
        sr += 1
        self.entry_icm_password = entry_row(icm_section.content, sr, "Password", show="*")
        sr += 1
        self.entry_icm_approval_state = entry_row(icm_section.content, sr, "Approval state")
        sr += 1
        self.entry_icm_preferred_branches = entry_row(icm_section.content, sr, "Preferred branches")
        sr += 1
        # FBNI:<branch> instead of B:<branch> - see IcmConfig.strict_branch.
        self.checkbox_icm_strict_branch = checkbox_row(icm_section.content, sr, "Strict branch (FBNI)")
        sr += 1

        # Inspire Production Server instances for the InspirePSCLI engine.
        self.formatters_section = formatters_section = self._collapsible(
            parent, "Formatters  (Inspire Production Server - InspirePSCLI engine)", "formatters"
        )
        formatters_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        self.formatters_editor = FormattersEditor(formatters_section.content, on_test=self._test_formatter)
        self.formatters_editor.grid(row=0, column=0, columnspan=3, sticky="ew")
        # app.jobTimeoutMinutes - empty / 0 = no limit.
        self.entry_job_timeout = entry_row(
            formatters_section.content, 1, "Job timeout (min)", placeholder="empty / 0 = no limit"
        )

        self.database_section = database_section = self._collapsible(parent, "Database", "database")
        database_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        sr = 0
        self.entry_db_driver = entry_row(database_section.content, sr, "Driver")
        sr += 1
        self.entry_db_server = entry_row(database_section.content, sr, "Server")
        sr += 1
        self.entry_db_name = entry_row(database_section.content, sr, "Database name")
        sr += 1
        self.entry_db_user = entry_row(database_section.content, sr, "User")
        sr += 1
        self.entry_db_password = entry_row(database_section.content, sr, "Password", show="*")
        sr += 1

        # One "Read from .wfd" bar for Cacher / Inputs / Param Inputs / Outputs:
        # a single `InspireCLI <wfd> -h` fills all four, so it sits right above them and
        # stays visible even when those sections are collapsed.
        self.wfd_read_bar = ReadFromWfdBar(parent, "🔍 Read from .wfd", self.read_workflow_info)
        self.wfd_read_bar.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10, pady=(10, 2))
        row += 1

        # DataCacher modules sit before Inputs: their cache file is a -dif
        # flag too, but with its own on/off switch (-usecache<name>).
        self.cachers_section = cachers_section = self._collapsible(
            parent, 'Cacher  (-usecache<name> / -dif<name> ".tsd")', "cachers"
        )
        cachers_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        self.cachers_editor = CacherEditor(
            cachers_section.content,
            resolve_value=lambda value: resolve_value(value, self._collect_form()),
        )
        self.cachers_editor.grid(row=0, column=0, columnspan=3, sticky="ew")
        self._on_engine_changed(self.option_engine.get())

        self.inputs_section = inputs_section = self._collapsible(
            parent, 'Inputs  (-dif<name> "<path>")', "inputs"
        )
        inputs_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        self.inputs_editor = InputsEditor(
            inputs_section.content,
            resolve_value=lambda value: resolve_value(value, self._collect_form()),
        )
        self.inputs_editor.grid(row=0, column=0, columnspan=3, sticky="ew")

        self.external_workflows_section = external_workflows_section = self._collapsible(
            parent, 'External Workflows  (-extwfd<module> "<child .wfd>")', "external_workflows"
        )
        external_workflows_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        self.external_workflows_editor = ExternalWorkflowsEditor(
            external_workflows_section.content,
            resolve_value=lambda value: resolve_value(value, self._collect_form()),
        )
        self.external_workflows_editor.grid(row=0, column=0, columnspan=3, sticky="ew")

        self.param_inputs_section = param_inputs_section = self._collapsible(
            parent, 'Param Inputs  (-<command><moduleName> "<value>")', "param_inputs"
        )
        param_inputs_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        self.param_inputs_editor = ParamInputsEditor(
            param_inputs_section.content,
            resolve_value=lambda value: resolve_value(value, self._collect_form()),
        )
        self.param_inputs_editor.grid(row=0, column=0, columnspan=3, sticky="ew")

        self.outputs_section = outputs_section = self._collapsible(parent, "Outputs", "outputs")
        outputs_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        self.outputs_editor = OutputsEditor(
            outputs_section.content,
            get_job_config_dir=self._job_config_dir,
        )
        self.outputs_editor.grid(row=0, column=0, columnspan=3, sticky="ew")

        self.external_tools_section = external_tools_section = self._collapsible(
            parent, "External Tools", "external_tools"
        )
        external_tools_section.grid(row=row, column=0, columnspan=3, sticky="ew", padx=10)
        row += 1
        self.checkbox_external_tools_enabled = checkbox_row(
            external_tools_section.content, 0, "Enable External Tools"
        )
        self.external_tools_editor = ExternalToolsEditor(external_tools_section.content)
        self.external_tools_editor.grid(row=1, column=0, columnspan=3, sticky="ew")

    def _build_actions_section(self, parent: Any) -> None:
        ctk.CTkLabel(parent, text="Execution", font=ctk.CTkFont(size=15, weight="bold"), text_color="#5b4fdb").grid(
            row=0, column=0, sticky="w", padx=10, pady=(10, 4)
        )
        buttons = ctk.CTkFrame(parent, fg_color="transparent")
        buttons.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 10))
        buttons.grid_columnconfigure(0, weight=1)
        self.generate_btn = ctk.CTkButton(
            buttons, text="▶️  Generate Output", height=40, font=ctk.CTkFont(size=14, weight="bold"),
            fg_color="#43a047", hover_color="#2e7d32", command=self.on_generate_clicked,
        )
        self.generate_btn.grid(row=0, column=0, sticky="ew")
        # Enabled only while a run is going - see on_stop_clicked.
        self.stop_btn = ctk.CTkButton(
            buttons, text="⏹  Stop", width=110, height=40, font=ctk.CTkFont(size=14, weight="bold"),
            hover_color="#b71c1c", command=self.on_stop_clicked,
        )
        self.stop_btn.grid(row=0, column=1, padx=(8, 0))
        self._set_stop_button(enabled=False)

        self.log_box = ctk.CTkTextbox(parent, wrap="word")
        self.log_box.grid(row=2, column=0, sticky="nsew", padx=10, pady=(0, 10))
        self.log_box.configure(state="disabled")
        for tag, color in LOG_COLORS.items():
            self.log_box.tag_config(tag, foreground=color)
        # Configured last = drawn on top of the line colours above.
        self.log_box.tag_config(HIGHLIGHT_TAG, **HIGHLIGHT_COLORS)
        attach_textbox_context_menu(self.log_box)

        ctk.CTkButton(parent, text="Clear Logs", fg_color="#8e8e8e", hover_color="#6e6e6e", command=self.clear_logs).grid(
            row=3, column=0, sticky="ew", padx=10, pady=(0, 10)
        )

    # ------------------------------------------------------------- config IO

    @property
    def config_path(self) -> Optional[Path]:
        return self.document.path

    @property
    def raw(self) -> Dict[str, Any]:
        return self.document.raw

    def _try_load_default_config(self) -> None:
        path = self.document.startup_path()
        if path is not None:
            self._load_config_file(path)

    def browse_config(self) -> None:
        path = filedialog.askopenfilename(
            title="Open config.yaml", filetypes=[YAML_FILES, ALL_FILES]
        )
        if path:
            self._load_config_file(Path(path))

    def new_config(self) -> None:
        """"New Config": saves a new config.yaml that copies Tools / Settings /
        Path / ICM / Database from the form as it is now (unsaved edits
        included), with the row lists empty, then switches the window to it
        (ConfigDocument.create_from). The current file is not touched."""
        current_form = self._collect_form()
        initial_dir = str(self.config_path.parent) if self.config_path else None
        chosen = filedialog.asksaveasfilename(
            title="New config - save as", initialdir=initial_dir, initialfile="config_new.yaml",
            defaultextension=".yaml", filetypes=[YAML_FILES],
        )
        if not chosen:
            return
        try:
            tree = self.document.create_from(current_form, Path(chosen))
        except ConfigDocumentError as e:
            messagebox.showerror(e.title, str(e))
            return
        self._populate_form(tree)
        self._config_path_text = chosen
        self._refresh_config_path_label()

    def _refresh_config_path_label(self) -> None:
        """Shows the config path middle-elided ("G:/python-…/config/config.yaml")
        so it fits the space the header buttons leave, keeping the file name."""
        label = self.config_path_label
        available = label.winfo_width() - 8
        if available <= 1:  # not laid out yet - the <Configure> binding retries
            label.configure(text=self._config_path_text)
            return
        font = tkfont.Font(font=label._label.cget("font"))
        label.configure(text=elide_middle(self._config_path_text, lambda s: font.measure(s) <= available))

    def open_manual(self) -> None:
        """"User Manual": opens the bundled HTML manual in the default browser."""
        try:
            manual = find_manual()
        except FileNotFoundError as e:
            messagebox.showerror(USER_MANUAL, str(e))
            return
        if not webbrowser.open(manual.as_uri()):
            messagebox.showerror(USER_MANUAL, f"Could not open a web browser for:\n{manual}")

    def show_about(self) -> None:
        """Opens a small modal "About" window: developer credit, the AI tool
        used to build this program, and the open-source libraries it's built
        on (kept in sync with requirements.txt by hand - there are only a
        few, so a hard-coded list is simpler than parsing that file here).
        """
        dialog = ctk.CTkToplevel(self)
        dialog.title("About")
        if self._app_icon is not None:
            dialog.iconbitmap(str(self._app_icon))
        # No fixed geometry: the window sizes itself to its content, so the
        # Close button can't be cut off when a line is added (it was, with
        # the Pillow credit + version line in a fixed 420x380).
        dialog.resizable(False, False)
        # Keep it on top of, and tied to, the main window.
        dialog.transient(self)

        frame = ctk.CTkFrame(dialog, fg_color="transparent")
        frame.pack(fill="both", expand=True, padx=20, pady=20)

        ctk.CTkLabel(
            frame, text="🎨 Inspire CLI Generator", font=ctk.CTkFont(size=18, weight="bold")
        ).pack(anchor="w")
        ctk.CTkLabel(frame, text=f"Version {__version__}", text_color="gray50").pack(anchor="w", pady=(0, 12))

        def _section(title: str) -> None:
            ctk.CTkLabel(
                frame, text=title, font=ctk.CTkFont(size=13, weight="bold"), text_color="gray70"
            ).pack(anchor="w", pady=(10, 2))

        _section("Developer")
        ctk.CTkLabel(frame, text="Jaturon Pantasuma", anchor="w", justify="left").pack(anchor="w")

        _section("Built with")
        ctk.CTkLabel(
            frame,
            text="Claude (Anthropic) — AI pair-programming assistant used\nto design and develop this application.",
            anchor="w",
            justify="left",
        ).pack(anchor="w")

        _section("Open source")
        for line in (
            "CustomTkinter — modern Tkinter widgets (MIT)",
            "PyYAML — YAML parsing (MIT)",
            "cryptography — config value encryption (Apache-2.0 / BSD)",
            "Pillow — button icons (MIT-CMU)",
        ):
            ctk.CTkLabel(frame, text=f"• {line}", anchor="w", justify="left").pack(anchor="w")

        ctk.CTkButton(frame, text="Close", width=90, command=dialog.destroy).pack(pady=(18, 0))

        # Center over the main window, then grab focus - after the window
        # manager has actually placed it (update_idletasks), otherwise
        # winfo_width()/height() below can still read the pre-geometry
        # default size.
        dialog.update_idletasks()
        x = self.winfo_x() + (self.winfo_width() - dialog.winfo_width()) // 2
        y = self.winfo_y() + (self.winfo_height() - dialog.winfo_height()) // 2
        dialog.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        dialog.grab_set()

    def _load_config_file(self, path: Path) -> None:
        try:
            raw = self.document.load(path)
        except ConfigDocumentError as e:
            messagebox.showerror(e.title, str(e))
            return
        self._config_path_text = str(path)
        self._refresh_config_path_label()
        self._populate_form(raw)

    def _populate_form(self, raw: Dict[str, Any]) -> None:
        """Shows `raw` in the form (form_model.fields_from_tree: defaults,
        decrypted passwords)."""
        secret_key = self.document.secret_key()
        fields = fields_from_tree(raw, lambda value, key: self.document.reveal(value, key, secret_key))
        for key, attr in _TEXT_WIDGETS:
            _set_entry(getattr(self, attr), fields[key])
        for key, attr in _CHECK_WIDGETS:
            _set_checked(getattr(self, attr), fields[key])
        self.option_engine.set(fields[ENGINE_FIELD])
        self._on_engine_changed(fields[ENGINE_FIELD])  # set() does not call the command
        for key, attr, _ in _EDITOR_WIDGETS:
            getattr(self, attr).load(fields[key])

    def _on_engine_changed(self, engine: str) -> None:
        """Cacher "Wait" only matters to InspirePSCLI (InspireCLI runs one
        job at a time anyway) - greyed out for the other engine; the ticks
        are kept and saved."""
        self.cachers_editor.set_wait_enabled(engine == ENGINE_INSPIRE_PSCLI)

    def _collect_form(self) -> Dict[str, Any]:
        """The config tree as the form shows it now (form_model.tree_from_fields),
        keeping every section the form does not show exactly as loaded."""
        fields: Dict[str, Any] = {key: getattr(self, attr).get() for key, attr in _TEXT_WIDGETS}
        fields.update({key: bool(getattr(self, attr).get()) for key, attr in _CHECK_WIDGETS})
        fields[ENGINE_FIELD] = self.option_engine.get()
        fields.update({key: getattr(getattr(self, attr), getter)() for key, attr, getter in _EDITOR_WIDGETS})
        return tree_from_fields(self.raw, fields)

    def save_config(self) -> bool:
        path = None
        if self.config_path is None:
            chosen = filedialog.asksaveasfilename(
                title="Save config.yaml as", defaultextension=".yaml",
                filetypes=[YAML_FILES],
            )
            if not chosen:
                return False
            path = Path(chosen)
        try:
            self.document.save(self._collect_form(), path)
        except ConfigDocumentError as e:
            messagebox.showerror(e.title, str(e))
            return False
        return True

    # --------------------------------------------------------------- logs

    def append_log(self, message: str, level: str) -> None:
        self._log_queue.put((message, level))

    def _drain_log_queue(self) -> None:
        """Main-thread poller: flushes queued log lines into the log box, then
        handles a finished generate run, if any. Always reschedules itself,
        even if a step above raises, so the log panel never stops updating.
        """
        try:
            self._flush_log_lines()
            self._run_ui_callbacks()
            self._handle_generate_done()
        finally:
            self.after(150, self._drain_log_queue)

    def _run_ui_callbacks(self) -> None:
        while True:
            try:
                callback = self._ui_queue.get_nowait()
            except queue.Empty:
                return
            callback()

    def _flush_log_lines(self) -> None:
        """Writes up to LOG_BATCH_LINES queued lines per tick in one go (one
        state switch and one scroll, not one per line - a PSCLI run prints
        thousands of long lines and the per-line version froze the window),
        keeps the box at LOG_MAX_LINES (the run log file keeps every line)
        and only follows the end when the user has not scrolled up to read."""
        batch = take_batch(self._log_queue, LOG_BATCH_LINES)
        if not batch:
            return
        box = self.log_box
        follow = box.yview()[1] >= 0.999
        box.configure(state="normal")
        for message, level in batch:
            line_start = box.index("end-1c")
            box.insert("end", f"{message}\n", log_tag_for(message, level))
            for start, end in log_highlights(message):
                box.tag_add(HIGHLIGHT_TAG, f"{line_start}+{start}c", f"{line_start}+{end}c")
        excess = excess_log_lines(box.index("end-1c"), LOG_MAX_LINES)
        if excess:
            box.delete("1.0", f"{excess + 1}.0")
        if follow:
            box.see("end")
        box.configure(state="disabled")

    def _handle_generate_done(self) -> None:
        try:
            result = self._done_queue.get_nowait()
        except queue.Empty:
            return
        self._on_generate_finished(result)

    def clear_logs(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    # ---------------------------------------------------------- generation

    def on_generate_clicked(self) -> None:
        if self._generating:
            return
        if self.config_path is None:
            messagebox.showwarning("No config", "Open or save a config.yaml first.")
            return
        if not self.save_config():
            return

        self._generating = True
        self._stop_event = threading.Event()
        self._generate_start_time = time.monotonic()
        self.generate_btn.configure(state="disabled", text="Generating... (00:00)")
        self._set_stop_button(enabled=True)
        self._tick_elapsed_time()
        thread = threading.Thread(target=self._run_generate_thread, daemon=True)
        thread.start()

    def _set_stop_button(self, enabled: bool, text: str = "⏹  Stop") -> None:
        # Grey when disabled - CTkButton keeps its fg_color otherwise, and a
        # red button that does nothing looks broken.
        self.stop_btn.configure(
            state="normal" if enabled else "disabled", text=text,
            fg_color=STOP_COLOR if enabled else STOP_DISABLED_COLOR,
        )

    def on_stop_clicked(self) -> None:
        if not self._generating or self._stop_event.is_set():
            return
        if not messagebox.askyesno(
            "Stop generation",
            "Stop this run?\n\n"
            "Outputs not started yet are skipped and the running InspireCLI / InspirePSCLI "
            "process is ended. External Tools will not run.\n\n"
            "InspirePSCLI: jobs running on a Formatter are aborted there.",
            icon="warning",
        ):
            return
        self._stop_event.set()
        self._set_stop_button(enabled=False, text="Stopping...")
        self.append_log("⏹ Stop requested - ending the run...", "WARNING")

    def _tick_elapsed_time(self) -> None:
        # Live "how long has this been running" readout, right on the button
        # itself - answers "is it still doing something?" without needing a
        # separate widget/layout change. Ticks every 500ms; stops on its own
        # the moment self._generating goes False (see _on_generate_finished),
        # so there's nothing to cancel explicitly here.
        if not self._generating:
            return
        elapsed = time.monotonic() - self._generate_start_time
        self.generate_btn.configure(text=f"Generating... ({format_elapsed(elapsed)})")
        self.after(500, self._tick_elapsed_time)

    def _run_generate_thread(self) -> None:
        """Worker thread - must not touch any Tk widget or call `self.after()`
        (Tkinter is not thread-safe): log lines go through `append_log`, the
        result through `_done_queue`."""
        self._done_queue.put(session.generate(self.config_path, self.append_log, self._stop_event))

    def _on_generate_finished(self, result: Optional[GenerationResult]) -> None:
        elapsed = time.monotonic() - self._generate_start_time
        self.append_log(f"Total time: {format_elapsed(elapsed)}", "INFO")
        self._generating = False
        self.generate_btn.configure(state="normal", text="▶️  Generate Output")
        self._set_stop_button(enabled=False)


    # ------------------------------------------------- read outputs from .wfd

    def _job_config_dir(self) -> str:
        """Settings > Path > Job-config dir from the current form, with any
        ${...} placeholders resolved (used by the Outputs config "..." picker)."""
        return resolve_value(self.entry_path_job_config.get().strip(), self._collect_form())

    def _test_formatter(self, entry: Dict[str, Any], set_status: Callable[[str, str], None]) -> None:
        """Formatters "Test" button: session.check_formatter_row on a worker
        thread; the result goes back to the row through the UI queue."""
        tree = self._collect_form()

        def worker() -> None:
            result = session.check_formatter_row(entry, tree)
            self._ui_queue.put(lambda: set_status(result.short_text, result.kind))
            if result.log_line is not None:
                self.append_log(*result.log_line)

        threading.Thread(target=worker, name="test-formatter", daemon=True).start()

    def read_workflow_info(self) -> None:
        """"Read from .wfd": runs `InspireCLI <wfd> -h` with the *current form
        values* (no save needed) on a worker thread, then fills the name
        dropdowns of Cacher / Inputs / External Workflows / Param Inputs /
        Outputs."""
        if self._reading_workflow:
            return
        try:
            config = session.prepare_workflow_read(self._collect_form(), self.append_log)
        except session.WorkflowReadRefused as e:
            (messagebox.showwarning if e.warning else messagebox.showerror)(e.title, str(e))
            return
        self._reading_workflow = True
        self.wfd_read_bar.set_reading(True)
        # Module names already in config.yaml help split -<command><moduleName>
        # flags for ParamInput modules not named the standard ParamInput<N>.
        param_modules = [item["moduleName"] for item in self.param_inputs_editor.to_list()]
        threading.Thread(target=self._read_workflow_thread, args=(config, param_modules), daemon=True).start()

    def _read_workflow_thread(self, config: AppConfig, param_modules: Optional[List[str]] = None) -> None:
        """Worker thread - must not touch Tk; hands the result back via _ui_queue."""
        info, error = session.read_workflow(config, param_modules or ())
        self._ui_queue.put(lambda: self._on_workflow_read(info, error))

    def _on_workflow_read(self, info: Optional[WorkflowInfo], error: Optional[str]) -> None:
        self._reading_workflow = False
        if info is None:
            self.wfd_read_bar.set_reading(False, "✗ failed - see log")
            self.append_log(f"✗ Could not read the workflow: {error}", "ERROR")
            return
        self.cachers_editor.set_known_cachers([c.name for c in info.cachers])
        self.external_workflows_editor.set_known_inputs([e.name for e in info.external_workflows])
        self.inputs_editor.set_known_inputs([i.name for i in info.inputs])
        self.outputs_editor.set_known_outputs([o.name for o in info.outputs], {o.name: o.kind for o in info.outputs})
        self.param_inputs_editor.set_known_params([(p.command, p.module) for p in info.param_inputs])
        configured = session.ConfiguredNames(
            cachers=[item["name"] for item in self.cachers_editor.to_list()],
            inputs=list(self.inputs_editor.to_dict()),
            external_workflows=list(self.external_workflows_editor.to_dict()),
            param_inputs=[(item["command"], item["moduleName"]) for item in self.param_inputs_editor.to_list()],
            outputs=[item["moduleName"] for item in self.outputs_editor.to_list()],
        )
        summary, lines = session.workflow_read_report(info, configured)
        self.wfd_read_bar.set_reading(False, summary)
        for message, level in lines:
            self.append_log(message, level)
        for problem in self.outputs_editor.file_type_mismatches():
            self.append_log(f"⚠ Outputs file type: {problem} - pick another File type", "WARNING")


def run_gui() -> None:
    rescale_after_move()  # no freeze while dragged to a monitor with another Scale
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(message)s")
    app = InspireCliApp()
    app.mainloop()
