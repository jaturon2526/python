"""Qt main window: header (config path + Save / New / Open / Manual / About),
Configuration on the left and Execution on the right of a draggable splitter.

The PySide6 counterpart of gui.py (the CustomTkinter window) - both are
kept, and every screen change goes into both (see CLAUDE.md). The
Configuration panel is config_form.ConfigForm, its row lists editors.py.

Threads: Generate runs ui_core.session.generate on a worker thread. The
worker only emits signals (`_WorkerSignals`); Qt delivers them to the window's
thread, where widgets are touched.
"""

from __future__ import annotations

import io
import logging
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtCore import QObject, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPixmap, QShowEvent, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .. import __version__, app_state
from ..config_loader import resolve_value
from ..resources import find_app_icon, find_manual
from ..inspire_service import WorkflowInfo
from ..runner import GenerationResult
from ..ui_core import session
from ..ui_core.config_document import ConfigDocument, ConfigDocumentError
from ..ui_core.display import (
    HIGHLIGHT_COLORS,
    LOG_COLORS,
    LOG_MAX_LINES,
    LOG_SCROLL_TO_END,
    log_highlights,
    log_tag_for,
)
from ..ui_core.form_model import fields_from_tree, tree_from_fields
from ..ui_core.icons import ICON_SIZE, render_icon
from .config_form import ConfigForm
from .widgets import ElidedLabel, bold_font, title_label

log = logging.getLogger("gui_qt")

WINDOW_TITLE = f"Inspire CLI Generator v{__version__}"  # same as the CustomTkinter window
DEFAULT_LEFT_RATIO = 0.40  # Configuration 40% : Execution 60%, same as the CustomTkinter window
MIN_PANEL_WIDTH = 320
NO_CONFIG_TEXT = "(no config loaded)"
YAML_FILTER = "YAML config (*.yaml *.yml);;All files (*.*)"
USER_MANUAL = "User Manual"
GENERATE_TEXT = "▶  Generate Output"
STOP_TEXT = "⏹  Stop"
LOG_FLUSH_MS = 100  # queued log lines are written at most this often, in one edit
LOG_BATCH_LINES = 300  # lines per flush - a burst waits for the next ticks instead of freezing the window
ELAPSED_TICK_MS = 500

# Same colours as the CustomTkinter window: blue theme buttons, a green
# Generate and a red Stop (grey while it cannot be used).
_BUTTON_STYLE = """
QPushButton[primary="true"] {
    background: #3b8ed0; color: white; border: none; border-radius: 6px; padding: 6px 12px;
}
QPushButton[primary="true"]:hover { background: #36719f; }
QPushButton[primary="true"]:pressed { background: #2b5d85; }
QPushButton[primary="true"]:disabled { background: #b0b0b0; }
QPushButton[role="generate"] { background: #43a047; }
QPushButton[role="generate"]:hover { background: #2e7d32; }
QPushButton[role="stop"] { background: #e53935; }
QPushButton[role="stop"]:hover { background: #b71c1c; }
QPushButton[role]:disabled { background: #b0b0b0; }
"""

def qt_icon(name: str) -> QIcon:
    """A header icon from ui_core.icons (drawn at 2x for high-DPI screens)."""
    image = render_icon(name, size=ICON_SIZE, bottom_pad=0)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    pixmap = QPixmap()
    pixmap.loadFromData(buffer.getvalue(), "PNG")
    pixmap.setDevicePixelRatio(image.width / ICON_SIZE)
    return QIcon(pixmap)


def utf16_offset(text: str, index: int) -> int:
    """Qt counts text positions in UTF-16 units: an emoji such as 🔑 is two
    of them but one Python character, so log_highlights() spans are converted."""
    return len(text[:index].encode("utf-16-le")) // 2


