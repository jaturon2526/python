"""Shared generation pipeline, used by both the CLI (`cli.py`) and the desktop
GUI (`gui.py`).

This merges the two Kotlin entry points that both did "the same job" slightly
differently:

- `Main.kt` (CLI mode) - loads config, builds one command per output, appends
  each to the batch file as it goes, then runs InspireCLI once at the end.
- `ConfigController.generateOutput()` (Web UI's `/api/generate`) - the same
  steps, but wrapped in a per-output try/except with a running success/failure
  count and a line-by-line log feed for the browser to poll.

The per-output try/except and log callback are strictly more useful for a GUI
(and harmless for the CLI, which just prints/logs each message), so this
module follows the `ConfigController` shape and both `cli.py` and `gui.py`
call into it - one implementation instead of two copies to keep in sync.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .app_config import INSPIRE_PSCLI_EXE, AppConfig, CacherEntry, OutputSpec, wrong_executable
from .config_loader import load as load_config
from .config_loader import load_with_input_override
from .external_tools import ExternalToolStoppedError, ExternalToolTimeoutError, run_external_tool
from .inspire_service import (
    create_batch_command,
    describe_icm,
    icm_location_path,
    ABORTED_BY_USER,
    ProductionStopped,
    pinned_vcs_version,
    run_production,
    write_batch_file,
)
from .output_file_type import resolve_output_type
from .pscli_dispatch import Dispatcher, JobResult, PscliJob, describe_exit_code, to_process_args
from .run_log import RunLog

log = logging.getLogger("runner")

LogCallback = Callable[[str, str], None]  # (message, level) where level is INFO/WARNING/ERROR


def _noop_log(message: str, level: str) -> None:
    pass


@dataclass
class GenerationResult:
    success: bool
    message: str
    success_count: int = 0
    failure_count: int = 0
    total: int = 0
    stopped: bool = False  # the Stop button ended the run


def _resolve_folder_passes(
    config_path: Path, config: AppConfig, emit: LogCallback
) -> List[Tuple[AppConfig, Optional[str]]]:
    """Builds the list of (AppConfig, folder_label) passes `generate()` should
    loop `parameters.outputs` over.

    - `path.readSubFolders` off (the default): a single pass with the config
      already loaded, unchanged - identical to every version before this
      option existed.
    - `path.readSubFolders` on: one pass per immediate subfolder of Input dir
      (one level deep only, not recursive), each with its own AppConfig
      re-loaded via `load_with_input_override` so `${path.input}` resolves to
      that subfolder everywhere it's used (inputs, .job configs, etc.) - see
      that function's docstring. Outputs from every pass all feed into the
      same batch file and the same single InspireCLI run at the end; only the
      "build the command list" loop below repeats per folder.

    Raises `RuntimeError` if `path.readSubFolders` is on and Input dir doesn't
    exist - a fatal, caller-visible error, same as any other config problem.
    Returns `[]` (not an error) if Input dir exists but simply has no
    subfolders - already logged as a warning; `generate()` treats an empty
    list as "nothing to process" and stops there without writing a batch file
    or invoking InspireCLI.
    """
    if not config.path.read_sub_folders:
        return [(config, None)]

    input_dir = Path(config.path.input)
    emit(f"'Read sub folders' is enabled - looking for subfolders under: {input_dir}", "INFO")
    if not input_dir.is_dir():
        raise RuntimeError(f"Input dir does not exist or is not a folder: {input_dir}")

    subfolders = sorted((p for p in input_dir.iterdir() if p.is_dir()), key=lambda p: p.name)
    if not subfolders:
        emit(f"No subfolders found under {input_dir} - nothing to process.", "WARNING")
        return []

    emit(f"Found {len(subfolders)} subfolder(s): {', '.join(p.name for p in subfolders)}", "INFO")
    emit("", "INFO")

    return [(load_with_input_override(config_path, str(folder)), folder.name) for folder in subfolders]


def _run_external_tools(config: AppConfig, emit: LogCallback, stop_event: Optional[threading.Event] = None) -> None:
    """Runs every configured `externalTools` entry, in list order, once
    InspireCLI is done. Deliberately called from *both* of generate()'s exit
    paths (InspireCLI succeeding and InspireCLI raising) - these tools are a
    separate, unrelated process from InspireCLI's own generation, so whether
    InspireCLI itself succeeded has no bearing on whether they run.

    Each tool is independent of every other one too: a non-zero exit code (or
    the process failing to start at all) is logged as a warning/error and
    processing moves on to the next tool rather than aborting the rest of the
    list - one misconfigured entry shouldn't block every entry after it.

    A config with no externalTools at all (the overwhelming majority, and
    every config.yaml saved before this feature existed) logs nothing here -
    silently doing zero iterations of an empty list, same as it always did
    before this function existed.

    `externalToolsEnabled` (the "Enable External Tools" checkbox, separate
    from `settings.enabled`/"Enable InspireCLI generation") lets a user keep
    their configured tool rows in place but skip actually running them this
    time - unlike the empty-list case, that's worth a log line, since there
    genuinely were tools configured that didn't run.

    Stop (`stop_event`) kills the tool that is running and skips the rest.
    """
    if not config.external_tools:
        return

    if not config.external_tools_enabled:
        emit(
            f"External Tools are disabled - skipping {len(config.external_tools)} configured tool(s). "
            "Tick 'Enable External Tools' (externalToolsEnabled: true) to run them.",
            "WARNING",
        )
        return

    emit("", "INFO")
    emit(f"Running {len(config.external_tools)} external tool(s)...", "INFO")
    total = len(config.external_tools)
    for index, tool in enumerate(config.external_tools, start=1):
        if stop_event is not None and stop_event.is_set():
            emit(f"External Tools stopped - {total - index + 1} tool(s) not run.", "WARNING")
            return
        emit(f"External tool {index}/{total}: {tool.path} {tool.arguments}".rstrip(), "INFO")
        try:
            exit_code = run_external_tool(
                tool.path,
                tool.arguments,
                on_output=lambda line: emit(line, "INFO"),
                timeout_seconds=tool.timeout_seconds,
                stop_event=stop_event,
            )
        except ExternalToolStoppedError:
            emit("  ⏹ Stopped", "WARNING")
            if index < total:
                emit(f"External Tools stopped - {total - index} tool(s) not run.", "WARNING")
            return
        except ExternalToolTimeoutError as e:
            # Not the generic "✗ Error" branch below on purpose - a timeout
            # isn't necessarily this tool being broken, it may just be slower
            # than the number the user chose for it. Still moves on to the
            # next tool exactly like any other failure here.
            log.warning("External tool timed out: %s", tool.path)
            emit(f"  ⚠ {e}", "WARNING")
            continue
        except Exception as e:  # noqa: BLE001 - one bad entry must not stop the rest
            log.exception("Failed to run external tool: %s", tool.path)
            emit(f"  ✗ Error: {e}", "ERROR")
            continue

        if exit_code == 0:
            emit("  ✓ Finished successfully", "INFO")
        else:
            emit(f"  ⚠ Exited with code {exit_code}", "WARNING")


def _emit_summary(
    emit: LogCallback, success_count: int, failure_count: int, total: int, stopped_count: int = 0
) -> None:
    """`stopped_count` (InspirePSCLI after Stop): outputs not finished
    because of the Stop - shown on their own line, not as Failed."""
    separator = "=" * 60
    emit(separator, "INFO")
    emit("Generation Summary:", "INFO")
    emit(f"  Successful: {success_count}", "INFO")
    emit(f"  Failed: {failure_count}", "INFO")
    if stopped_count:
        emit(f"  Stopped: {stopped_count}", "INFO")
    emit(f"  Total: {total}", "INFO")
    emit(separator, "INFO")


def _batch_contains_secret(batch_lines: List[List[str]], config: AppConfig) -> bool:
    """True if any configured password (icm.password / database.password,
    already decrypted) appears anywhere in the batch command lines - e.g.
    passed to InspireCLI through a `${database.password}` paramInput.
    Containment rather than equality on purpose: a password embedded in a
    larger value (a connection string) must be caught too; a false positive
    only means the file gets deleted, which is the safe direction.
    """
    secrets = [s for s in (config.icm.password, config.database.password) if s]
    return any(secret in arg for line in batch_lines for arg in line for secret in secrets)


SECRET_MASK = "********"
# Shorter values are not masked: replacing every "p" or "ab" in the log would
# make it unreadable (and a 1-3 character password protects nothing anyway).
MIN_MASKED_SECRET_LENGTH = 4


def mask_secrets(text: str, config: AppConfig) -> str:
    """`text` with every configured password (icm.password /
    database.password) replaced by `SECRET_MASK`. InspireCLI echoes each
    `-multiple` line ("Processing line N of M: '...'"), so a password passed
    through a paramInput (e.g. an ODBC connection string) would otherwise be
    shown in the log box and written to the log file. Longest first, so a
    password that contains the other one is masked whole."""
    candidates = (config.icm.password, config.database.password)
    secrets = sorted((s for s in candidates if s and len(s) >= MIN_MASKED_SECRET_LENGTH), key=len, reverse=True)
    for secret in secrets:
        text = text.replace(secret, SECRET_MASK)
    return text


def _masking(emit: LogCallback, config: AppConfig) -> LogCallback:
    """`emit` that runs every message through `mask_secrets` first."""
    return lambda message, level: emit(mask_secrets(message, config), level)


def _delete_batch_file(batch_file_path: str, emit: LogCallback) -> None:
    """Deletes the `-multiple` batch file (`settings.commandLine`) once
    InspireCLI has finished consuming it - it's a disposable working file,
    fully rewritten from scratch on every run (see the `out.write_text(...)`
    call above it), so nothing needs it to stick around afterwards.

    Always called after `run_production` returns without raising. If
    InspireCLI itself failed, the batch file is normally left in place for
    troubleshooting - *unless* it contains a password (see
    `_batch_contains_secret`), in which case it is deleted anyway.
    """
    try:
        Path(batch_file_path).unlink(missing_ok=True)
        emit(f"Deleted batch file: {batch_file_path}", "INFO")
    except OSError as e:
        log.warning("Could not delete batch file %s: %s", batch_file_path, e)
        emit(f"⚠ Warning: could not delete batch file {batch_file_path}: {e}", "WARNING")


def _located_external_workflows(config: AppConfig) -> Dict[str, str]:
    """parameters.externalWorkflows with the ICM section's branch / approval
    state put into each vcs path - same rule as the .wfd template
    (icm_location_path): InspireCLI applies neither -icmpreferredbranches nor
    -icmapprovalstates to child workflows, so without this an External
    Workflow kept loading the Main version. Empty paths are dropped."""
    return {
        name: icm_location_path(path, config.icm)
        for name, path in config.parameters.external_workflows.items()
        if path
    }


def _warn_pinned_vcs_paths(config: AppConfig, emit: LogCallback) -> None:
    """Warns for a .wfd template / input pinned to one ICM version
    (`vcs:v:<n>:...`): ICM Preferred branches / Approval state can't apply."""
    if not config.icm.use_icm:
        return
    paths = [(".wfd template", config.settings.template)]
    paths += [(f"Input {name}", value) for name, value in config.parameters.inputs.items()]
    paths += [(f"External workflow {name}", value) for name, value in config.parameters.external_workflows.items()]
    for label, value in paths:
        pinned = pinned_vcs_version(value)
        if pinned is not None:
            version, unpinned = pinned
            emit(
                f"⚠ Warning: {label} is pinned to ICM version {version} ({value}) - preferred branches / "
                f"approval states do not apply to it. To follow the branch, use: {unpinned}",
                "WARNING",
            )


