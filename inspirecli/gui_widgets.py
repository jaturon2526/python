"""Reusable CustomTkinter building blocks for the desktop GUI (`gui.py`):
form-row helpers (label + entry / checkbox / entry + browse button),
right-click Cut/Copy/Paste menus, and `CollapsibleSection`.

Split out of gui.py (no behaviour change) so the main window module only
contains window/layout/state logic.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, List, Optional

import customtkinter as ctk
import tkinter as tk
from tkinter import filedialog, messagebox

from .ui_core.display import LOG_SCROLL_TO_END


# Log panel: the colour tag Tk uses for log_highlights() spans.
HIGHLIGHT_TAG = "HIGHLIGHT"
LOG_BATCH_LINES = 400  # lines written per 150 ms tick - the rest wait for the next one


def excess_log_lines(end_index: str, max_lines: int) -> int:
    """How many lines to drop from the top of a Text widget so it keeps
    `max_lines`. `end_index` = its index("end-1c"): the text always ends
    with a newline, so that line is the empty one after the last line."""
    lines = int(end_index.split(".")[0]) - 1
    return max(lines - max_lines, 0)


# File-dialog filters shared by the pickers.
ALL_FILES = ("All files", "*.*")
YAML_FILES = ("YAML config", "*.yaml *.yml")

LABEL_WIDTH = 130
ENTRY_WIDTH = 380


def attach_entry_context_menu(entry: ctk.CTkEntry) -> None:
    """Adds a right-click context menu (Cut / Copy / Paste / Select All) to a
    CTkEntry. Neither Tkinter's plain Entry nor CustomTkinter's CTkEntry wire
    one of these up on their own - unlike a native Windows edit box, right-
    clicking does nothing at all without this.

    Every entry field on this screen is built through this module (either via
    `entry_row`/`browse_entry_row`, or created inline in the row-list
    editors below), so calling this once per entry, right after creating it,
    covers every text box in the app.
    """
    real_entry = entry._entry  # the plain tkinter.Entry CTkEntry draws text into

    menu = tk.Menu(real_entry, tearoff=0)
    menu.add_command(label="Cut", command=lambda: real_entry.event_generate("<<Cut>>"))
    menu.add_command(label="Copy", command=lambda: real_entry.event_generate("<<Copy>>"))
    menu.add_command(label="Paste", command=lambda: real_entry.event_generate("<<Paste>>"))
    menu.add_separator()
    menu.add_command(label="Select All", command=lambda: real_entry.select_range(0, "end"))

    def show_menu(event: Any) -> None:
        real_entry.focus_set()
        menu.tk_popup(event.x_root, event.y_root)

    real_entry.bind("<Button-3>", show_menu)


def attach_textbox_context_menu(textbox: ctk.CTkTextbox) -> None:
    """Same idea as `attach_entry_context_menu`, for the read-only log box -
    Copy and Select All (it's `state="disabled"`, so there's nothing to Cut
    or Paste into), and Scroll to end: back to the last line, so the log
    follows new lines again.
    """
    real_text = textbox._textbox  # the plain tkinter.Text widget underneath

    menu = tk.Menu(real_text, tearoff=0)
    menu.add_command(label="Copy", command=lambda: real_text.event_generate("<<Copy>>"))
    menu.add_command(label="Select All", command=lambda: real_text.tag_add("sel", "1.0", "end"))
    menu.add_separator()
    menu.add_command(label=LOG_SCROLL_TO_END, command=lambda: scroll_text_to_end(real_text))

    def show_menu(event: Any) -> None:
        menu.tk_popup(event.x_root, event.y_root)

    real_text.bind("<Button-3>", show_menu)


def scroll_text_to_end(text: Any) -> None:
    """Shows the last line of a Text widget; the log panel follows new lines
    again from there (it follows while the view is at the end)."""
    text.see("end")
    text.yview_moveto(1.0)


def entry_row(
    parent: Any, row: int, label: str, show: Optional[str] = None, placeholder: str = ""
) -> ctk.CTkEntry:
    ctk.CTkLabel(parent, text=label, width=LABEL_WIDTH, anchor="w").grid(
        row=row, column=0, sticky="w", padx=(10, 5), pady=4
    )
    # placeholder_text must be given here - configure() later never shows it.
    entry = ctk.CTkEntry(parent, width=ENTRY_WIDTH, show=show or "", placeholder_text=placeholder or None)
    entry.grid(row=row, column=1, sticky="ew", padx=(0, 10), pady=4)
    attach_entry_context_menu(entry)
    return entry


def checkbox_row(parent: Any, row: int, label: str) -> ctk.CTkCheckBox:
    """A label + checkbox row - used for `path.readSubFolders` under Input
    dir. `.get()` on the returned checkbox is 1 when checked, 0 when not
    (CTkCheckBox's own default on/off values) - `bool(...)` that in
    `_collect_form`.
    """
    ctk.CTkLabel(parent, text=label, width=LABEL_WIDTH, anchor="w").grid(
        row=row, column=0, sticky="w", padx=(10, 5), pady=4
    )
    checkbox = ctk.CTkCheckBox(parent, text="")
    checkbox.grid(row=row, column=1, sticky="w", padx=(0, 10), pady=4)
    return checkbox


def browse_entry_row(
    parent: Any,
    row: int,
    label: str,
    kind: str,
    filetypes: Optional[List[tuple]] = None,
    validate: Optional[Callable[[str], str]] = None,
) -> ctk.CTkEntry:
    """Same as `entry_row`, but adds a small "..." button next to the entry -
    the usual Windows convention for a path field - that opens a native
    folder/file picker and fills the entry with the chosen path, instead of
    the user having to type the full path by hand.

    `kind` is one of:
      - "dir"       - folder picker (`askdirectory`)
      - "open_file" - file picker for a file that must already exist
      - "save_file" - file picker that also accepts a not-yet-existing name
                       (for `settings.commandLine`, which the app writes to)

    `validate(chosen_path)` returns "" to accept a picked path, or a message:
    then a warning is shown and the entry keeps its previous value.
    """
    ctk.CTkLabel(parent, text=label, width=LABEL_WIDTH, anchor="w").grid(
        row=row, column=0, sticky="w", padx=(10, 5), pady=4
    )

    # NOTE: the entry and the "..." button are gridded directly into `parent`
    # (columns 1 and 2) rather than into an intermediate wrapper CTkFrame.
    # An earlier version wrapped them in a `ctk.CTkFrame(parent,
    # fg_color="transparent")` so the button could sit right next to the
    # entry - but CustomTkinter's rounded-corner widgets (CTkButton included)
    # auto-detect their background color by walking up the parent chain, and
    # nesting a canvas-based button inside an extra "transparent" frame (often
    # itself inside a CTkScrollableFrame's inner frame) confuses that
    # detection: the button's rounded fg_color fill never gets drawn and only
    # a thin, empty-looking outline shows up - exactly what happened here.
    # Every other field on this screen grids straight into `parent` and
    # renders fine, so the button does too now.
    entry = ctk.CTkEntry(parent)
    entry.grid(row=row, column=1, sticky="ew", padx=(0, 5), pady=4)
    attach_entry_context_menu(entry)

    def browse() -> None:
        chosen = _ask_path(kind, f"Select {label}", _initial_dir(entry.get().strip()), filetypes or [ALL_FILES])
        if not chosen:
            return
        problem = validate(chosen) if validate else ""
        if problem:
            messagebox.showwarning(f"Select {label}", f"{problem}\n\nThe path was not changed.")
            return
        entry.delete(0, "end")
        entry.insert(0, chosen)

    ctk.CTkButton(parent, text="...", width=36, command=browse).grid(
        row=row, column=2, sticky="e", padx=(0, 10), pady=4
    )

    return entry



def _initial_dir(current: str) -> Optional[str]:
    """Folder a picker opens in: the entry's folder (or its file's folder)."""
    if not current:
        return None
    existing = Path(current) if Path(current).is_dir() else Path(current).parent
    return str(existing) if existing.is_dir() else None


def _ask_path(kind: str, title: str, initialdir: Optional[str], filetypes: List[tuple]) -> str:
    """The native picker for `kind` ("dir" / "save_file" / "open_file")."""
    if kind == "dir":
        return filedialog.askdirectory(title=title, initialdir=initialdir)
    if kind == "save_file":
        return filedialog.asksaveasfilename(title=title, initialdir=initialdir, filetypes=filetypes)
    return filedialog.askopenfilename(title=title, initialdir=initialdir, filetypes=filetypes)

class CollapsibleSection(ctk.CTkFrame):
    """A section with a clickable header (▼/▶ arrow + title) that shows/hides
    its `.content` frame - used for Settings/Path/ICM/Database so the
    Configuration screen can be collapsed down to just section titles instead
    of always showing every field at once.

    `.content` exposes the same 3-column grid (label / entry / browse-button)
    that `entry_row`/`browse_entry_row` already expect, so building a
    section's fields is exactly like before - just pass `section.content` as
    the `parent` and start each section's own row counter at 0.
    """

    def __init__(
        self,
        parent: Any,
        title: str,
        start_expanded: bool = True,
        key: Optional[str] = None,
        on_toggle: Optional[Any] = None,
    ) -> None:
        super().__init__(parent, fg_color="transparent")
        self.grid_columnconfigure(0, weight=1)

        self._title = title
        self._expanded = start_expanded
        # `key` + `on_toggle` are how the app remembers expand/collapse state
        # across restarts (see InspireCliApp._on_section_toggle /
        # app_state.save_expanded_sections) without this class needing to
        # know anything about app_state itself - a section with no key just
        # behaves exactly as before (nothing to persist, nothing called).
        self._key = key
        self._on_toggle = on_toggle

        self.header_btn = ctk.CTkButton(
            self, text=self._header_text(), anchor="w", fg_color="transparent",
            hover_color="#dcdcdc", text_color="#5b4fdb", font=ctk.CTkFont(size=15, weight="bold"),
            command=self.toggle,
        )
        self.header_btn.grid(row=0, column=0, sticky="ew", pady=(16, 4))

        self.content = ctk.CTkFrame(self, fg_color="transparent")
        self.content.grid_columnconfigure(1, weight=1)
        if start_expanded:
            self.content.grid(row=1, column=0, sticky="ew")

    def _header_text(self) -> str:
        return f"{'▼' if self._expanded else '▶'}  {self._title}"

    def toggle(self) -> None:
        self._expanded = not self._expanded
        if self._expanded:
            self.content.grid(row=1, column=0, sticky="ew")
        else:
            self.content.grid_remove()  # keeps the grid config, unlike grid_forget()
        self.header_btn.configure(text=self._header_text())
        if self._key is not None and self._on_toggle is not None:
            self._on_toggle(self._key, self._expanded)
