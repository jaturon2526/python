"""Editable row-list widgets for the list-shaped parts of config.yaml:
`parameters.cachers`, `parameters.inputs`, `parameters.paramInputs`,
`parameters.outputs` and `externalTools`.

Split out of gui.py (no behaviour change). Each editor exposes the same
small contract the main window relies on: `load(<yaml value>)` to populate
rows and `to_dict()` / `to_list()` to read them back for Save Config.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, messagebox

from .config_loader import to_placeholder_path
from .gui_combobox import SearchableComboBox
from .gui_widgets import ALL_FILES, attach_entry_context_menu
from .output_file_type import file_types_for_output_kind, is_data_output_type
from .ui_core.command_line import PASTE_COMMAND_TEXT, PASTE_COMMAND_TITLE, PasteCommandError, parse_pasted_command
from .ui_core.display import (
    CODEC_CHOICES,
    FILE_TYPE_CHOICES,
    NO_CODEC,
    NO_FILE_TYPE,
    cacher_to_dict,
    external_tool_to_dict,
    format_timeout_for_display,
    formatter_row_to_dict,
    initial_dir_for,
    inputs_to_dict,
    output_to_dict,
    slash_path,
)

def attach_value_picker(
    button: ctk.CTkButton,
    value_entry: ctk.CTkEntry,
    resolve_value: Callable[[str], str],
    allow_folder: bool = True,
) -> None:
    """Makes `button` a "..." picker for a row's path value, starting in the
    folder the entry's current value points to (${...} resolved by
    `resolve_value`). The pick is written back as an absolute path with
    forward slashes.

    - allow_folder=True (Param Inputs - a value may be a folder like
      InputPath or a file): the button opens a small menu, Select folder /
      Select file.
    - allow_folder=False (Inputs - a -dif value is always a file): the button
      opens the file picker directly.

    Takes an already-created button (not creating its own) because rows pack
    their right-hand buttons before the entry they belong to.
    """

    def pick(folder: bool) -> None:
        initialdir = initial_dir_for(resolve_value(value_entry.get()))
        if folder:
            chosen = filedialog.askdirectory(title="Select folder", initialdir=initialdir, mustexist=True)
        else:
            chosen = filedialog.askopenfilename(
                title="Select file", initialdir=initialdir, filetypes=[ALL_FILES]
            )
        if chosen:
            value_entry.delete(0, "end")
            value_entry.insert(0, slash_path(chosen))

    def show_menu() -> None:
        menu = tk.Menu(button, tearoff=0)
        menu.add_command(label="📁 Select folder...", command=lambda: pick(folder=True))
        menu.add_command(label="📄 Select file...", command=lambda: pick(folder=False))
        try:
            menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())
        finally:
            menu.grab_release()

    button.configure(command=show_menu if allow_folder else (lambda: pick(folder=False)))
    button.pick = pick  # type: ignore[attr-defined]  # lets tests drive a pick without the menu


def _remove_button(master: Any, command: Callable[[], None]) -> ctk.CTkButton:
    """The red ✕ used by every row editor - one definition so they all match."""
    return ctk.CTkButton(
        master, text="✕", width=28, fg_color="#c0392b", hover_color="#922b21", command=command
    )


class ReadFromWfdBar(ctk.CTkFrame):
    """"🔍 Read from .wfd" button + status text - one bar above the Inputs
    section. A single `InspireCLI <wfd> -h` read fills the Cacher, Inputs, Param
    Inputs and Outputs dropdowns."""

    def __init__(self, master: Any, label: str, command: Callable[[], None]) -> None:
        super().__init__(master, fg_color="transparent")
        self._label = label
        self.button = ctk.CTkButton(self, text=label, width=170, command=command)
        self.button.pack(side="left")
        self.status_label = ctk.CTkLabel(self, text="", text_color="gray40")
        self.status_label.pack(side="left", padx=(8, 0))

    def set_reading(self, reading: bool, status: str = "") -> None:
        self.button.configure(
            state="disabled" if reading else "normal",
            text="⏳ Reading..." if reading else self._label,
        )
        self.status_label.configure(text=status)


CACHER_HINT = (
    "Clear = delete the .tsd before every Generate.\n"
    "Wait = InspirePSCLI engine only: run jobs one at a time until every ticked .tsd exists, then in parallel "
    "(none ticked = until the first .tsd appears)."
)


def _wrap_to(label: Any, width: int) -> None:
    """Sets a label's wraplength to `width` (only when it changed - a
    wrap change resizes the label, which must not loop)."""
    wrap = max(int(width) - 8, 200)
    if getattr(label, "_wrapped_to", None) != wrap:
        label._wrapped_to = wrap
        label.configure(wraplength=wrap)


class CacherEditor(ctk.CTkFrame):
    """Editable list of `parameters.cachers` - the workflow's DataCacher
    modules. Each row: [✓ Use] [name ▾] [cache file .tsd] [✓ Clear] [✓ Wait] [...] [✕],
    "Clear" = delete the .tsd at the start of every Generate (clearBeforeRun,
    see runner._clear_cacher_files), "Wait" = with InspirePSCLI, run jobs one
    at a time until this .tsd exists (waitBeforeParallel, see
    runner._cache_ready_check). Rendered
    as `-usecache<name> "true"` + `-dif<name> "<file>"`, or just
    `-usecache<name> "false"` when "Use" is unticked (see
    inspire_service.cacher_args).

    name is an editable dropdown, filled with the workflow's `-usecache`
    modules by the "Read from .wfd" bar (via `set_known_cachers`).
    """

    def __init__(self, master: Any, resolve_value: Optional[Callable[[str], str]] = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.rows: List[Dict[str, Any]] = []
        self._resolve_value = resolve_value or (lambda value: value)
        self.known_cachers: List[str] = []
        self.wait_enabled = True  # False while the engine is InspireCLI (see set_wait_enabled)
        # height=1: see InputsEditor - avoids a 200px gap while empty.
        self.rows_frame = ctk.CTkFrame(self, fg_color="transparent", height=1)
        self.rows_frame.pack(fill="x", expand=True)
        ctk.CTkButton(self, text="+ Add cacher", width=120, command=self.add_row).pack(anchor="w", pady=(6, 0))
        hint = ctk.CTkLabel(
            self, text=CACHER_HINT, text_color=("gray40", "gray60"), font=ctk.CTkFont(size=11),
            justify="left", anchor="w",
        )
        hint.pack(fill="x", pady=(2, 0))
        # Wrap to the editor's width (the left panel is resizable).
        self.bind("<Configure>", lambda event: _wrap_to(hint, event.width), add="+")

    def add_row(
        self, name: str = "", enabled: bool = True, path: str = "", clear: bool = True, wait: bool = False
    ) -> None:
        row_frame = ctk.CTkFrame(self.rows_frame, fg_color="transparent")
        row_frame.pack(fill="x", pady=2)
        row: Dict[str, Any] = {"frame": row_frame}
        # Right-hand buttons first, so the expanding path entry can't squeeze them.
        _remove_button(row_frame, lambda: self.remove_row(row)).pack(side="right", padx=(6, 0))
        browse_btn = ctk.CTkButton(row_frame, text="...", width=28, command=lambda: self._browse_cache_file(row))
        browse_btn.pack(side="right", padx=(4, 0))
        wait_box = ctk.CTkCheckBox(
            row_frame, text="Wait", width=60, checkbox_width=20, checkbox_height=20,
        )
        wait_box.pack(side="right", padx=(6, 0))
        clear_box = ctk.CTkCheckBox(
            row_frame, text="Clear", width=64, checkbox_width=20, checkbox_height=20,
        )
        clear_box.pack(side="right", padx=(6, 0))
        use_box = ctk.CTkCheckBox(
            row_frame, text="Use", width=58, checkbox_width=20, checkbox_height=20,
            command=lambda: self._refresh_row_state(row),
        )
        use_box.pack(side="left", padx=(0, 4))
        name_entry = SearchableComboBox(row_frame, width=150, values=list(self.known_cachers))
        name_entry.set(name)
        name_entry.pack(side="left", padx=(0, 6))
        attach_entry_context_menu(name_entry)
        path_entry = ctk.CTkEntry(row_frame, width=120, placeholder_text="cache file (.tsd)")
        if path:
            path_entry.insert(0, path)
        path_entry.pack(side="left", fill="x", expand=True)
        attach_entry_context_menu(path_entry)
        row.update({"use": use_box, "name": name_entry, "path": path_entry, "browse": browse_btn, "clear": clear_box,
                    "wait": wait_box, "wait_enabled": self.wait_enabled})
        for box, checked in ((use_box, enabled), (clear_box, clear), (wait_box, wait)):
            if checked:
                box.select()
            else:
                box.deselect()
        self._refresh_row_state(row)
        self.rows.append(row)

    @staticmethod
    def _refresh_row_state(row: Dict[str, Any]) -> None:
        """The cache file only matters while "Use" is ticked - grey it out
        otherwise (the value is kept, and still saved). "Wait" also needs the
        InspirePSCLI engine (row["wait_enabled"], see set_wait_enabled)."""
        state = "normal" if row["use"].get() else "disabled"
        row["path"].configure(state=state)
        row["browse"].configure(state=state)
        row["clear"].configure(state=state)
        row["wait"].configure(state=state if row.get("wait_enabled", True) else "disabled")

    def set_wait_enabled(self, enabled: bool) -> None:
        """Greys "Wait" out on every row (and rows added later) unless the
        engine is InspirePSCLI. The ticks are kept and saved."""
        self.wait_enabled = enabled
        for row in self.rows:
            row["wait_enabled"] = enabled
            self._refresh_row_state(row)

    def _browse_cache_file(self, row: Dict[str, Any]) -> None:
        """Save-style picker: the .tsd file usually doesn't exist yet - the
        DataCacher creates it on the first run - so the user may type a new
        name. Choosing an existing file must not ask to overwrite it."""
        current = self._resolve_value(row["path"].get())
        chosen = filedialog.asksaveasfilename(
            title="Cache file location (.tsd)",
            initialdir=initial_dir_for(current),
            initialfile=Path(current).name if current.strip() else "",
            defaultextension=".tsd",
            filetypes=[("DataCacher cache", "*.tsd"), ALL_FILES],
            confirmoverwrite=False,
        )
        if chosen:
            row["path"].delete(0, "end")
            row["path"].insert(0, slash_path(chosen))

    def remove_row(self, row: Dict[str, Any]) -> None:
        row["frame"].destroy()
        self.rows.remove(row)
        if not self.rows:
            self.rows_frame.configure(height=1)  # see InputsEditor.remove_row

    def set_known_cachers(self, names: List[str]) -> None:
        """Fills every row's name dropdown (and rows added later) with `names`
        without changing what is already typed/selected."""
        self.known_cachers = list(names)
        for row in self.rows:
            row["name"].configure(values=list(self.known_cachers))

    def load(self, cachers: List[Dict[str, Any]]) -> None:
        while self.rows:  # remove_row() takes each row out of self.rows
            self.remove_row(self.rows[-1])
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
            cacher_to_dict(row["name"].get(), row["use"].get(), row["path"].get(), row["clear"].get(), row["wait"].get())
            for row in self.rows
        )
        return [entry for entry in entries if entry is not None]


class InputsEditor(ctk.CTkFrame):
    """Editable list of `parameters.inputs` (`name -> path`, rendered as
    `-dif<name> "<path>"`).

    name is an editable dropdown, filled with the workflow's `-dif` inputs by
    the window's "Read from .wfd" bar (via `set_known_inputs`).
    """

    ADD_TEXT = "+ Add input"
    ADD_WIDTH = 120
    VALUE_PLACEHOLDER = "path"

    def __init__(self, master: Any, resolve_value: Optional[Callable[[str], str]] = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.rows: List[Dict[str, Any]] = []
        self._resolve_value = resolve_value or (lambda value: value)
        self.known_inputs: List[str] = []
        self.rows_frame = ctk.CTkFrame(self, fg_color="transparent", height=1)
        # height=1: CTkFrame defaults to a 200px minimum size (see its
        # __init__ signature) that only shrinks once *some* real child has
        # been packed into it - so a rows_frame that starts out (or ends up)
        # with zero rows would otherwise leave a large dead gap between the
        # section title and the "+ Add ..." button below it. pack_propagate
        # stays on, so this baseline is ignored the moment any real row is
        # added - it only matters for the empty state.
        self.rows_frame.pack(fill="x", expand=True)
        ctk.CTkButton(self, text=self.ADD_TEXT, width=self.ADD_WIDTH, command=self.add_row).pack(
            anchor="w", pady=(6, 0)
        )

    def add_row(self, name: str = "", value: str = "") -> None:
        row_frame = ctk.CTkFrame(self.rows_frame, fg_color="transparent")
        row_frame.pack(fill="x", pady=2)
        row: Dict[str, Any] = {"frame": row_frame}
        # ✕ is packed FIRST, on the right: pack hands out space in packing
        # order, so the button always gets its full 28px and the expanding
        # path entry takes whatever is left. Packed last (as before), the
        # entry's requested width ate the space and squeezed the button.
        _remove_button(row_frame, lambda: self.remove_row(row)).pack(side="right", padx=(6, 0))
        browse_btn = ctk.CTkButton(row_frame, text="...", width=28)  # wired to the path entry below
        browse_btn.pack(side="right", padx=(4, 0))
        name_entry = SearchableComboBox(row_frame, width=150, values=list(self.known_inputs))
        name_entry.set(name)
        name_entry.pack(side="left", padx=(0, 6))
        attach_entry_context_menu(name_entry)
        value_entry = ctk.CTkEntry(row_frame, width=120, placeholder_text=self.VALUE_PLACEHOLDER)
        value_entry.insert(0, value)
        value_entry.pack(side="left", fill="x", expand=True)
        attach_entry_context_menu(value_entry)
        # -dif inputs are always files (script / data file), never folders.
        attach_value_picker(browse_btn, value_entry, self._resolve_value, allow_folder=False)
        row.update({"name": name_entry, "value": value_entry, "browse": browse_btn})
        self.rows.append(row)

    def remove_row(self, row: Dict[str, Any]) -> None:
        row["frame"].destroy()
        self.rows.remove(row)
        if not self.rows:
            # Tk's pack geometry manager does not shrink a frame back down
            # on its own once the last real child inside it is destroyed -
            # it stays "stuck" at whatever height the removed row(s) needed,
            # leaving a dead gap between the section title and the "+ Add
            # ..." button below. Explicitly resetting it once the list is
            # empty again is what actually closes that gap.
            self.rows_frame.configure(height=1)

    def set_known_inputs(self, names: List[str]) -> None:
        """Fills every row's name dropdown (and rows added later) with `names`
        without changing what is already typed/selected."""
        self.known_inputs = list(names)
        for row in self.rows:
            row["name"].configure(values=list(self.known_inputs))

    def load(self, inputs: Dict[str, str]) -> None:
        while self.rows:  # remove_row() takes each row out of self.rows
            self.remove_row(self.rows[-1])
        for name, value in inputs.items():
            self.add_row(name, value)

    def to_dict(self) -> Dict[str, str]:
        return inputs_to_dict((row["name"].get(), row["value"].get()) for row in self.rows)


class ExternalWorkflowsEditor(InputsEditor):
    """Editable list of `parameters.externalWorkflows` (`module -> child .wfd`,
    rendered as `-extwfd<module> "<path>"`): which child workflow each
    External Workflow module of the .wfd loads. Same row layout as Inputs;
    the name dropdown is filled with the workflow's `-extwfd` modules by
    "Read from .wfd" (`set_known_inputs`). vcs paths get the ICM branch /
    approval state added at Generate (runner._located_external_workflows)."""

    ADD_TEXT = "+ Add external workflow"
    ADD_WIDTH = 190
    VALUE_PLACEHOLDER = "vcs://Work/.../Child.wfd"


class ParamInputsEditor(ctk.CTkFrame):
    """Editable list of `parameters.paramInputs`
    (`{moduleName, command, value}`, rendered as `-<command><moduleName> "<value>"`).

    moduleName and command are editable dropdowns, filled by the window's
    "Read from .wfd" bar (via `set_known_params`).

    - The command dropdown only lists the commands of the row's moduleName
      (all commands while moduleName is empty or not a module from the .wfd).
    - Picking a command fills an empty moduleName automatically when that
      command exists in exactly one ParamInput module.
    """

    def __init__(self, master: Any, resolve_value: Optional[Callable[[str], str]] = None) -> None:
        super().__init__(master, fg_color="transparent")
        self.rows: List[Dict[str, Any]] = []
        # Resolves ${...} in a value against the current form, so the "..."
        # picker can open where e.g. ${path.input} currently points.
        self._resolve_value = resolve_value or (lambda value: value)
        self.known_modules: List[str] = []
        self.known_commands: List[str] = []
        self._modules_by_command: Dict[str, List[str]] = {}
        self._commands_by_module: Dict[str, List[str]] = {}
        self.rows_frame = ctk.CTkFrame(self, fg_color="transparent", height=1)
        # height=1: CTkFrame defaults to a 200px minimum size (see its
        # __init__ signature) that only shrinks once *some* real child has
        # been packed into it - so a rows_frame that starts out (or ends up)
        # with zero rows would otherwise leave a large dead gap between the
        # section title and the "+ Add ..." button below it. pack_propagate
        # stays on, so this baseline is ignored the moment any real row is
        # added - it only matters for the empty state.
        self.rows_frame.pack(fill="x", expand=True)
        ctk.CTkButton(self, text="+ Add param input", width=140, command=self.add_row).pack(anchor="w", pady=(6, 0))

    def add_row(self, module_name: str = "", command: str = "", value: str = "") -> None:
        row_frame = ctk.CTkFrame(self.rows_frame, fg_color="transparent")
        row_frame.pack(fill="x", pady=2)
        row: Dict[str, Any] = {"frame": row_frame}
        # ✕ then "..." packed first on the right - see InputsEditor.add_row -
        # so both keep their full width and the value entry takes the rest.
        _remove_button(row_frame, lambda: self.remove_row(row)).pack(side="right", padx=(6, 0))
        browse_btn = ctk.CTkButton(row_frame, text="...", width=28)  # wired to the value entry below
        browse_btn.pack(side="right", padx=(4, 0))
        module_entry = SearchableComboBox(
            row_frame, width=120, values=list(self.known_modules),
            command=lambda _chosen: self._refresh_row_commands(row),
        )
        module_entry.set(module_name)
        module_entry.pack(side="left", padx=(0, 6))
        attach_entry_context_menu(module_entry)
        # Typing a module name (instead of picking it) must re-filter too.
        module_entry._entry.bind("<KeyRelease>", lambda _e: self._refresh_row_commands(row), add="+")
        module_entry._entry.bind("<FocusOut>", lambda _e: self._refresh_row_commands(row), add="+")
        command_entry = SearchableComboBox(
            row_frame, width=130, values=self.commands_for(module_name),
            command=lambda chosen: self._on_command_chosen(row, chosen),
        )
        command_entry.set(command)
        command_entry.pack(side="left", padx=(0, 6))
        attach_entry_context_menu(command_entry)
        value_entry = ctk.CTkEntry(row_frame, width=120, placeholder_text="value")
        value_entry.insert(0, value)
        value_entry.pack(side="left", fill="x", expand=True)
        attach_entry_context_menu(value_entry)
        attach_value_picker(browse_btn, value_entry, self._resolve_value)
        row.update({"module": module_entry, "command": command_entry, "value": value_entry, "browse": browse_btn})
        self.rows.append(row)

    def commands_for(self, module: str) -> List[str]:
        """Commands offered for a row whose moduleName is `module`: that
        module's own commands, or every known command when `module` is empty
        or not one of the workflow's ParamInput modules."""
        return list(self._commands_by_module.get(module.strip(), self.known_commands))

    def _refresh_row_commands(self, row: Dict[str, Any]) -> None:
        row["command"].configure(values=self.commands_for(row["module"].get()))

    def _on_command_chosen(self, row: Dict[str, Any], command: str) -> None:
        modules = self._modules_by_command.get(command, [])
        if len(modules) == 1 and not row["module"].get().strip():
            row["module"].set(modules[0])
            self._refresh_row_commands(row)

    def set_known_params(self, params: List[Tuple[str, str]]) -> None:
        """`params` = (command, moduleName) pairs read from the workflow. Fills
        every row's dropdowns without changing what is already typed/selected."""
        self._modules_by_command = {}
        self._commands_by_module = {}
        for command, module in params:
            modules = self._modules_by_command.setdefault(command, [])
            if module not in modules:
                modules.append(module)
            commands = self._commands_by_module.setdefault(module, [])
            if command not in commands:
                commands.append(command)
        self.known_commands = list(self._modules_by_command)
        self.known_modules = list(self._commands_by_module)
        for row in self.rows:
            row["module"].configure(values=list(self.known_modules))
            self._refresh_row_commands(row)

    def remove_row(self, row: Dict[str, Any]) -> None:
        row["frame"].destroy()
        self.rows.remove(row)
        if not self.rows:
            # Tk's pack geometry manager does not shrink a frame back down
            # on its own once the last real child inside it is destroyed -
            # it stays "stuck" at whatever height the removed row(s) needed,
            # leaving a dead gap between the section title and the "+ Add
            # ..." button below. Explicitly resetting it once the list is
            # empty again is what actually closes that gap.
            self.rows_frame.configure(height=1)

    def load(self, param_inputs: List[Dict[str, Any]]) -> None:
        while self.rows:  # remove_row() takes each row out of self.rows
            self.remove_row(self.rows[-1])
        for item in param_inputs:
            self.add_row(item.get("moduleName", ""), item.get("command", ""), item.get("value", ""))

    def to_list(self) -> List[Dict[str, str]]:
        result = []
        for row in self.rows:
            module_name = row["module"].get().strip()
            if module_name:
                result.append(
                    {
                        "moduleName": module_name,
                        "command": row["command"].get().strip(),
                        "value": row["value"].get().strip(),
                    }
                )
        return result


