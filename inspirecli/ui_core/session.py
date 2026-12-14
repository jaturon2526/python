"""The long-running actions behind the buttons - Generate, Read from .wfd,
Formatter Test - written so any screen can run them on a worker thread.

Every function here may run on a worker thread and never touches a widget:
messages go out through the `log` callback (a screen queues them onto its
UI thread) and results are returned. Each one catches what it does not
expect, so a button never stays disabled after a crash. Moved out of gui.py
in the Qt plan's phase 1 - behaviour unchanged.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from ..app_config import AppConfig, ConfigFieldError, FormatterConfig
from ..config_loader import ConfigPlaceholderError, config_from_raw_tree, resolve_value
from ..inspire_service import (
    WorkflowInfo,
    WorkflowInspectError,
    describe_icm,
    icm_location_path,
    pinned_vcs_version,
    read_workflow_info,
)
from ..ips_client import FormatterStatus, check_formatter
from ..runner import GenerationResult
from ..runner import generate as run_generate

log = logging.getLogger("gui")

LogCallback = Callable[[str, str], None]
LogLine = Tuple[str, str]  # (message, level)


def format_elapsed(seconds: float) -> str:
    """mm:ss for the Generate button and the "Total time" line."""
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes:02d}:{secs:02d}"


# ------------------------------------------------------------- Generate


def generate(config_path: Optional[Path], on_log: LogCallback, stop_event: threading.Event) -> Optional[GenerationResult]:
    """Runs a whole Generate. None = it crashed (already logged)."""
    try:
        if config_path is None:
            raise RuntimeError("No config.yaml is open.")
        return run_generate(config_path, on_log=on_log, stop_event=stop_event)
    except Exception as e:  # noqa: BLE001 - last-resort guard so the GUI never hangs disabled
        log.exception("Unexpected error during generation")
        on_log(f"✗ Unexpected error: {e}", "ERROR")
        return None


# ------------------------------------------------------ Read from .wfd


class WorkflowReadRefused(Exception):
    """The form is not ready for a read - shown in a dialog: `title`, message."""

    def __init__(self, title: str, message: str, warning: bool = False) -> None:
        super().__init__(message)
        self.title = title
        self.warning = warning  # a "fill this in first" warning rather than an error


def prepare_workflow_read(tree: Dict[str, Any], on_log: LogCallback) -> AppConfig:
    """Checks the form's config for a read and logs what will be opened."""
    try:
        config = config_from_raw_tree(tree)
    except (ConfigFieldError, ConfigPlaceholderError) as e:
        raise WorkflowReadRefused("Cannot read workflow", str(e)) from e
    if not config.settings.template.strip():
        raise WorkflowReadRefused("Cannot read workflow", "Fill in Settings > .wfd template first.", warning=True)
    on_log(f"Reading inputs/params/outputs from: {config.settings.template}", "INFO")
    on_log(describe_icm(config.icm), "INFO")
    template_path = icm_location_path(config.settings.template, config.icm)
    if template_path != config.settings.template:
        on_log(f"ICM: .wfd opened as {template_path}", "INFO")
    pinned = pinned_vcs_version(config.settings.template) if config.icm.use_icm else None
    if pinned is not None:
        on_log(
            f"⚠ Warning: .wfd template is pinned to ICM version {pinned[0]} - preferred branches / "
            f"approval states do not apply to it. To follow the branch, use: {pinned[1]}",
            "WARNING",
        )
    return config


def read_workflow(config: AppConfig, param_modules: Sequence[str] = ()) -> Tuple[Optional[WorkflowInfo], Optional[str]]:
    """`InspireCLI <wfd> -h` -> (info, None), or (None, error text)."""
    try:
        info = read_workflow_info(
            config.tools.inspire_cli, config.settings.template, config.icm, param_modules=param_modules
        )
        return info, None
    except WorkflowInspectError as e:
        return None, str(e)
    except Exception as e:  # noqa: BLE001 - last-resort guard so the buttons never stay disabled
        log.exception("Unexpected error while reading the workflow")
        return None, f"Unexpected error: {e}"