CACHE_FILE_SUFFIX = ".tsd"


def _clear_cacher_files(passes: List[Tuple[AppConfig, Optional[str]]], emit: LogCallback) -> bool:
    """Deletes the .tsd cache file of every enabled Cacher row with "Clear"
    ticked (clearBeforeRun), before InspireCLI runs, so the DataCacher has
    to rebuild it from the current data. With Read sub folders, each
    folder's own resolved path is cleared.

    Deliberately strict, since this deletes files: only an existing *file*
    whose name ends in .tsd, with every ${...} resolved, is removed; anything
    else is reported and left alone. Returns False if a cache file exists but
    could not be deleted - the caller then stops rather than run on stale data.
    """
    seen = set()
    ok = True
    for pass_config, _label in passes:
        for cacher in pass_config.parameters.cachers:
            if not (cacher.enabled and cacher.clear_before_run and cacher.path) or cacher.path in seen:
                continue
            seen.add(cacher.path)
            ok = _clear_cache_file(cacher, emit) and ok
    return ok


def _clear_cache_file(cacher: CacherEntry, emit: LogCallback) -> bool:
    """One Cacher's file, see `_clear_cacher_files`. False only when an
    existing cache file could not be deleted."""
    path = Path(cacher.path)
    reason = _not_clearable_reason(cacher.path, path)
    if reason:
        emit(f"⚠ Warning: Cacher {cacher.name}: not clearing '{cacher.path}' - {reason}", "WARNING")
        return True
    if not path.exists():
        emit(f"Cacher {cacher.name}: no cache file to clear ({cacher.path})", "INFO")
        return True
    if not path.is_file():
        emit(f"⚠ Warning: Cacher {cacher.name}: not clearing '{cacher.path}' - not a file", "WARNING")
        return True
    try:
        path.unlink()
    except OSError as e:
        emit(f"✗ Cacher {cacher.name}: could not delete cache file {cacher.path}: {e}", "ERROR")
        return False
    emit(f"🗑 Cacher {cacher.name}: cleared cache file {cacher.path}", "INFO")
    return True