class OutputsEditor(ctk.CTkFrame):
    """Editable list of `parameters.outputs`
    (`{moduleName, fileType, config, filename}`) - one row per output to generate.

    moduleName is an editable dropdown: type any name, or pick one of the
    outputs read from the .wfd by the window's "Read from .wfd" bar (via
    `set_known_outputs`).

    The File type dropdown only offers types that fit the output's kind
    from the .wfd: an "Output" gets PDF/PS2/PS3/TNO/AFP (-e), a "Data
    Output" gets JSON/XLSX/CSV/TSD/FLAT/NULL. A name whose kind is unknown
    (not read yet / typed by hand) gets every type.
    """

    def __init__(
        self,
        master: Any,
        get_job_config_dir: Optional[Callable[[], str]] = None,
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.rows: List[Dict[str, Any]] = []
        # Returns the *resolved* path.jobConfig folder from the current form;
        # the config "..." picker opens there and writes ${path.jobConfig}/...
        self._get_job_config_dir = get_job_config_dir or (lambda: "")
        self.known_outputs: List[str] = []
        self.known_output_kinds: Dict[str, str] = {}  # moduleName -> "Output" / "Data Output"
        self.rows_frame = ctk.CTkFrame(self, fg_color="transparent", height=1)
        # height=1: CTkFrame defaults to a 200px minimum size (see its
        # __init__ signature) that only shrinks once *some* real child has
        # been packed into it - so a rows_frame that starts out (or ends up)
        # with zero rows would otherwise leave a large dead gap between the
        # section title and the "+ Add ..." button below it. pack_propagate
        # stays on, so this baseline is ignored the moment any real row is
        # added - it only matters for the empty state.
        self.rows_frame.pack(fill="x", expand=True)
        ctk.CTkButton(self, text="+ Add output", width=120, command=self.add_row).pack(anchor="w", pady=(6, 0))

    def add_row(
        self,
        module_name: str = "",
        file_type: Optional[str] = None,
        config: str = "",
        filename: str = "",
        data_codec: Optional[str] = None,
    ) -> None:
        # NOTE on layout: this row is split into two stacked lines inside
        # `row_frame` instead of one long line of 4 fields + a combobox + 3
        # buttons. Packed all on one line, the buttons come last and the
        # Configuration panel only scrolls vertically (never horizontally) -
        # once the combined width of everything before them exceeds the
        # panel's actual width, the buttons are pushed past its right edge
        # and are simply never drawn, no matter which `side` they're packed
        # to (there just isn't room left for them once the earlier fields
        # alone already fill the panel). That's exactly why ▼/✕ went
        # missing. Splitting moduleName/fileType/buttons onto their own
        # (much narrower) top line guarantees the buttons always have room,
        # regardless of the config path length or the window's width.
        row_frame = ctk.CTkFrame(self.rows_frame, fg_color="transparent")
        row_frame.pack(fill="x", pady=(2, 8))

        top_line = ctk.CTkFrame(row_frame, fg_color="transparent")
        top_line.pack(fill="x")

        row: Dict[str, Any] = {}  # populated below; button commands close over this same dict

        # Editable dropdown: free typing still works; the list is filled by
        # "Read from .wfd" (set_known_outputs). Picking a name re-filters the
        # File type choices to that output's kind.
        module_entry = SearchableComboBox(
            top_line, width=135, values=list(self.known_outputs),
            command=lambda _name: self._refresh_file_types(row, reset_invalid=True),
        )
        module_entry.set(module_name)
        module_entry.pack(side="left", padx=(0, 6))
        attach_entry_context_menu(module_entry)
        # Typed by hand: re-filter when leaving the field (value kept as is).
        module_entry.bind("<FocusOut>", lambda _e: self._refresh_file_types(row), add="+")
        file_type_box = SearchableComboBox(
            top_line, width=165, values=FILE_TYPE_CHOICES, state="readonly",
            command=lambda _type: self._refresh_codec(row),
        )
        file_type_box.set(file_type or NO_FILE_TYPE)
        file_type_box.pack(side="left", padx=(0, 6))
        # -datacodec: shown right of File type only while a Data Output type is
        # chosen (see _refresh_codec); the value is kept while hidden.
        codec_box = SearchableComboBox(top_line, width=150, values=CODEC_CHOICES, state="readonly")
        codec_box.set(data_codec or NO_CODEC)

        remove_btn = ctk.CTkButton(
            top_line, text="✕", width=28, fg_color="#c0392b", hover_color="#922b21",
            command=lambda: self.remove_row(row),
        )
        remove_btn.pack(side="right", padx=(6, 0))
        down_btn = ctk.CTkButton(
            top_line, text="▼", width=26, fg_color="#8e8e8e", hover_color="#6e6e6e",
            command=lambda: self.move_row(row, 1),
        )
        down_btn.pack(side="right", padx=(2, 0))
        up_btn = ctk.CTkButton(
            top_line, text="▲", width=26, fg_color="#8e8e8e", hover_color="#6e6e6e",
            command=lambda: self.move_row(row, -1),
        )
        up_btn.pack(side="right")

        bottom_line = ctk.CTkFrame(row_frame, fg_color="transparent")
        bottom_line.pack(fill="x", pady=(4, 0))

        config_entry = ctk.CTkEntry(bottom_line, placeholder_text="config (.job path)")
        config_entry.insert(0, config)
        config_entry.pack(side="left", padx=(0, 4), fill="x", expand=True)
        attach_entry_context_menu(config_entry)
        ctk.CTkButton(
            bottom_line, text="...", width=28, command=lambda: self._browse_job_config(config_entry)
        ).pack(side="left", padx=(0, 6))
        filename_entry = ctk.CTkEntry(bottom_line, width=150, placeholder_text="filename (optional)")
        filename_entry.insert(0, filename or "")
        filename_entry.pack(side="left")
        attach_entry_context_menu(filename_entry)

        row.update(
            {
                "frame": row_frame,
                "module": module_entry,
                "file_type": file_type_box,
                "codec": codec_box,
                "config": config_entry,
                "filename": filename_entry,
            }
        )
        self._refresh_file_types(row)
        self.rows.append(row)

    def file_type_choices_for(self, module_name: str) -> List[str]:
        """File type dropdown values for an output named `module_name`."""
        return [NO_FILE_TYPE] + file_types_for_output_kind(self.known_output_kinds.get(module_name.strip()))

    def _refresh_file_types(self, row: Dict[str, Any], reset_invalid: bool = False) -> None:
        """Limits the row's File type dropdown to its output's kind. With
        `reset_invalid` (a name just picked from the dropdown), a type that
        doesn't fit is cleared to (none); otherwise it is left as is - Save
        never silently changes a value - and reported by `file_type_mismatches`."""
        choices = self.file_type_choices_for(row["module"].get())
        row["file_type"].configure(values=choices)
        if reset_invalid and row["file_type"].get() not in choices:
            row["file_type"].set(NO_FILE_TYPE)
        self._refresh_codec(row)

    @staticmethod
    def _refresh_codec(row: Dict[str, Any]) -> None:
        """Shows the Codec dropdown right of File type for a Data Output type only."""
        codec = row["codec"]
        if is_data_output_type(row["file_type"].get().strip()):
            if not codec.winfo_ismapped():
                codec.pack(side="left", padx=(0, 6), after=row["file_type"])
        else:
            codec.pack_forget()

    def file_type_mismatches(self) -> List[str]:
        """"<moduleName>: <type> is not a <kind> type" for rows whose File
        type doesn't fit the kind read from the .wfd (shown as a log warning)."""
        problems: List[str] = []
        for row in self.rows:
            name = row["module"].get().strip()
            kind = self.known_output_kinds.get(name)
            file_type = row["file_type"].get().strip()
            if kind and file_type and file_type != NO_FILE_TYPE and file_type not in self.file_type_choices_for(name):
                problems.append(f"{name}: {file_type} is not a {kind} type")
        return problems

    def _browse_job_config(self, config_entry: ctk.CTkEntry) -> None:
        """"..." next to a row's config: pick a *.job file, starting in
        path.jobConfig. A file inside it is written as ${path.jobConfig}/name.job."""
        base_dir = self._get_job_config_dir().strip()
        chosen = filedialog.askopenfilename(
            title="Select .job config",
            initialdir=base_dir if base_dir and Path(base_dir).is_dir() else None,
            filetypes=[("Inspire job config (*.job)", "*.job")],
        )
        if chosen:
            config_entry.delete(0, "end")
            config_entry.insert(0, to_placeholder_path(chosen, base_dir))

    def set_known_outputs(self, names: List[str], kinds: Optional[Dict[str, str]] = None) -> None:
        """Fills every row's moduleName dropdown (and rows added later) with
        `names`, and remembers each output's kind (`kinds`: name -> "Output" /
        "Data Output") to filter the File type choices. Never changes what is
        already typed/selected in a row."""
        self.known_outputs = list(names)
        self.known_output_kinds = dict(kinds or {})
        for row in self.rows:
            row["module"].configure(values=list(self.known_outputs))
            self._refresh_file_types(row)

    def move_row(self, row: Dict[str, Any], direction: int) -> None:
        """Swaps `row` with its neighbor: direction=-1 moves it up (toward the
        top of the list, i.e. earlier in generation order), +1 moves it down.
        No-ops silently at the top/bottom edge.

        Re-packs every row frame afterwards so the on-screen order always
        matches `self.rows` - which is exactly the order `to_list()` (and so
        Save Config / config.yaml's `parameters.outputs`) writes out, with no
        change needed to the Save Config button itself.
        """
        index = self.rows.index(row)
        new_index = index + direction
        if new_index < 0 or new_index >= len(self.rows):
            return
        self.rows[index], self.rows[new_index] = self.rows[new_index], self.rows[index]
        self._repack()

    def _repack(self) -> None:
        for row in self.rows:
            row["frame"].pack_forget()
        for row in self.rows:
            row["frame"].pack(fill="x", pady=2)

    def remove_row(self, row: Dict[str, Any]) -> None:
        row["frame"].destroy()
        self.rows.remove(row)
        if not self.rows:
            # Tk's pack geometry manager does not shrink a frame back down
            # on its own once the last real child inside it is destroyed -
            # it stays "stuck" at whatever height the removed row(s) needed,
            # leaving a dead gap between the section title and the "+ Add
            # ..." button below. Explicitly resetting it once the list is
            # empty again is what actually closes that gap.
            self.rows_frame.configure(height=1)

    def load(self, outputs: List[Dict[str, Any]]) -> None:
        while self.rows:  # remove_row() takes each row out of self.rows
            self.remove_row(self.rows[-1])
        for item in outputs:
            self.add_row(
                item.get("moduleName", ""), item.get("fileType"), item.get("config", ""), item.get("filename"),
                item.get("dataCodec"),
            )

    def to_list(self) -> List[Dict[str, Any]]:
        entries = (
            output_to_dict(
                row["module"].get(), row["file_type"].get(), row["config"].get(), row["filename"].get(), row["codec"].get()
            )
            for row in self.rows
        )
        return [entry for entry in entries if entry is not None]  # codec kept while hidden


class ExternalToolsEditor(ctk.CTkFrame):
    """Editable list of `externalTools` (`{path, arguments}`) - arbitrary
    external programs (a plain .exe, or `cmd.exe`/`powershell.exe` with their
    own arguments) run once InspireCLI's own generation is finished. A
    completely separate, unrelated process from `parameters.outputs` above -
    see `runner._run_external_tools` for how/when these actually run.

    Mirrors `OutputsEditor`'s add/remove/move-up/move-down row structure
    exactly (same reasoning: two stacked lines per row, buttons on the
    narrower top line, so they never get pushed off the right edge of the
    Configuration panel - see the NOTE in `OutputsEditor.add_row`).
    """

    def __init__(self, master: Any) -> None:
        super().__init__(master, fg_color="transparent")
        self.rows: List[Dict[str, Any]] = []
        self.rows_frame = ctk.CTkFrame(self, fg_color="transparent", height=1)
        # height=1: CTkFrame defaults to a 200px minimum size (see its
        # __init__ signature) that only shrinks once *some* real child has
        # been packed into it - so a rows_frame that starts out (or ends up)
        # with zero rows would otherwise leave a large dead gap between the
        # section title and the "+ Add ..." button below it. pack_propagate
        # stays on, so this baseline is ignored the moment any real row is
        # added - it only matters for the empty state.
        self.rows_frame.pack(fill="x", expand=True)
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(anchor="w", pady=(6, 0))
        ctk.CTkButton(buttons, text="+ Add tool", width=120, command=self.add_row).pack(side="left")
        ctk.CTkButton(buttons, text=PASTE_COMMAND_TEXT, width=130, command=self.paste_command).pack(
            side="left", padx=(6, 0)
        )

    def paste_command(self) -> None:
        """Adds a row from a PowerShell / cmd command on the clipboard
        (`ui_core.command_line`)."""
        try:
            text = self.clipboard_get()
        except tk.TclError:  # empty clipboard, or not text
            text = ""
        try:
            pasted = parse_pasted_command(text)
        except PasteCommandError as e:
            messagebox.showwarning(PASTE_COMMAND_TITLE, str(e), parent=self)
            return
        self.add_row(pasted.path, pasted.arguments)
        if pasted.warnings:
            messagebox.showwarning(PASTE_COMMAND_TITLE, "\n\n".join(pasted.warnings), parent=self)

    def add_row(self, path: str = "", arguments: str = "", timeout_seconds: Optional[float] = None) -> None:
        row_frame = ctk.CTkFrame(self.rows_frame, fg_color="transparent")
        row_frame.pack(fill="x", pady=(2, 8))

        top_line = ctk.CTkFrame(row_frame, fg_color="transparent")
        top_line.pack(fill="x")

        path_entry = ctk.CTkEntry(top_line, placeholder_text="Path to .exe / cmd.exe / powershell.exe")
        path_entry.insert(0, path)
        path_entry.pack(side="left", padx=(0, 6), fill="x", expand=True)
        attach_entry_context_menu(path_entry)

        row: Dict[str, Any] = {}  # populated below; button commands close over this same dict

        def browse() -> None:
            current = path_entry.get().strip()
            initialdir = None
            if current:
                existing = Path(current).parent
                if existing.is_dir():
                    initialdir = str(existing)
            chosen = filedialog.askopenfilename(
                title="Select program",
                initialdir=initialdir,
                filetypes=[("Programs", "*.exe;*.bat;*.cmd"), ALL_FILES],
            )
            if chosen:
                path_entry.delete(0, "end")
                path_entry.insert(0, chosen)

        ctk.CTkButton(top_line, text="...", width=36, command=browse).pack(side="left", padx=(0, 6))

        remove_btn = ctk.CTkButton(
            top_line, text="✕", width=28, fg_color="#c0392b", hover_color="#922b21",
            command=lambda: self.remove_row(row),
        )
        remove_btn.pack(side="right", padx=(6, 0))
        down_btn = ctk.CTkButton(
            top_line, text="▼", width=26, fg_color="#8e8e8e", hover_color="#6e6e6e",
            command=lambda: self.move_row(row, 1),
        )
        down_btn.pack(side="right", padx=(2, 0))
        up_btn = ctk.CTkButton(
            top_line, text="▲", width=26, fg_color="#8e8e8e", hover_color="#6e6e6e",
            command=lambda: self.move_row(row, -1),
        )
        up_btn.pack(side="right")

        bottom_line = ctk.CTkFrame(row_frame, fg_color="transparent")
        bottom_line.pack(fill="x", pady=(4, 0))

        arguments_entry = ctk.CTkEntry(bottom_line, placeholder_text="arguments (e.g. -flag value)")
        arguments_entry.insert(0, arguments or "")
        arguments_entry.pack(side="left", padx=(0, 6), fill="x", expand=True)
        attach_entry_context_menu(arguments_entry)

        # Optional per-tool safety net (see external_tools.run_external_tool's
        # docstring) - blank means "unlimited", exactly the old behaviour, so
        # this never needs filling in unless a specific tool is known to hang
        # or run unpredictably long.
        timeout_entry = ctk.CTkEntry(bottom_line, width=110, placeholder_text="timeout (sec)")
        if timeout_seconds is not None:
            timeout_entry.insert(0, format_timeout_for_display(timeout_seconds))
        timeout_entry.pack(side="left")
        attach_entry_context_menu(timeout_entry)

        row.update(
            {"frame": row_frame, "path": path_entry, "arguments": arguments_entry, "timeout": timeout_entry}
        )
        self.rows.append(row)

    def move_row(self, row: Dict[str, Any], direction: int) -> None:
        """Same semantics as `OutputsEditor.move_row` - swaps `row` with its
        neighbor and re-packs so on-screen order always matches `self.rows`,
        i.e. the order `to_list()` writes to config.yaml's `externalTools`
        (and so the order they'll actually run in).
        """
        index = self.rows.index(row)
        new_index = index + direction
        if new_index < 0 or new_index >= len(self.rows):
            return
        self.rows[index], self.rows[new_index] = self.rows[new_index], self.rows[index]
        self._repack()

    def _repack(self) -> None:
        for row in self.rows:
            row["frame"].pack_forget()
        for row in self.rows:
            row["frame"].pack(fill="x", pady=2)

    def remove_row(self, row: Dict[str, Any]) -> None:
        row["frame"].destroy()
        self.rows.remove(row)
        if not self.rows:
            # Tk's pack geometry manager does not shrink a frame back down
            # on its own once the last real child inside it is destroyed -
            # it stays "stuck" at whatever height the removed row(s) needed,
            # leaving a dead gap between the section title and the "+ Add
            # ..." button below. Explicitly resetting it once the list is
            # empty again is what actually closes that gap.
            self.rows_frame.configure(height=1)

    def load(self, tools: List[Dict[str, Any]]) -> None:
        while self.rows:  # remove_row() takes each row out of self.rows
            self.remove_row(self.rows[-1])
        for item in tools:
            self.add_row(item.get("path", ""), item.get("arguments", ""), item.get("timeoutSeconds"))

    def to_list(self) -> List[Dict[str, Any]]:
        entries = (
            external_tool_to_dict(row["path"].get(), row["arguments"].get(), row["timeout"].get()) for row in self.rows
        )
        return [entry for entry in entries if entry is not None]


# Status text colours for the Formatters "Test" result.
FORMATTER_STATUS_COLORS = {"ok": "#2e7d32", "warn": "#1565c0", "error": "#b71c1c", "busy": "#666666"}


class FormattersEditor(ctk.CTkFrame):
    """Editable list of `formatters[]` - the Inspire Production Server
    instances the InspirePSCLI engine sends jobs to. Each row: Use, name,
    host, port / HTTP port / max threads, a Test button (calls `on_test`
    with the row's YAML entry and a `set_status(text, kind)` callback, kind
    being a FORMATTER_STATUS_COLORS key) and remove."""

    def __init__(
        self, master: Any, on_test: Optional[Callable[[Dict[str, Any], Callable[[str, str], None]], None]] = None
    ) -> None:
        super().__init__(master, fg_color="transparent")
        self.on_test = on_test
        self.rows: List[Dict[str, Any]] = []
        self.rows_frame = ctk.CTkFrame(self, fg_color="transparent", height=1)
        self.rows_frame.pack(fill="x", expand=True)
        ctk.CTkButton(self, text="+ Add formatter", width=140, command=self.add_row).pack(anchor="w", pady=(6, 0))

    def add_row(self, item: Optional[Dict[str, Any]] = None) -> None:
        item = item or {}
        row_frame = ctk.CTkFrame(self.rows_frame, fg_color="transparent")
        row_frame.pack(fill="x", pady=(2, 8))
        row: Dict[str, Any] = {"frame": row_frame}

        top = ctk.CTkFrame(row_frame, fg_color="transparent")
        top.pack(fill="x")
        use_box = ctk.CTkCheckBox(top, text="Use", width=60)
        if item.get("enabled", True) is not False:
            use_box.select()
        use_box.pack(side="left", padx=(0, 6))
        name_entry = self._entry(top, item.get("name", ""), "name (e.g. IPS-DEV-01)", width=150)
        name_entry.pack(side="left", padx=(0, 6))
        host_entry = self._entry(top, item.get("host", ""), "host / IP")
        host_entry.pack(side="left", padx=(0, 6), fill="x", expand=True)
        ctk.CTkButton(
            top, text="✕", width=28, fg_color="#c0392b", hover_color="#922b21", command=lambda: self.remove_row(row)
        ).pack(side="right", padx=(6, 0))
        ctk.CTkButton(top, text="Test", width=52, command=lambda: self.test_row(row)).pack(side="right")

        bottom = ctk.CTkFrame(row_frame, fg_color="transparent")
        bottom.pack(fill="x", pady=(4, 0))
        # Small captions: the placeholders vanish once a value is typed.
        ctk.CTkLabel(bottom, text="Port").pack(side="left", padx=(0, 4))
        port_entry = self._entry(bottom, item.get("port", ""), "30354", width=64)
        port_entry.pack(side="left", padx=(0, 8))
        ctk.CTkLabel(bottom, text="HTTP").pack(side="left", padx=(0, 4))
        http_entry = self._entry(bottom, item.get("httpPort", ""), "8080", width=56)
        http_entry.pack(side="left", padx=(0, 8))
        ctk.CTkLabel(bottom, text="Threads").pack(side="left", padx=(0, 4))
        threads_entry = self._entry(bottom, item.get("maxThreads", ""), "4", width=36)
        threads_entry.pack(side="left", padx=(0, 8))
        status_label = ctk.CTkLabel(bottom, text="", anchor="w")
        status_label.pack(side="left", fill="x", expand=True)

        row.update({
            "enabled": use_box, "name": name_entry, "host": host_entry, "port": port_entry,
            "httpPort": http_entry, "maxThreads": threads_entry, "status": status_label,
        })
        self.rows.append(row)

    @staticmethod
    def _entry(parent: Any, value: Any, placeholder: str, width: int = 140) -> ctk.CTkEntry:
        entry = ctk.CTkEntry(parent, width=width, placeholder_text=placeholder)
        if value not in (None, ""):
            entry.insert(0, str(value))
        attach_entry_context_menu(entry)
        return entry

    @staticmethod
    def _row_values(row: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "enabled": bool(row["enabled"].get()),
            **{key: row[key].get() for key in ("name", "host", "port", "httpPort", "maxThreads")},
        }

    def test_row(self, row: Dict[str, Any]) -> None:
        def set_status(text: str, kind: str) -> None:
            if row in self.rows:  # the row may have been removed while the check ran
                row["status"].configure(text=text, text_color=FORMATTER_STATUS_COLORS.get(kind, "#333333"))

        entry = formatter_row_to_dict(self._row_values(row))
        if entry is None:
            set_status("Enter a host first", "error")
            return
        if self.on_test is not None:
            set_status("Checking…", "busy")
            self.on_test(entry, set_status)

    def remove_row(self, row: Dict[str, Any]) -> None:
        row["frame"].destroy()
        self.rows.remove(row)
        if not self.rows:
            self.rows_frame.configure(height=1)  # see ExternalToolsEditor.remove_row

    def load(self, formatters: List[Dict[str, Any]]) -> None:
        while self.rows:  # remove_row() takes each row out of self.rows
            self.remove_row(self.rows[-1])
        for item in formatters:
            self.add_row(item)

    def to_list(self) -> List[Dict[str, Any]]:
        result = []
        for row in self.rows:
            entry = formatter_row_to_dict(self._row_values(row))
            if entry is not None:
                result.append(entry)
        return result
