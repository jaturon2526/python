"""`SearchableComboBox` - a CTkComboBox whose dropdown can be searched and
scrolled with the mouse wheel.

CTkComboBox's own dropdown is a plain Tk menu: with a long list (a workflow
with dozens of outputs / params) it runs off the screen, can't be scrolled
with the mouse wheel and can't be searched. This subclass keeps everything
else about CTkComboBox (look, free typing in the field, `values=`,
`command=`, `get()/set()`) and only swaps the popup for one with:

- a search box (focused on open): type to filter - case-insensitive, every
  space-separated word must appear, names starting with the text first;
- a list of at most `MAX_VISIBLE_ROWS` rows with a scrollbar and mouse-wheel
  scrolling;
- keyboard: Up/Down/PageUp/PageDown to move, Enter to pick, Esc to close;
  click a row to pick; click anywhere else to close.
"""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk
import tkinter.font
from tkinter import ttk
from typing import Any, Callable, List, Optional, Tuple

import customtkinter as ctk

from .ui_core.display import filter_choices

MAX_VISIBLE_ROWS = 12
MAX_POPUP_WIDTH = 640
POPUP_GAP = 2  # px between the field and the popup

Rect = Tuple[int, int, int, int]  # left, top, right, bottom (screen pixels)


_MONITOR_DEFAULTTONEAREST = 2  # Win32 MonitorFromPoint flag