def _not_clearable_reason(raw: str, path: Path) -> str:
    if "${" in raw or raw.lower().startswith("vcs:"):
        return "not a local file path"
    if path.suffix.lower() != CACHE_FILE_SUFFIX:
        return f"only {CACHE_FILE_SUFFIX} cache files are deleted"
    return ""

def generate(
    config_path: Path, on_log: Optional[LogCallback] = None, stop_event: Optional[threading.Event] = None
) -> GenerationResult:
    """Loads `config_path`, builds the InspireCLI batch command for every
    configured output, writes the `-multiple` batch file, then runs InspireCLI.
    Reports progress through `on_log(message, level)` as it goes.

    Normally that's one pass over `parameters.outputs`. If `path.readSubFolders`
    is checked (Settings > Path in the GUI), it's one such pass per immediate
    subfolder of Input dir instead - see `_resolve_folder_passes` - so the
    loop over folders runs *before*, and around, the loop over outputs.

    If `settings.enabled` is off (the "Enable InspireCLI generation" checkbox
    in the GUI), all of the above is skipped entirely - straight to
    `externalTools`, see the early-return right after config loads below.

    Setting `stop_event` (GUI Stop button) ends the running engine; External
    Tools are then skipped.
    """
    base_emit = on_log or _noop_log
    early_lines: List[Tuple[str, str]] = []  # written to the run log once it is open

    def emit(message: str, level: str) -> None:
        early_lines.append((message, level))
        base_emit(message, level)

    emit("Starting Inspire CLI generation...", "INFO")

    try:
        emit(f"Loading configuration from: {config_path}", "INFO")
        config: AppConfig = load_config(config_path)
        emit("Configuration loaded successfully", "INFO")
    except Exception as e:  # noqa: BLE001 - mirrors Kotlin's broad `catch (e: Exception)`
        log.exception("Failed to load configuration")
        emit(f"Fatal error: {e}", "ERROR")
        return GenerationResult(False, f"Error loading configuration: {e}")

    run_log = _open_run_log(config, base_emit)
    sink = base_emit
    if run_log is not None:
        for message, level in early_lines:
            run_log.write(message, level)
        sink = run_log.tee(base_emit)
    # From here on every log line - InspireCLI's echo of each batch line,
    # External Tool arguments/output - has the configured passwords masked,
    # in the log box and in the run log file alike.
    masked_emit = _masking(sink, config)
    if run_log is not None:
        masked_emit(f"Run log: {run_log.path}", "INFO")
    try:
        return _generate_loaded(config_path, config, masked_emit, stop_event or threading.Event())
    finally:
        if run_log is not None:
            run_log.close()