class _WorkerSignals(QObject):
    """Emitted from any thread; Qt queues them to the window's thread.
    `log_line` comes from append_log, `generate_done` carries the
    GenerationResult (None = the run crashed, already logged), `ui_call` a
    zero-argument callable to run on the window's thread."""

    log_line = Signal(str, str)
    generate_done = Signal(object)
    ui_call = Signal(object)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(WINDOW_TITLE)
        self.setMinimumSize(1000, 650)
        screen = QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.resize(min(1440, area.width() - 80), min(880, area.height() - 120))
        else:
            self.resize(1440, 880)

        self._signals = _WorkerSignals()
        self._signals.log_line.connect(self._queue_log_line)
        self._signals.generate_done.connect(self._on_generate_finished)
        self._signals.ui_call.connect(lambda call: call())
        self._pending_log: List[Tuple[str, str]] = []
        self._log_timer = QTimer(self)
        self._log_timer.setInterval(LOG_FLUSH_MS)
        self._log_timer.timeout.connect(self.flush_log)
        self._log_timer.start()
        self._generating = False
        self._reading_workflow = False
        self._stop_event = threading.Event()  # a fresh one for every run
        self._generate_started = 0.0
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(ELAPSED_TICK_MS)
        self._elapsed_timer.timeout.connect(self._show_elapsed)
        self.document = ConfigDocument(log=self.append_log)
        # Every field as loaded (fields_from_tree). Fields that have no widget
        # here yet are saved back from this, unchanged.
        self._loaded_fields: Dict[str, Any] = fields_from_tree({})
        self._section_states: Dict[str, bool] = app_state.load_expanded_sections()
        self._split_done = False

        self._build_layout()
        self._load_startup_config()

    # ------------------------------------------------------------------ UI

    def _build_layout(self) -> None:
        central = QWidget(self)
        central.setStyleSheet(_BUTTON_STYLE)
        outer = QVBoxLayout(central)
        outer.setContentsMargins(15, 12, 15, 15)
        outer.addLayout(self._build_header())

        self.splitter = QSplitter(Qt.Orientation.Horizontal, central)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(8)
        self.splitter.addWidget(self._build_configuration_panel())
        self.splitter.addWidget(self._build_execution_panel())
        self.splitter.setStretchFactor(0, 2)  # extra width on resize: 40 : 60
        self.splitter.setStretchFactor(1, 3)
        outer.addWidget(self.splitter, 1)
        self.setCentralWidget(central)

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        title = QLabel("🎨 Inspire CLI Generator")
        title.setFont(bold_font(self.font(), 7))
        header.addWidget(title)
        self.config_path_label = ElidedLabel(NO_CONFIG_TEXT)
        self.config_path_label.setStyleSheet("color: gray;")
        header.addSpacing(15)
        header.addWidget(self.config_path_label, 1)
        self.header_buttons: Dict[str, QPushButton] = {}
        for text, icon, command in (
            ("Save Config", "save", self.save_config),
            ("New Config", "new", self.new_config),
            ("Open Config...", "folder", self.browse_config),
            (USER_MANUAL, "book", self.open_manual),
            ("About", "info", self.show_about),
        ):
            button = self._primary_button(text, command)
            button.setIcon(qt_icon(icon))
            button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
            header.addWidget(button)
            self.header_buttons[text] = button
        return header

    def _primary_button(self, text: str, command: Any = None) -> QPushButton:
        button = QPushButton(text)
        button.setProperty("primary", True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if command is not None:
            button.clicked.connect(command)
        return button

    def _build_configuration_panel(self) -> QWidget:
        panel = QFrame()
        panel.setFrameShape(QFrame.Shape.StyledPanel)
        panel.setMinimumWidth(MIN_PANEL_WIDTH)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 8, 0, 6)
        layout.addWidget(title_label("Configuration"))

        self.config_scroll = QScrollArea(panel)
        self.config_scroll.setWidgetResizable(True)
        self.config_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.form = ConfigForm(
            self._section_states,
            resolve_value=lambda value: resolve_value(value, self.collect_form()),
            on_test_formatter=self._test_formatter,
            get_job_config_dir=self._job_config_dir,
        )
        self.form.read_wfd_requested.connect(self.read_workflow_info)
        self.form.section_toggled.connect(self._on_section_toggled)
        self.sections = self.form.sections
        self.config_scroll.setWidget(self.form)
        layout.addWidget(self.config_scroll, 1)
        return panel

    def _build_execution_panel(self) -> QWidget:
        panel = QFrame()
        panel.setFrameShape(QFrame.Shape.StyledPanel)
        panel.setMinimumWidth(MIN_PANEL_WIDTH)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 8, 10, 10)
        layout.addWidget(title_label("Execution"))

        buttons = QHBoxLayout()
        self.generate_button = self._primary_button(GENERATE_TEXT, self.on_generate_clicked)
        self.generate_button.setProperty("role", "generate")
        self.generate_button.setMinimumHeight(40)
        self.generate_button.setFont(bold_font(self.font(), 2))
        buttons.addWidget(self.generate_button, 1)
        # Enabled only while a run is going - see on_stop_clicked.
        self.stop_button = self._primary_button(STOP_TEXT, self.on_stop_clicked)
        self.stop_button.setProperty("role", "stop")
        self.stop_button.setMinimumHeight(40)
        self.stop_button.setMinimumWidth(110)
        self.stop_button.setFont(bold_font(self.font(), 2))
        self.stop_button.setEnabled(False)
        buttons.addWidget(self.stop_button)
        layout.addLayout(buttons)

        self.log_view = QPlainTextEdit(panel)
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(LOG_MAX_LINES)
        self.log_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.log_view.customContextMenuRequested.connect(self._show_log_menu)
        layout.addWidget(self.log_view, 1)

        clear = QPushButton("Clear Logs")
        clear.clicked.connect(self.clear_logs)
        layout.addWidget(clear)
        return panel

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        if not self._split_done:  # the real width is only known once shown
            self._split_done = True
            total = sum(self.splitter.sizes())
            left = round(total * DEFAULT_LEFT_RATIO)
            self.splitter.setSizes([left, total - left])

    def _on_section_toggled(self, key: str, expanded: bool) -> None:
        self._section_states[key] = expanded
        app_state.save_expanded_sections(self._section_states)

    # ------------------------------------------------------------- config IO

    @property
    def config_path(self) -> Optional[Path]:
        return self.document.path

    def _load_startup_config(self) -> None:
        path = self.document.startup_path()
        if path is not None:
            self.load_config_file(path)

    def load_config_file(self, path: Path) -> bool:
        try:
            raw = self.document.load(path)
        except ConfigDocumentError as e:
            QMessageBox.critical(self, e.title, str(e))
            return False
        self.config_path_label.set_full_text(str(path))
        self.populate_form(raw)
        return True

    def populate_form(self, raw: Dict[str, Any]) -> None:
        """Shows `raw` (ui_core.form_model: defaults, decrypted passwords)."""
        secret_key = self.document.secret_key()
        self._loaded_fields = fields_from_tree(raw, lambda value, key: self.document.reveal(value, key, secret_key))
        self.form.load(self._loaded_fields)

    def form_fields(self) -> Dict[str, Any]:
        """Field key -> value for every field the form shows."""
        return self.form.values()

    def collect_form(self) -> Dict[str, Any]:
        """The config tree to save: fields with a widget here as shown, every
        other field exactly as loaded (ui_core.form_model.tree_from_fields)."""
        return tree_from_fields(self.document.raw, {**self._loaded_fields, **self.form_fields()})

    def browse_config(self) -> None:
        start = str(self.config_path.parent) if self.config_path else ""
        chosen, _ = QFileDialog.getOpenFileName(self, "Open config.yaml", start, YAML_FILTER)
        if chosen:
            self.load_config_file(Path(chosen))

    def new_config(self) -> None:
        """"New Config": a new config.yaml with Tools / Settings / Path / ICM /
        Formatters / Database copied from the form and the row lists empty
        (ConfigDocument.create_from). The open file is not touched."""
        current_form = self.collect_form()
        start = str(self.config_path.parent / "config_new.yaml") if self.config_path else "config_new.yaml"
        chosen, _ = QFileDialog.getSaveFileName(self, "New config - save as", start, YAML_FILTER)
        if not chosen:
            return
        try:
            tree = self.document.create_from(current_form, Path(chosen))
        except ConfigDocumentError as e:
            QMessageBox.critical(self, e.title, str(e))
            return
        self.populate_form(tree)
        self.config_path_label.set_full_text(chosen)

    def save_config(self) -> bool:
        path = None
        if self.config_path is None:
            chosen, _ = QFileDialog.getSaveFileName(self, "Save config.yaml as", "config.yaml", YAML_FILTER)
            if not chosen:
                return False
            path = Path(chosen)
        try:
            self.document.save(self.collect_form(), path)
        except ConfigDocumentError as e:
            QMessageBox.critical(self, e.title, str(e))
            return False
        if path is not None:
            self.config_path_label.set_full_text(str(path))
        return True

    def open_manual(self) -> None:
        try:
            manual = find_manual()
        except FileNotFoundError as e:
            QMessageBox.critical(self, USER_MANUAL, str(e))
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(manual))):
            QMessageBox.critical(self, USER_MANUAL, f"Could not open a web browser for:\n{manual}")

    def show_about(self) -> None:
        libraries = (
            "PySide6 (Qt for Python) — this window (LGPL-3.0)",
            "CustomTkinter — the current window (MIT)",
            "PyYAML — YAML parsing (MIT)",
            "cryptography — config value encryption (Apache-2.0 / BSD)",
            "Pillow — button icons (MIT-CMU)",
        )
        items = "".join(f"<li>{line}</li>" for line in libraries)
        QMessageBox.about(
            self,
            "About",
            f"<h3>🎨 Inspire CLI Generator</h3><p style='color:gray'>Version {__version__}</p>"
            "<p><b>Developer</b><br>Jaturon Pantasuma</p>"
            "<p><b>Built with</b><br>Claude (Anthropic) — AI pair-programming assistant used "
            "to design and develop this application.</p>"
            f"<p><b>Open source</b></p><ul>{items}</ul>",
        )

    # ------------------------------------------------------- read from .wfd

    def read_workflow_info(self) -> None:
        """"Read from .wfd": `InspireCLI <wfd> -h` with the form as it is now
        (no Save needed) on a worker thread, then fills the name dropdowns."""
        if self._reading_workflow:
            return
        tree = self.collect_form()
        try:
            config = session.prepare_workflow_read(tree, self.append_log)
        except session.WorkflowReadRefused as e:
            show = QMessageBox.warning if e.warning else QMessageBox.critical
            show(self, e.title, str(e))
            return
        self._reading_workflow = True
        self.form.wfd_read_bar.set_reading(True)
        # Module names already configured help split -<command><moduleName>
        # flags of ParamInput modules not named the standard ParamInput<N>.
        param_modules = [item["moduleName"] for item in tree["parameters"]["paramInputs"]]

        def worker() -> None:
            info, error = session.read_workflow(config, param_modules)
            self._signals.ui_call.emit(lambda: self._on_workflow_read(info, error))

        threading.Thread(target=worker, name="read-wfd", daemon=True).start()

    def _on_workflow_read(self, info: Optional[WorkflowInfo], error: Optional[str]) -> None:
        self._reading_workflow = False
        bar = self.form.wfd_read_bar
        if info is None:
            bar.set_reading(False, "✗ failed - see log")
            self.append_log(f"✗ Could not read the workflow: {error}", "ERROR")
            return
        form = self.form
        form.cachers_editor.set_known_cachers([c.name for c in info.cachers])
        form.inputs_editor.set_known_inputs([i.name for i in info.inputs])
        form.external_workflows_editor.set_known_inputs([e.name for e in info.external_workflows])
        form.param_inputs_editor.set_known_params([(p.command, p.module) for p in info.param_inputs])
        form.outputs_editor.set_known_outputs([o.name for o in info.outputs], {o.name: o.kind for o in info.outputs})
        parameters = self.collect_form()["parameters"]
        configured = session.ConfiguredNames(
            cachers=[item["name"] for item in parameters["cachers"]],
            inputs=list(parameters["inputs"]),
            external_workflows=list(parameters["externalWorkflows"]),
            param_inputs=[(item["command"], item["moduleName"]) for item in parameters["paramInputs"]],
            outputs=[item.get("moduleName", "") for item in parameters["outputs"]],
        )
        summary, lines = session.workflow_read_report(info, configured)
        bar.set_reading(False, summary)
        for message, level in lines:
            self.append_log(message, level)
        for problem in form.outputs_editor.file_type_mismatches():
            self.append_log(f"⚠ Outputs file type: {problem} - pick another File type", "WARNING")

    def _job_config_dir(self) -> str:
        """Path > Job-config dir from the current form, ${...} resolved (the Outputs config "..." opens there)."""
        return resolve_value(self.form.text_fields["path.jobConfig"].text().strip(), self.collect_form())

    # ------------------------------------------------------- formatter test

    def _test_formatter(self, entry: Dict[str, Any], set_status: Callable[[str, str], None]) -> None:
        """Formatters "Test": ui_core.session.check_formatter_row on a worker
        thread; the result goes back to the row on the window's thread."""
        tree = self.collect_form()

        def worker() -> None:
            result = session.check_formatter_row(entry, tree)
            self._signals.ui_call.emit(lambda: set_status(result.short_text, result.kind))
            if result.log_line is not None:
                self.append_log(*result.log_line)

        threading.Thread(target=worker, name="test-formatter", daemon=True).start()

    # --------------------------------------------------------------- logs

    def append_log(self, message: str, level: str) -> None:
        """Safe from any thread: the line is queued and written on the next flush."""
        self._signals.log_line.emit(message, level)

    def clear_logs(self) -> None:
        self._pending_log.clear()
        self.log_view.clear()

    def log_lines(self) -> List[str]:
        return self.log_view.toPlainText().splitlines()

    def _queue_log_line(self, message: str, level: str) -> None:
        self._pending_log.append((message, level))

    def log_context_menu(self) -> QMenu:
        """The log panel's right-click menu: Qt's own (Copy, Select All) plus
        Scroll to end - back to the last line, so the log follows new lines
        again (flush_log follows while the view is at the end)."""
        menu = self.log_view.createStandardContextMenu()
        menu.addSeparator()
        menu.addAction(LOG_SCROLL_TO_END, self.scroll_log_to_end)
        return menu

    def _show_log_menu(self, pos: Any) -> None:
        menu = self.log_context_menu()
        menu.exec(self.log_view.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def scroll_log_to_end(self) -> None:
        bar = self.log_view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def flush_log(self) -> None:
        """Writes up to LOG_BATCH_LINES queued lines in one edit
        (ui_core.display colours and highlights) - a PSCLI run prints
        thousands of lines, so not one repaint per line. Follows the end only when the reader is already
        there; scrolled up to read, the view keeps its place."""
        if not self._pending_log:
            return
        batch = self._pending_log[:LOG_BATCH_LINES]
        del self._pending_log[:LOG_BATCH_LINES]
        bar = self.log_view.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 2
        keep = bar.value()
        document = self.log_view.document()
        cursor = QTextCursor(document)
        cursor.movePosition(QTextCursor.MoveOperation.End)
        highlight = QTextCharFormat()
        highlight.setForeground(QColor(HIGHLIGHT_COLORS["foreground"]))
        cursor.beginEditBlock()
        for message, level in batch:
            if not document.isEmpty():
                cursor.insertBlock()
            line_start = cursor.position()
            line_format = QTextCharFormat()
            line_format.setForeground(QColor(LOG_COLORS[log_tag_for(message, level)]))
            cursor.insertText(message, line_format)
            for start, end in log_highlights(message):
                cursor.setPosition(line_start + utf16_offset(message, start))
                cursor.setPosition(line_start + utf16_offset(message, end), QTextCursor.MoveMode.KeepAnchor)
                cursor.mergeCharFormat(highlight)
                cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.endEditBlock()
        bar.setValue(bar.maximum() if follow else keep)

    # ---------------------------------------------------------- generation

    @property
    def generating(self) -> bool:
        return self._generating

    def on_generate_clicked(self) -> None:
        """Saves the form (a forgotten Save must not run stale config), then
        runs Generate on a worker thread."""
        if self._generating:
            return
        if self.config_path is None:
            QMessageBox.warning(self, "No config", "Open or save a config.yaml first.")
            return
        if not self.save_config():
            return
        self._generating = True
        self._stop_event = threading.Event()
        self._generate_started = time.monotonic()
        self.generate_button.setEnabled(False)
        self._set_stop_button(enabled=True)
        self._show_elapsed()
        self._elapsed_timer.start()
        config_path, stop_event = self.config_path, self._stop_event
        threading.Thread(target=self._run_generate, args=(config_path, stop_event), daemon=True).start()

    def _run_generate(self, config_path: Path, stop_event: threading.Event) -> None:
        """Worker thread: never touches a widget - only emits signals."""
        self._signals.generate_done.emit(session.generate(config_path, self.append_log, stop_event))

    def _show_elapsed(self) -> None:
        elapsed = time.monotonic() - self._generate_started
        self.generate_button.setText(f"Generating... ({session.format_elapsed(elapsed)})")

    def _set_stop_button(self, enabled: bool, text: str = STOP_TEXT) -> None:
        self.stop_button.setEnabled(enabled)
        self.stop_button.setText(text)

    def on_stop_clicked(self) -> None:
        if not self._generating or self._stop_event.is_set():
            return
        answer = QMessageBox.warning(
            self,
            "Stop generation",
            "Stop this run?\n\n"
            "Outputs not started yet are skipped and the running InspireCLI / InspirePSCLI "
            "process is ended. External Tools will not run.\n\n"
            "InspirePSCLI: jobs running on a Formatter are aborted there.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.request_stop()

    def request_stop(self) -> None:
        """Stop without asking (on_stop_clicked asks first)."""
        self._stop_event.set()
        self._set_stop_button(enabled=False, text="Stopping...")
        self.append_log("⏹ Stop requested - ending the run...", "WARNING")

    def _on_generate_finished(self, _result: Optional[GenerationResult]) -> None:
        self._elapsed_timer.stop()
        elapsed = time.monotonic() - self._generate_started
        self.append_log(f"Total time: {session.format_elapsed(elapsed)}", "INFO")
        self.flush_log()
        self._generating = False
        self.generate_button.setText(GENERATE_TEXT)
        self.generate_button.setEnabled(True)
        self._set_stop_button(enabled=False)


def run() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(message)s")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Inspire CLI Generator")
    icon = find_app_icon()
    if icon is not None:
        app.setWindowIcon(QIcon(str(icon)))  # every window and dialog
    window = MainWindow()
    window.show()
    return app.exec()