def monitor_work_area(x: int, y: int) -> Optional[Rect]:
    """Work area (screen minus taskbar) of the monitor that contains the
    point (x, y), in the same virtual-screen pixels as `winfo_rootx/y`.

    Needed for multi-monitor setups: Tk's `winfo_screenwidth/height` only
    describe the *primary* monitor, so clamping a popup to them pulls it
    over to the primary screen when the app sits on another one (or one
    with negative coordinates, left of / above the primary). Windows only
    (Win32 MonitorFromPoint); None elsewhere or if the call fails.
    """
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        class _MonitorInfo(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.MonitorFromPoint.restype = wintypes.HMONITOR
        user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        monitor = user32.MonitorFromPoint(wintypes.POINT(x, y), _MONITOR_DEFAULTTONEAREST)
        info = _MonitorInfo()
        info.cbSize = ctypes.sizeof(_MonitorInfo)
        if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        work = info.rcWork
        return work.left, work.top, work.right, work.bottom
    except (AttributeError, OSError, ValueError):
        return None


def popup_position(field: Rect, width: int, height: int, area: Optional[Rect]) -> Tuple[int, int]:
    """Top-left corner for a `width` x `height` popup under the field
    `field` (left, top, right, bottom), kept inside `area` - the monitor the
    field is on. Opens above the field when there is no room below. With no
    `area` known, it simply goes right under the field."""
    left, top, _right, bottom = field
    x, y = left, bottom + POPUP_GAP
    if area is None:
        return x, y
    a_left, a_top, a_right, a_bottom = area
    if y + height > a_bottom and top - POPUP_GAP - height >= a_top:
        y = top - POPUP_GAP - height
    x = max(a_left, min(x, a_right - width))
    y = max(a_top, min(y, a_bottom - height))
    return x, y


def _search_icon(master: Any, background: str, font: Any) -> tk.Canvas:
    """A magnifier drawn with two canvas shapes. Not the 🔍 emoji: the first
    emoji label makes Windows search the fonts for it (~0.3 s or more), so the
    first dropdown of the session opened late and looked like a missed click."""
    try:
        size = max(12, int(tk.font.Font(font=font).metrics("linespace") * 0.8))
    except (tk.TclError, AttributeError):
        size = 14
    icon = tk.Canvas(master, width=size, height=size, background=background, highlightthickness=0, borderwidth=0)
    r = size * 0.32
    cx = cy = size * 0.42
    width = max(1, round(size / 9))
    icon.create_oval(cx - r, cy - r, cx + r, cy + r, outline="gray45", width=width)
    icon.create_line(cx + r * 0.7, cy + r * 0.7, size - 1, size - 1, fill="gray45", width=width + 1)
    return icon


class SearchableComboBox(ctk.CTkComboBox):
    """Drop-in replacement for `ctk.CTkComboBox` with a searchable,
    scrollable dropdown (see module docstring)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._popup: Optional[_SearchPopup] = None
        super().__init__(*args, **kwargs)
        # Down arrow in the field opens the list, like a native combobox.
        self.bind("<Down>", lambda _e: self._open_dropdown_menu(), add="+")

    def _open_dropdown_menu(self) -> None:  # overrides CTkComboBox's Tk-menu dropdown
        if self._popup is not None and self._popup.winfo_exists():
            self._popup.close()
            return
        values = list(self.cget("values"))
        if not values:
            return
        self._popup = _SearchPopup(self, values, self.get(), self._pick)

    def _pick(self, value: str) -> None:
        self._popup = None
        # CTkComboBox's own handler: writes the value (readonly-safe) and
        # calls `command` - same as choosing from the original menu.
        self._dropdown_callback(value)

    def _popup_closed(self) -> None:
        self._popup = None


class _SearchPopup(tk.Toplevel):
    """Borderless popup under the combobox: search entry + listbox + scrollbar."""

    def __init__(self, combo: SearchableComboBox, values: List[str], current: str, on_pick: Callable[[str], None]):
        super().__init__(combo)
        self.withdraw()
        self.overrideredirect(True)
        # Owned by the main window and kept on top: without an owner, Windows
        # can leave the popup *behind* the main window - seen on the first
        # open after a file dialog (Read from .wfd) gave the focus back.
        self.transient(combo.winfo_toplevel())
        self.attributes("-topmost", True)
        self._combo = combo
        self._values = values
        self._shown: List[str] = []
        self._on_pick = on_pick
        self._closed = False
        self._width: Optional[int] = None  # fixed on first placement, so filtering doesn't make it jump

        theme = ctk.ThemeManager.theme
        color = combo._apply_appearance_mode  # noqa: SLF001 - resolves light/dark theme colours
        bg = color(theme["DropdownMenu"]["fg_color"])
        fg = color(theme["DropdownMenu"]["text_color"])
        accent = color(theme["CTkButton"]["fg_color"])
        border = color(theme["CTkEntry"]["border_color"])
        entry_bg = color(theme["CTkEntry"]["fg_color"])
        font = combo._entry.cget("font")  # noqa: SLF001 - same (DPI-scaled) font as the field

        self.configure(background=border)
        body = tk.Frame(self, background=bg)
        body.pack(fill="both", expand=True, padx=1, pady=1)

        search_row = tk.Frame(body, background=entry_bg)
        search_row.pack(fill="x", padx=4, pady=(4, 2))
        _search_icon(search_row, entry_bg, font).pack(side="left", padx=(4, 0))
        self._query = tk.StringVar()
        self._search = tk.Entry(
            search_row, textvariable=self._query, font=font, relief="flat", background=entry_bg,
            foreground=fg, insertbackground=fg, highlightthickness=0,
        )
        self._search.pack(side="left", fill="x", expand=True, padx=4, pady=3)

        list_row = tk.Frame(body, background=bg)
        list_row.pack(fill="both", expand=True, padx=(4, 0), pady=(0, 4))
        self._list = tk.Listbox(
            list_row, font=font, activestyle="none", exportselection=False, relief="flat",
            highlightthickness=0, borderwidth=0, background=bg, foreground=fg,
            selectbackground=accent, selectforeground="white", height=1,
        )
        # A plain ttk scrollbar, not CTkScrollbar: any CTk widget makes
        # CustomTkinter track this popup's monitor Scale. The popup is built on
        # the primary monitor and then moved under the field, so on a second
        # monitor with another Scale CustomTkinter faded it to 15 % for a
        # rescale - the first dropdown there looked empty / behind the window.
        self._scrollbar = ttk.Scrollbar(list_row, orient="vertical", command=self._list.yview)
        self._list.configure(yscrollcommand=self._scrollbar.set)
        self._list.pack(side="left", fill="both", expand=True)
        self._empty = tk.Label(body, text="No match", font=font, background=bg, foreground="gray50")

        self._query.trace_add("write", lambda *_: self._refilter())
        self._search.bind("<Down>", lambda _e: self._move(1))
        self._search.bind("<Up>", lambda _e: self._move(-1))
        self._search.bind("<Next>", lambda _e: self._move(MAX_VISIBLE_ROWS))
        self._search.bind("<Prior>", lambda _e: self._move(-MAX_VISIBLE_ROWS))
        self._search.bind("<Return>", lambda _e: self._pick_selected())
        self._search.bind("<KP_Enter>", lambda _e: self._pick_selected())
        self.bind("<Escape>", lambda _e: self.close())
        self._list.bind("<Motion>", self._hover)
        self._list.bind("<ButtonRelease-1>", self._click)
        # Bound on the Toplevel = reaches every child (bindtags), and with the
        # grab below, every click/wheel in the app comes here while open.
        # On the list itself too (returning "break"), so the Listbox class's
        # own wheel binding doesn't scroll a second time.
        for widget in (self, self._list):
            widget.bind("<MouseWheel>", self._wheel)
            widget.bind("<Button-4>", lambda _e: self._scroll(-3))
            widget.bind("<Button-5>", lambda _e: self._scroll(3))
        self.bind("<ButtonPress>", self._click_outside, add="+")
        self.bind("<FocusOut>", lambda _e: self.after(50, self._close_if_focus_left))

        self._refilter(select=current)
        self.deiconify()
        self.lift()
        self.update_idletasks()
        self.lift()  # again once mapped - the first lift can come before Windows shows it
        self._search.focus_force()
        # Deferred again: the click that opened this popup is still being
        # handled, and CTk's window-wide <Button-1> binding (CTk 6) would
        # hand the focus back to the combobox right after this returns.
        self.after_idle(self._search.focus_force)
        try:
            self.grab_set()
        except tk.TclError:  # another grab is active (e.g. a modal dialog) - still usable without it
            pass

    # ------------------------------------------------------------ list
    def _refilter(self, select: Optional[str] = None) -> None:
        self._shown = filter_choices(self._values, self._query.get())
        self._list.delete(0, "end")
        for value in self._shown:
            self._list.insert("end", value)
        self._list.configure(height=max(1, min(len(self._shown), MAX_VISIBLE_ROWS)))
        if self._shown:
            self._empty.pack_forget()
            index = self._shown.index(select) if select in self._shown else 0
            self._select(index)
        else:
            self._empty.pack(fill="x", padx=8, pady=(0, 6))
        if len(self._shown) > MAX_VISIBLE_ROWS:
            self._scrollbar.pack(side="right", fill="y", before=self._list)
        else:
            self._scrollbar.pack_forget()
        self._place()  # the list's height follows the number of matches

    def _select(self, index: int) -> None:
        self._list.selection_clear(0, "end")
        self._list.selection_set(index)
        self._list.activate(index)
        self._list.see(index)

    def _move(self, step: int) -> str:
        if self._shown:
            current = self._list.curselection()
            index = (current[0] if current else -1) + step
            self._select(max(0, min(index, len(self._shown) - 1)))
        return "break"  # keep the cursor where it is in the search box

    def _hover(self, event: tk.Event) -> None:
        if self._shown:
            self._select(self._list.nearest(event.y))

    def _wheel(self, event: tk.Event) -> str:
        # Windows: delta is ±120 per wheel notch (3 rows); macOS: small ±n.
        steps = -event.delta if sys.platform == "darwin" else -(event.delta // 120) * 3
        return self._scroll(steps)

    def _scroll(self, rows: int) -> str:
        self._list.yview_scroll(rows, "units")
        return "break"

    # ------------------------------------------------------------ pick / close
    def _click(self, event: tk.Event) -> None:
        if self._shown:
            index = self._list.nearest(event.y)
            bbox = self._list.bbox(index)
            if bbox and bbox[1] <= event.y <= bbox[1] + bbox[3]:
                self._pick(self._shown[index])

    def _pick_selected(self) -> str:
        current = self._list.curselection()
        if current:
            self._pick(self._shown[current[0]])
        return "break"

    def _pick(self, value: str) -> None:
        self.close(notify=False)
        self._on_pick(value)

    def _is_inside(self, widget: Any) -> bool:
        while widget is not None:
            if widget is self:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _click_outside(self, event: tk.Event) -> None:
        if not self._is_inside(self.winfo_containing(event.x_root, event.y_root)):
            self.close()

    def _close_if_focus_left(self) -> None:
        if self._closed:
            return
        try:
            focused = self.focus_get()
        except (KeyError, tk.TclError):  # focus is in a widget Tk can't name (e.g. another app)
            focused = None
        if focused is None:  # another program has the focus (Alt+Tab, a click outside the app)
            self.close()
        elif not self._is_inside(focused):
            # Focus went to a widget of this app - on the first open after a
            # file dialog, Windows hands it back to the main window right
            # after the popup appears. Closing here made the list flash and
            # vanish, so it needed a second click. Clicks elsewhere in the app
            # still close it (grab + _click_outside); take the focus back.
            self._search.focus_force()

    def close(self, notify: bool = True) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        finally:
            self.destroy()
        if notify:
            self._combo._popup_closed()  # noqa: SLF001
        try:
            self._combo._entry.focus_set()  # noqa: SLF001 - back to the field that opened it
        except tk.TclError:
            pass

    # ------------------------------------------------------------ geometry
    def _place(self) -> None:
        self.update_idletasks()
        combo = self._combo
        if self._width is None:
            self._width = max(combo.winfo_width(), min(self.winfo_reqwidth(), MAX_POPUP_WIDTH))
        width = self._width
        height = self.winfo_reqheight()
        left, top = combo.winfo_rootx(), combo.winfo_rooty()
        field = (left, top, left + combo.winfo_width(), top + combo.winfo_height())
        x, y = popup_position(field, width, height, monitor_work_area(left, top))
        # "+-1200" is how Tk spells a negative offset (monitor left of primary).
        self.geometry(f"{width}x{height}+{x}+{y}")