def _open_run_log(config: AppConfig, emit: LogCallback) -> Optional[RunLog]:
    """The run's log file in Settings > Inspire log dir; None (with a
    warning) when that is empty or can't be written - never fails the run."""
    directory = config.settings.inspire_log.strip()
    if not directory:
        return None
    try:
        return RunLog.open(directory)
    except OSError as e:
        emit(f"⚠ Warning: cannot write the run log in {directory}: {e} - continuing without a log file", "WARNING")
        return None


def _finish_external_tools(config: AppConfig, emit: LogCallback, stop_event: threading.Event) -> None:
    """External Tools at the end of a run - not after a Stop (they usually
    post-process the outputs the stopped run did not finish)."""
    if stop_event.is_set():
        emit("External Tools skipped - the run was stopped.", "WARNING")
        return
    _run_external_tools(config, emit, stop_event)


@dataclass
class _Prepared:
    """The commands built for every output of every pass."""

    total: int
    batch_lines: List[List[str]] = field(default_factory=list)  # InspireCLI -multiple lines
    jobs: List[PscliJob] = field(default_factory=list)  # same commands, for the InspirePSCLI engine
    success_count: int = 0
    failure_count: int = 0


def _generate_loaded(
    config_path: Path, config: AppConfig, emit: LogCallback, stop_event: threading.Event
) -> GenerationResult:
    """`generate` after the config has loaded and logging is set up."""
    refused = _refuse_to_generate(config, emit, stop_event)
    if refused is not None:
        return refused

    try:
        passes = _resolve_folder_passes(config_path, config, emit)
    except Exception as e:  # noqa: BLE001
        log.exception("Failed to resolve 'Read sub folders' input")
        emit(f"Fatal error: {e}", "ERROR")
        return GenerationResult(False, f"Error resolving Input dir subfolders: {e}")

    if not passes:
        # Only reachable when path.readSubFolders is on and Input dir has no
        # subfolders - _resolve_folder_passes already logged why. Nothing to
        # process, but not a failure: stop here rather than writing an empty
        # batch file and invoking InspireCLI for no reason.
        return GenerationResult(True, "No subfolders found - nothing to process.", 0, 0, 0)

    prepared = _Prepared(total=sum(len(pass_config.parameters.outputs) for pass_config, _ in passes))
    _log_run_setup(config, passes, prepared.total, emit)
    _warn_duplicate_outputs(passes, emit)
    for pass_config, folder_label in passes:
        _prepare_pass(pass_config, folder_label, prepared, emit)

    if not prepared.batch_lines:
        # Nothing to hand to InspireCLI - either parameters.outputs is empty
        # or every output failed to prepare above. Running InspireCLI on an
        # empty -multiple file would only produce a confusing error of its
        # own, so stop here (externalTools still run, as on every exit path).
        reason = (
            "No outputs configured in parameters.outputs"
            if prepared.total == 0
            else f"All {prepared.total} output(s) failed to prepare"
        )
        emit(f"✗ {reason} - InspireCLI was not run.", "ERROR")
        return _not_run(config, prepared, f"{reason} - InspireCLI was not run.", emit, stop_event)

    dispatcher = _pscli_dispatcher(config, emit, stop_event) if config.app.uses_pscli else None
    if dispatcher is not None and _clears_cache_files(passes):
        emit("Closing the workflow on the Formatters so the DataCacher files can be cleared...", "INFO")
        dispatcher.close_workflows(list(dict.fromkeys(job.wfd for job in prepared.jobs)))

    if not _clear_cacher_files(passes, emit):
        engine = config.app.default_process_type
        reason = "A DataCacher cache file could not be deleted (in use or no permission)"
        emit(f"✗ {reason} - {engine} was not run, so it can't reuse stale cached data.", "ERROR")
        # Nothing ran: prepared outputs are not successes.
        prepared.failure_count += prepared.success_count
        prepared.success_count = 0
        return _not_run(config, prepared, f"{reason} - {engine} was not run.", emit, stop_event)

    if dispatcher is not None:
        return _generate_with_pscli(
            config, passes, prepared.jobs, prepared.failure_count, prepared.total, emit, stop_event, dispatcher
        )
    return _generate_with_inspire_cli(config, prepared, emit, stop_event)