@dataclass(frozen=True)
class ConfiguredNames:
    """What the form has configured, to compare with the workflow."""

    cachers: List[str]
    inputs: List[str]
    external_workflows: List[str]
    param_inputs: List[Tuple[str, str]]  # (command, moduleName)
    outputs: List[str]


def workflow_read_report(info: WorkflowInfo, configured: ConfiguredNames) -> Tuple[str, List[LogLine]]:
    """(one-line summary for the Read bar, the log lines) for a read: what the
    workflow has, then configured names it does not have (typos)."""
    input_names = [i.name for i in info.inputs]
    output_names = [o.name for o in info.outputs]
    cacher_names = [c.name for c in info.cachers]
    external_names = [e.name for e in info.external_workflows]
    param_pairs = [(p.command, p.module) for p in info.param_inputs]
    summary = (
        f"✓ {len(cacher_names)} cachers · {len(input_names)} inputs · {len(external_names)} ext · "
        f"{len(param_pairs)} params · {len(output_names)} outputs"
    )
    lines: List[LogLine] = [(f"✓ Found {len(cacher_names)} DataCacher(s) in the workflow:", "INFO")]
    lines += [(f"    {c.name}  ({c.label or 'Bool'})", "INFO") for c in info.cachers]
    lines.append((f"✓ Found {len(input_names)} input(s) (-dif) in the workflow:", "INFO"))
    lines += [(f"    {i.name}  ({i.kind or 'Location'})", "INFO") for i in info.inputs]
    lines.append((f"✓ Found {len(external_names)} external workflow(s) (-extwfd) in the workflow:", "INFO"))
    lines += [(f"    {name}", "INFO") for name in external_names]
    lines.append((f"✓ Found {len(param_pairs)} param input(s) in the workflow:", "INFO"))
    for param in info.param_inputs:
        details = " ".join(part for part in (param.type, param.label) if part)
        lines.append((f"    {param.command}  [{param.module}]  {details}".rstrip(), "INFO"))
    lines.append((f"✓ Found {len(output_names)} output(s) in the workflow:", "INFO"))
    lines += [(f"    {o.name}  ({o.kind})", "INFO") for o in info.outputs]

    checks = (
        ("Cachers", configured.cachers, cacher_names),
        ("Inputs", configured.inputs, input_names),
        ("External workflows", configured.external_workflows, external_names),
        (
            "Param inputs",
            [f"{command}{module}" for command, module in configured.param_inputs],
            [f"{command}{module}" for command, module in param_pairs],
        ),
        ("Outputs", configured.outputs, output_names),
    )
    for section, names, known in checks:
        unknown = [name for name in names if name not in known]
        if unknown:
            lines.append((f"⚠ {section} not found in the workflow (check spelling): {', '.join(unknown)}", "WARNING"))
    return summary, lines


# ------------------------------------------------------ Formatter test


@dataclass(frozen=True)
class FormatterTestResult:
    short_text: str  # shown at the end of the Formatter row
    kind: str  # "ok" / "warn" / "error" - the row's colour
    log_line: Optional[LogLine] = None


def formatter_status_kind(status: FormatterStatus) -> str:
    if status.ready:
        return "ok"
    return "warn" if status.reachable else "error"


def check_formatter_row(entry: Dict[str, Any], tree: Dict[str, Any]) -> FormatterTestResult:
    """Formatters "Test": /isready + /metrics, or a PSCLI ping when the row
    has no HTTP port. `tree` = the form's config (for the InspirePSCLI path)."""
    try:
        formatter = FormatterConfig.from_dict(entry)
    except ConfigFieldError as e:
        return FormatterTestResult(str(e), "error")
    pscli_path = resolve_value(str((tree.get("tools") or {}).get("inspirePSCLI") or "").strip(), tree)
    status = check_formatter(formatter, pscli_path=pscli_path)
    return FormatterTestResult(
        status.short_summary(formatter.max_threads),
        formatter_status_kind(status),
        (f"Formatter {formatter.label}: {status.summary(formatter.max_threads)}", "INFO" if status.ready else "WARNING"),
    )