def _refuse_to_generate(
    config: AppConfig, emit: LogCallback, stop_event: threading.Event
) -> Optional[GenerationResult]:
    """The result when generation must not even start, else None."""
    if not config.settings.enabled:
        # "Enable InspireCLI generation" unchecked (Settings section) - the
        # user only wants externalTools to run this time. Skip building the
        # batch file and invoking InspireCLI entirely (not even attempted, so
        # it can never itself fail/log an error here) and go straight to
        # externalTools, same as the tail end of a normal run.
        emit("InspireCLI generation is disabled (Settings > Enable InspireCLI generation) - skipping.", "WARNING")
        _finish_external_tools(config, emit, stop_event)
        return GenerationResult(True, "InspireCLI generation disabled - ran External Tools only.", 0, 0, 0)

    problem = _pscli_config_problem(config) if config.app.uses_pscli else ""
    if problem:
        emit(f"✗ {problem}", "ERROR")
        _finish_external_tools(config, emit, stop_event)
        return GenerationResult(False, problem, 0, 0, 0)
    return None


def _log_run_setup(config: AppConfig, passes: List[Tuple[AppConfig, Optional[str]]], total: int,
                   emit: LogCallback) -> None:
    if config.path.read_sub_folders:
        emit(f"Found {total} output(s) to process across {len(passes)} folder(s)", "INFO")
    else:
        emit(f"Found {total} outputs to process", "INFO")
    emit(describe_icm(config.icm), "INFO")
    template_path = icm_location_path(config.settings.template, config.icm)
    if template_path != config.settings.template:
        emit(f"ICM: .wfd opened as {template_path}", "INFO")
    _warn_pinned_vcs_paths(config, emit)
    for name, path in _located_external_workflows(config).items():
        emit(f"External workflow {name}: {path}", "INFO")
    for cacher in config.parameters.cachers:
        emit(_describe_cacher(cacher), "INFO")
    emit("", "INFO")


def _describe_cacher(cacher: CacherEntry) -> str:
    if not cacher.enabled:
        return f"DataCacher {cacher.name}: OFF"
    clear = ", cleared before this run" if cacher.clear_before_run and cacher.path else ""
    wait = ", InspirePSCLI waits for it before running in parallel" if cacher.wait_before_parallel else ""
    return f"DataCacher {cacher.name}: ON  (cache file: {cacher.path or 'workflow default'}{clear}{wait})"


def _prepare_pass(pass_config: AppConfig, folder_label: Optional[str], prepared: _Prepared, emit: LogCallback) -> None:
    """Builds the command of every output in one pass (one folder)."""
    if folder_label is not None:
        emit(f"📁 Processing folder: {folder_label}", "INFO")
        emit("", "INFO")
    label_suffix = f"  [{folder_label}]" if folder_label is not None else ""
    for output in pass_config.parameters.outputs:
        number = prepared.success_count + prepared.failure_count + 1
        emit(f"Processing {number}/{prepared.total}: {output.module_name}{label_suffix}", "INFO")
        try:
            wfd_path, command = _output_command(pass_config, output, emit)
            prepared.batch_lines.append(command)
            prepared.jobs.append(PscliJob(f"{output.module_name}{label_suffix}", wfd_path, to_process_args(command[1:])))
            emit("  ✓ Command prepared", "INFO")
            prepared.success_count += 1
        except Exception as e:  # noqa: BLE001
            log.exception("Error processing output: %s", output.module_name)
            emit(f"  ✗ Error: {e}", "ERROR")
            prepared.failure_count += 1
        emit("", "INFO")


def _output_command(pass_config: AppConfig, output: OutputSpec, emit: LogCallback) -> Tuple[str, List[str]]:
    """(.wfd path, batch command tokens) for one output."""
    output_type = resolve_output_type(output.file_type)
    if output.file_type and output_type is None:
        emit(f"  ⚠ Warning: Unknown file type '{output.file_type}' - will use .job config default", "INFO")
    wfd_path = icm_location_path(pass_config.settings.template, pass_config.icm)
    command = create_batch_command(
        wfd_path=wfd_path,
        output_name=output.module_name,
        output_filename=output.filename,
        config_path=output.config,
        inputs=pass_config.parameters.inputs,
        param_inputs=pass_config.parameters.param_inputs,
        output_type=output_type,
        working_path=pass_config.settings.temp,
        cachers=pass_config.parameters.cachers,
        external_workflows=_located_external_workflows(pass_config),
        data_codec=output.data_codec,
    )
    return wfd_path, command


def _not_run(
    config: AppConfig, prepared: _Prepared, message: str, emit: LogCallback, stop_event: threading.Event
) -> GenerationResult:
    _emit_summary(emit, prepared.success_count, prepared.failure_count, prepared.total)
    _finish_external_tools(config, emit, stop_event)
    return GenerationResult(False, message, prepared.success_count, prepared.failure_count, prepared.total)


def _generate_with_inspire_cli(
    config: AppConfig, prepared: _Prepared, emit: LogCallback, stop_event: threading.Event
) -> GenerationResult:
    """Writes the -multiple batch file and runs InspireCLI once for all outputs."""
    batch_file_path = config.settings.command_line
    emit(f"Writing batch file to: {batch_file_path}", "INFO")
    write_batch_file(batch_file_path, prepared.batch_lines)
    emit("Batch file written successfully", "INFO")
    emit("", "INFO")

    emit("Executing InspireCLI...", "INFO")
    try:
        run_production(
            inspire_path=config.tools.inspire_cli,
            multi_text=batch_file_path,
            inspire_log_path=config.settings.inspire_log,
            icm=config.icm,
            on_output=lambda line: emit(line, "INFO"),
            stop_event=stop_event,
        )
        emit("✓ InspireCLI execution completed", "INFO")
    except Exception as e:  # noqa: BLE001
        return _inspire_cli_failed(e, config, prepared, emit, stop_event)

    _delete_batch_file(batch_file_path, emit)
    _emit_summary(emit, prepared.success_count, prepared.failure_count, prepared.total)
    _finish_external_tools(config, emit, stop_event)
    return _final_result(emit, prepared.success_count, prepared.failure_count, prepared.total)


def _inspire_cli_failed(
    error: Exception, config: AppConfig, prepared: _Prepared, emit: LogCallback, stop_event: threading.Event
) -> GenerationResult:
    stopped = isinstance(error, ProductionStopped)
    if stopped:
        emit(f"⏹ {error}", "WARNING")
    else:
        log.error("InspireCLI execution failed", exc_info=error)
        emit(f"✗ InspireCLI error: {error}", "ERROR")
    # Every prepared line ran in ONE InspireCLI -multiple process, so a
    # failed run can't be attributed to a single output: none of them
    # may be reported as successful.
    failure_count = prepared.failure_count + prepared.success_count
    batch_file_path = config.settings.command_line
    if _batch_contains_secret(prepared.batch_lines, config):
        # Normally kept for troubleshooting, but never at the cost of
        # leaving a plaintext password on disk.
        emit("Batch file contains credentials - deleting it despite the failure.", "WARNING")
        _delete_batch_file(batch_file_path, emit)
    else:
        emit(f"Batch file kept for troubleshooting: {batch_file_path}", "INFO")
    _emit_summary(emit, 0, failure_count, prepared.total)
    _finish_external_tools(config, emit, stop_event)
    message = str(error) if stopped else f"InspireCLI execution failed: {error}"
    return GenerationResult(False, message, 0, failure_count, prepared.total, stopped=stopped)


def _final_result(emit: LogCallback, success_count: int, failure_count: int, total: int) -> GenerationResult:
    if failure_count == 0:
        emit("✓ Generation completed successfully!", "INFO")
        return GenerationResult(True, "Generation completed successfully!", success_count, failure_count, total)
    emit(f"⚠ Generation completed with {failure_count} errors. Check logs for details.", "ERROR")
    return GenerationResult(
        False, "Generation completed with errors. Check logs for details.", success_count, failure_count, total
    )


# ------------------------------------------------------------ InspirePSCLI


def _pscli_config_problem(config: AppConfig) -> str:
    """Why the InspirePSCLI engine cannot run with `config` ("" = it can)."""
    if not config.tools.inspire_pscli:
        return "Engine InspirePSCLI: set Tools > InspirePSCLI.exe"
    wrong = wrong_executable(config.tools.inspire_pscli, INSPIRE_PSCLI_EXE)
    if wrong:
        return f"Engine InspirePSCLI: Tools > InspirePSCLI.exe - {wrong}"
    if not Path(config.tools.inspire_pscli).is_file():
        return f"Engine InspirePSCLI: InspirePSCLI.exe not found: {config.tools.inspire_pscli}"
    if not config.enabled_formatters:
        return "Engine InspirePSCLI: no Formatter is ticked 'Use' - add one in the Formatters section"
    return ""


def _generate_with_pscli(
    config: AppConfig,
    passes: List[Tuple[AppConfig, Optional[str]]],
    jobs: List[PscliJob],
    prepare_failures: int,
    total: int,
    emit: LogCallback,
    stop_event: threading.Event,
    dispatcher: Dispatcher,
) -> GenerationResult:
    """Runs the prepared outputs as InspirePSCLI jobs on the Formatters -
    see pscli_dispatch for how jobs are spread over the servers."""
    first_job_alone = any(c.enabled for pass_config, _ in passes for c in pass_config.parameters.cachers)
    emit(f"Sending {len(jobs)} job(s) to {len(config.enabled_formatters)} Formatter(s) with InspirePSCLI...", "INFO")
    if config.app.job_timeout_seconds:
        emit(f"Job timeout: {config.app.job_timeout_minutes} min per job", "INFO")
    dispatcher.cache_ready = _cache_ready_check(passes, emit)
    results = dispatcher.run(jobs, first_job_alone=first_job_alone)

    success_count = sum(1 for r in results if r.ok)
    stopped_count = sum(1 for r in results if r.exit_code == ABORTED_BY_USER) if stop_event.is_set() else 0
    failure_count = prepare_failures + len(results) - success_count - stopped_count
    emit("", "INFO")
    for result in results:
        where = f" on {result.formatter}" if result.formatter else ""
        mark = "✓" if result.ok else "✗"
        emit(f"  {mark} {result.job.label}: {describe_exit_code(result.exit_code)}{where}", _result_level(result))
    _emit_summary(emit, success_count, failure_count, total, stopped_count)
    _finish_external_tools(config, emit, stop_event)

    if stop_event.is_set():
        return GenerationResult(False, "Stopped by user", success_count, failure_count, total, stopped=True)
    return _final_result(emit, success_count, failure_count, total)


def _result_level(result: JobResult) -> str:
    if result.ok:
        return "INFO"
    return "WARNING" if result.exit_code == ABORTED_BY_USER else "ERROR"


def _pscli_dispatcher(config: AppConfig, emit: LogCallback, stop_event: threading.Event) -> Dispatcher:
    return Dispatcher(
        pscli_path=config.tools.inspire_pscli, formatters=config.enabled_formatters, emit=emit,
        stop_event=stop_event, job_timeout_seconds=config.app.job_timeout_seconds,
    )


def _clears_cache_files(passes: List[Tuple[AppConfig, Optional[str]]]) -> bool:
    return any(
        c.enabled and c.clear_before_run and c.path for pass_config, _ in passes for c in pass_config.parameters.cachers
    )


def _warn_duplicate_outputs(passes: List[Tuple[AppConfig, Optional[str]]], emit: LogCallback) -> None:
    """Same module + file name + .job listed more than once: it runs (and
    writes the same file) twice - at the same time with InspirePSCLI."""
    for pass_config, folder_label in passes:
        seen: Dict[Tuple[str, str, str], int] = {}
        for number, output in enumerate(pass_config.parameters.outputs, start=1):
            key = (output.module_name, output.filename or "", output.config)
            if key in seen:
                where = f" [{folder_label}]" if folder_label else ""
                emit(
                    f"⚠ Warning: output #{number} {output.module_name}{where} is the same as #{seen[key]} "
                    "(module, file name and .job) - it will run twice and write the same file.",
                    "WARNING",
                )
            else:
                seen[key] = number


def _cache_ready_check(
    passes: List[Tuple[AppConfig, Optional[str]]], emit: Optional[LogCallback] = None
) -> Optional[Callable[[], bool]]:
    """When jobs may run in parallel (InspirePSCLI + a DataCacher on).

    - Cachers ticked "Wait" (waitBeforeParallel): once ALL their cache
      files exist. Which job builds which cache depends on how the workflow
      is written, so the user says which caches matter (Nov 2026 KTC run:
      main-cacher.tsd appeared after job 2, credit-card.tsd only after
      job 8 - "any file" let 7 jobs race to build credit-card.tsd).
    - None ticked: once ANY enabled cacher's file exists (first one built).

    None when no cache path can be checked from here (workflow default
    location, a placeholder or a vcs path)."""
    say = emit or (lambda message, level: None)
    checkable: List[Tuple[CacherEntry, Path]] = []
    for pass_config, _ in passes:
        for cacher in pass_config.parameters.cachers:
            if not cacher.enabled:
                continue
            raw = cacher.path.strip()
            if raw and "${" not in raw and not raw.lower().startswith("vcs:"):
                checkable.append((cacher, Path(raw)))
            elif cacher.wait_before_parallel:
                say(f"⚠ Cacher {cacher.name}: 'Wait' is ticked but its cache file cannot be checked from here "
                    f"({raw or 'workflow default'}) - not waited for", "WARNING")
    waited = [(cacher, path) for cacher, path in checkable if cacher.wait_before_parallel]
    if waited:
        names = ", ".join(dict.fromkeys(cacher.name for cacher, _ in waited))
        say(f"Waiting for the cache file(s) of {names} before running jobs in parallel.", "INFO")
        waited_paths = [path for _, path in waited]
        return lambda: all(path.is_file() for path in waited_paths)
    paths = [path for _, path in checkable]
    if not paths:
        return None
    return lambda: any(path.is_file() for path in paths)
