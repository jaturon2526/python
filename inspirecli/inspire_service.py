"""Port of `service/InspireService.kt`.

Builds InspireCLI command lines and invokes InspireCLI itself. Behaviour is
preserved intentionally (including the pre-quoted arguments - see the note on
`create_batch_command`) because this talks to a production Quadient InspireCLI
install and a silent behaviour change here is a bigger risk than an inelegant
string.
"""

from __future__ import annotations

import logging
import re
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from .app_config import CacherEntry, IcmConfig, ParamInputEntry
from .console_text import decode_console_line, decode_console_text
from .fs_utils import atomic_write_text
from .output_file_type import DataOutputFileType, OutputFileType, OutputTypeFlag

log = logging.getLogger("InspireService")


def _icm_args(icm: IcmConfig) -> List[str]:
    """`-icm...` connection flags, or none at all when "Use ICM" is unticked
    (some setups run entirely off local .wfd templates). Shared by
    `run_production` and `read_workflow_info` so both talk to ICM the
    same way. Contains the ICM password - never log the result.

    Preferred branches / approval states are NOT passed here as
    -icmpreferredbranches / -icmapprovalstates any more: in `-multiple` mode
    InspireCLI ignored them for the batch file's workflows (Main v28 opened
    instead of Develop/DEV v30). They go into the .wfd's vcs path instead -
    see `icm_location_path`.
    """
    if not icm.use_icm:
        return []
    return [
        "-icmaddress", icm.server,
        "-icmuser", icm.user,
        "-icmpassword", icm.password,
    ]


def _split_list(value: str) -> List[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


def _escape_location_value(value: str) -> str:
    # Manual 14.3.13: colons/backslashes inside a path parameter need a "\" escape.
    return value.replace("\\", "\\\\").replace(":", "\\:")


_VCS_PREFIX = re.compile(r"^vcs:(?P<rest>.*)$", re.IGNORECASE | re.DOTALL)


def icm_location_path(path: str, icm: IcmConfig) -> str:
    """Puts the ICM section's Preferred branches / Approval state *into* a
    vcs path, as location parameters (Inspire Designer manual 14.3.13
    "Paths to Files in ICM"):

        vcs://Work/A/B.wfd  ->  vcs:B:Develop:S:DEV//Work/A/B.wfd

    Why: in `-multiple` mode InspireCLI ignores the global
    -icmpreferredbranches / -icmapprovalstates for the workflows listed in
    the batch file (it opened Main v28 instead of Develop/DEV v30), while
    parameters in the path itself always apply. (Those two global flags are
    therefore no longer sent at all - see `_icm_args`.)

    - B:<branch> per comma-separated branch, in order (falls back to Main
      when the file isn't in any of them - same as preferred branches);
      S:<state> per approval state (the most recent version in any of them).
    - Preferred branches = just "Main" (the default) adds nothing.
    - Left unchanged: non-vcs paths, ICM unticked, nothing to add, or a path
      that already has its own location parameters (e.g. vcs:v:30:..., or
      vcs:FBNI:Develop//...) - an explicit path always wins.
    - Backslashes in the rest of the path become "/" (vcs://Work/... form).
    """
    match = _VCS_PREFIX.match(path.strip())
    if match is None or not icm.use_icm:
        return path
    rest = match["rest"]
    if not rest.startswith(("/", "\\")):
        return path  # already has location parameters
    params = icm_location_params(icm.preferred_branches, icm.approval_state, icm.strict_branch)
    if not params:
        return path
    return "vcs:" + ":".join(params) + "//" + rest.replace("\\", "/").lstrip("/")


def icm_location_params(preferred_branches: str, approval_state: str, strict_branch: bool = False) -> List[str]:
    """`["B:Develop", "S:DEV"]` for the ICM section's comma-separated
    Preferred branches / Approval state (empty parts skipped; "Main" alone
    adds nothing - it is the default). Shared by `icm_location_path` and the
    `${icm.location}` placeholder (config_loader)."""
    branches = _split_list(preferred_branches)
    if [b.lower() for b in branches] == ["main"]:
        branches = []  # B:Main alone = the default anyway; keep the path as it was
    # B: = this branch, else fall back to Main. FBNI: = this branch (the .wfd
    # itself; its resources may come from Main), else an error (manual 14.3.13).
    branch_key = "FBNI" if strict_branch else "B"
    params = [f"{branch_key}:{_escape_location_value(b)}" for b in branches]
    params += [f"S:{_escape_location_value(s)}" for s in _split_list(approval_state)]
    return params


def icm_location_placeholder(
    preferred_branches: str, approval_state: str, use_icm: bool = True, strict_branch: bool = False
) -> str:
    """Value of the `${icm.location}` placeholder: the ICM section's location
    parameters *with a trailing colon*, e.g. "B:Develop:S:DEV:" - or "" when
    there are none (or ICM is unticked). Written right after "vcs:", it lets
    other vcs paths follow the same branch / approval state as the .wfd
    template - e.g. an External Workflow path passed in through a ParamInput:

        vcs:${icm.location}PI//Work/A/Child.wfd -> vcs:B:Develop:S:DEV:PI//Work/A/Child.wfd
                                                   (empty: vcs:PI//Work/A/Child.wfd)
        vcs:${icm.location}//Work/A/Child.wfd   -> vcs:B:Develop:S:DEV://Work/A/Child.wfd
                                                   (empty: vcs://Work/A/Child.wfd)

    (The manual, 14.3.13, allows the colon before "//" or not.)
    """
    params = icm_location_params(preferred_branches, approval_state, strict_branch) if use_icm else []
    return "".join(f"{param}:" for param in params)


def describe_icm(icm: IcmConfig) -> str:
    """One log line saying which ICM filters a run uses - never the password.
    The filters reach InspireCLI through the .wfd path (`icm_location_path`),
    logged separately as "ICM: .wfd opened as ..." when they change it."""
    if not icm.use_icm:
        return "ICM: not used (Use ICM unticked) - templates are read without -icm... flags"
    branches = icm.preferred_branches.strip() or "(not set - InspireCLI default)"
    states = icm.approval_state.strip() or "(not set - any state)"
    mode = " (strict - FBNI, no fallback to Main)" if icm.strict_branch and icm.preferred_branches.strip() else ""
    return f"ICM: {icm.server} as {icm.user} | preferred branches: {branches}{mode} | approval states: {states}"


# ICM "link to a specific version": vcs:v:<version>:\\Work\folder\file.wfd
_PINNED_VCS = re.compile(r"^vcs:v:(?P<version>\d+):[\\/]*(?P<path>[^\\/].*)$", re.IGNORECASE)


def pinned_vcs_version(path: str) -> Optional[Tuple[str, str]]:
    """`(version, unpinned path)` when `path` is pinned to one ICM version,
    e.g. `vcs:v:30:\\\\Work\\A\\B.wfd` -> ("30", "vcs://Work/A/B.wfd"); else None.

    A pinned path always opens exactly that version, so the ICM section's
    Preferred branches / Approval state can't apply to it (and
    `icm_location_path` leaves it as it is)."""
    match = _PINNED_VCS.match(path.strip())
    if match is None:
        return None
    return match["version"], "vcs://" + match["path"].replace("\\", "/")


def _no_window_kwargs() -> Dict[str, Any]:
    """CREATE_NO_WINDOW on Windows so a console app launched from the
    windowed GUI doesn't flash a black console window (see run_production)."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def cacher_args(cacher: CacherEntry) -> List[str]:
    """DataCacher flags: `-usecache<name> true` (+ `-dif<name> <.tsd>` when a
    cache file is set), or just `-usecache<name> false` when disabled - the
    explicit `false` overrides whatever the .wfd itself has ticked, so an
    unticked row really means "don't use the cache" for this run. Values are
    pre-quoted for the -multiple batch file, like `create_batch_command`."""
    if not cacher.enabled:
        return [f"-usecache{cacher.name}", '"false"']
    args = [f"-usecache{cacher.name}", '"true"']
    if cacher.path:
        args += [f"-dif{cacher.name}", f'"{cacher.path}"']
    return args


class InspireProductionError(Exception):
    def __init__(self, exit_code: int) -> None:
        super().__init__(f"Inspire Production failed with exit code {exit_code}")
        self.exit_code = exit_code


# Inspire's own "Aborted by user" exit code - also what a run stopped from
# this program reports, for InspireCLI and InspirePSCLI alike.
ABORTED_BY_USER = 3007
STOP_POLL_SECONDS = 0.2


class ProductionStopped(InspireProductionError):
    """InspireCLI was ended because the user pressed Stop."""

    def __init__(self) -> None:
        Exception.__init__(self, "Stopped by user - InspireCLI was ended")
        self.exit_code = ABORTED_BY_USER


def _pump_lines(process: "subprocess.Popen[bytes]", on_line: Callable[[str], None], errors: List[BaseException]) -> None:
    """Reader thread of `run_streaming`. If `on_line` raises, the process is
    killed (it would otherwise block on a full pipe) and the error is handed
    back to the caller's thread through `errors`."""
    try:
        for raw_line in process.stdout or ():
            on_line(decode_console_line(raw_line))
    except Exception as e:  # noqa: BLE001 - re-raised on the caller's thread
        errors.append(e)
        process.kill()


def run_streaming(
    command: List[str],
    on_line: Callable[[str], None],
    should_stop: Optional[Callable[[], Optional[int]]] = None,
) -> int:
    """Runs `command` with no console window, passes each output line to
    `on_line` as it arrives and returns the exit code.

    `should_stop` is polled while the process runs: when it returns a code,
    the process is killed and that code is returned instead (Stop button,
    job timeout). Output is read on a helper thread so a process that prints
    nothing for minutes can still be stopped. Raises OSError when the
    process cannot be started, and whatever `on_line` raised.
    """
    errors: List[BaseException] = []
    with subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        **_no_window_kwargs(),
    ) as process:
        reader = threading.Thread(target=_pump_lines, args=(process, on_line, errors), daemon=True)
        reader.start()
        stopped_with: Optional[int] = None
        while True:
            try:
                exit_code = process.wait(timeout=STOP_POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                stopped_with = should_stop() if should_stop else None
                if stopped_with is not None:
                    process.kill()
                    exit_code = process.wait()
                    break
        reader.join(timeout=5 if stopped_with is not None else None)
    if errors:
        raise errors[0]
    return exit_code if stopped_with is None else stopped_with


def create_batch_command(
    wfd_path: str,
    output_name: str,
    output_filename: Optional[str],
    config_path: str,
    inputs: Dict[str, str],
    param_inputs: List[ParamInputEntry],
    output_type: Optional[OutputTypeFlag],
    working_path: str,
    cachers: Sequence[CacherEntry] = (),
    external_workflows: Optional[Dict[str, str]] = None,
    data_codec: Optional[str] = None,
) -> List[str]:
    """Builds one InspireCLI command line (as an argument list, not yet joined
    into a string) for a single output.

    NOTE on quoting: every path/value below is wrapped in literal `"..."` quotes
    *inside the string itself* - not because `subprocess` needs it (each list
    element is already a distinct OS-level argument), but because the caller
    (`cli.main` / the GUI's Generate action) joins this list with spaces and
    writes it as one line of the `-multiple` batch file, which InspireCLI
    re-parses like a shell command line - there, the quotes matter (e.g. for a
    template path containing spaces: `"vcs://.../ACME BANK/..."`). This is carried
    over unchanged from the Kotlin/Groovy versions; see the README for why it is
    *not* used verbatim when spawning a process directly (see `run_production`
    below, which does NOT add these extra quotes).
    """
    command: List[str] = [
        f'"{wfd_path}"',
        "-o", f'"{output_name}"',
        "-c", f'"{config_path}"',
        "-tempdir", f'"{working_path}"',
        "-useincluded", '"*"',
    ]

    # OutputFileType -> "-e <flag>"; DataOutputFileType -> "-dataoutputtype <flag>".
    if isinstance(output_type, OutputFileType):
        command += ["-e", output_type.flag]
    elif isinstance(output_type, DataOutputFileType):
        command += ["-dataoutputtype", output_type.flag]
        if data_codec:  # only with a Data Output type - an Output engine has its own codec settings
            command += ["-datacodec", f'"{data_codec}"']

    if output_filename:
        command += ["-f", f'"{output_filename}"']

    for cacher in cachers:
        command += cacher_args(cacher)

    for module, path in inputs.items():
        command += [f"-dif{module}", f'"{path}"']

    for module, path in (external_workflows or {}).items():
        if path:  # empty = keep the child workflow saved in the parent
            command += [f"-extwfd{module}", f'"{path}"']

    for item in param_inputs:
        command += [f"-{item.command}{item.module_name}", f'"{item.value}"']

    return command


def run_production(
    inspire_path: str,
    multi_text: str,
    inspire_log_path: str,
    icm: IcmConfig,
    on_output: Optional[Callable[[str], None]] = None,
    stop_event: Optional[threading.Event] = None,
) -> None:
    """Runs InspireCLI against the generated `-multiple` batch file.

    Setting `stop_event` (the GUI's Stop button) kills InspireCLI and raises
    `ProductionStopped`.

    BUGFIX vs. the first cut of this port (and unlike `create_batch_command`
    above): the argv list here is passed straight to `subprocess.Popen`, so it
    must NOT contain the extra literal `"..."` quoting - `subprocess` already
    treats each list element as one distinct OS-level argument and quotes it
    itself only when needed (e.g. a path containing spaces). The Kotlin
    version's `runProduction` (and this module's first draft) *did* add that
    extra quoting to every argument here too - carried over by mistake from
    `create_batch_command`, where it genuinely is needed (see that function's
    docstring). The Kotlin README even flagged this exact spot as a risk
    ("finding" #5: untested extra quoting when spawning InspireCLI directly)
    without being able to confirm it broke anything under the JVM. Under
    Python's `subprocess` on Windows it does break, concretely: with the extra
    quotes, `inspire_path` becomes the literal string `"C:/Program Files/.../
    InspireCLI.exe"` (quote characters included), and when Windows'
    `CreateProcess` resolves the program to launch from that string, the
    embedded quotes throw off its search for the executable - here that
    surfaced as `PermissionError: [WinError 5] Access is denied` when the
    lookup lands on a directory (e.g. `C:\\Program Files`) instead of the
    actual .exe. Passing raw, unquoted values fixes it.

    The Kotlin version inherits the JVM's own stdout/stderr file descriptors.
    A GUI has no console to inherit, so this version streams each line of the
    child process's combined output to `on_output` (if given) as it arrives -
    that is what lets the desktop GUI's log panel update live during a run -
    and always logs it via the `logging` module too.
    """
    date_str = datetime.now().strftime("%Y%m%d")
    log_file = f"{inspire_log_path}/inspire-{date_str}.log"

    command = [
        inspire_path,
        "-multiple", multi_text,
    ]

    # "Use ICM" checkbox (ICM section, GUI) / icm.useIcm in config.yaml -
    # unticked means this run doesn't touch ICM at all, so none of the
    # -icm... flags are passed to InspireCLI (some setups run entirely off
    # local .wfd templates with no ICM server involved). Defaults to True, so
    # a config.yaml written before this option existed behaves exactly like
    # before - see IcmConfig.from_dict.
    command += _icm_args(icm)

    command += [
        "-l", log_file,
        "-logtime",
    ]

    log.info("Running Inspire Production...")

    # InspireCLI.exe is a console application. Launched plainly from this
    # windowed GUI (built with console=False - see build_exe.spec), Windows
    # still pops open a new black console window for it, since spawning a
    # console app always allocates one unless told not to. CREATE_NO_WINDOW
    # tells CreateProcess to skip that allocation entirely, so InspireCLI
    # runs with no visible window at all - its output is still captured
    # below exactly as before, just without the console flash on screen
    # (run_streaming passes _no_window_kwargs()).

    # Read as bytes and decoded per line (console_text.decode_console_line):
    # UTF-8 if valid, else the OS code page (cp874 on Thai Windows) - never
    # raising on an undecodable byte (that used to abort the whole run).
    def forward(line: str) -> None:
        log.info(line)
        if on_output:
            on_output(line)

    def stop_requested() -> Optional[int]:
        return ABORTED_BY_USER if stop_event is not None and stop_event.is_set() else None

    exit_code = run_streaming(command, forward, stop_requested)
    if exit_code == ABORTED_BY_USER and stop_requested() is not None:
        raise ProductionStopped()
    if exit_code != 0:
        raise InspireProductionError(exit_code)


def write_batch_file(path: str, command_lines: List[List[str]]) -> None:
    """Joins each command list into one line and writes them to `path`, one
    command per line - the `-multiple` batch file InspireCLI reads (used by
    `runner.generate`). Written atomically so InspireCLI never reads a
    half-written file.
    """
    text = "\n".join(" ".join(line) for line in command_lines if line)
    atomic_write_text(Path(path), text)


# ------------------------------------------------------------ workflow info

# The line before the outputs list in InspireCLI's "<wfd> -h" text.
OUTPUTS_HEADER = "Outputs:"


@dataclass(frozen=True)
class WorkflowOutput:
    """One entry of the "Outputs:" list InspireCLI prints for `<wfd> -h`."""

    name: str  # e.g. "Print_PS" - exactly what goes into outputs[].moduleName
    kind: str  # e.g. "Output" or "Data Output"


class WorkflowInspectError(Exception):
    """InspireCLI could not be run, timed out, or printed no "Outputs:" list."""


def _parse_output_line(line: str) -> Optional[WorkflowOutput]:
    """`Print_PS (Output)` / `JsonTransDataOutput (Data Output)` -> name and
    kind; None for any other line. Plain string checks instead of a regex
    (a "name, spaces, (kind)" pattern backtracks badly on long lines)."""
    open_at = line.rfind("(")
    if not line.endswith(")") or open_at < 1 or not line[open_at - 1].isspace():
        return None
    name, kind = line[:open_at].strip(), line[open_at + 1:-1].strip()
    if not name or ")" in kind or not kind.endswith("Output"):
        return None
    return WorkflowOutput(name, kind)


def parse_workflow_outputs(help_text: str) -> List[WorkflowOutput]:
    """Extracts the module outputs from InspireCLI's `-h` text.

    The list starts after a line that is exactly `Outputs:` and runs until
    the first blank (or non-matching) line. The trailing `(Output)` /
    `(Data Output)` marker is stripped from the name, so `Print_PS (Output)`
    becomes `Print_PS` - the value `-o` expects.
    """
    outputs: List[WorkflowOutput] = []
    in_section = False
    for raw_line in help_text.splitlines():
        line = raw_line.strip()
        if not in_section:
            in_section = line == OUTPUTS_HEADER
            continue
        if not line:
            if outputs:
                break
            continue
        output = _parse_output_line(line)
        if output is None:
            break
        outputs.append(output)
    return outputs


def build_help_command(inspire_path: str, wfd_path: str, icm: IcmConfig) -> List[str]:
    """`InspireCLI.exe [-icm...] <wfd> -h` - the same form as running it by
    hand. Passed to subprocess as a list (no shell), so no extra quoting."""
    return [inspire_path, *_icm_args(icm), icm_location_path(wfd_path, icm), "-h"]


@dataclass(frozen=True)
class WorkflowInput:
    """One `-dif<name> Location` workflow parameter from `<wfd> -h` - i.e. a
    Data Input / script file the workflow reads, settable as parameters.inputs."""

    name: str  # e.g. "PostFunction" (the part after -dif) - the parameters.inputs key
    kind: str  # InspireCLI's description line, e.g. "Script file" / "Input data file"


@dataclass(frozen=True)
class WorkflowParamInput:
    """One ParamInput parameter from `<wfd> -h`, e.g. `-jobNameParamInput1 String`
    followed by the indented label `JobName`."""

    command: str  # "jobName"     -> paramInputs[].command
    module: str  # "ParamInput1"  -> paramInputs[].moduleName
    type: str  # "String" / "Real" / "" (InspireCLI omits it for some fields)
    label: str  # "JobName" - the field's Param Label, for display only


@dataclass(frozen=True)
class WorkflowCacher:
    """One DataCacher module from `<wfd> -h`: a `-usecache<name> Bool` flag
    (its `-dif<name> Location` is the .tsd cache file, not a data input)."""

    name: str  # e.g. "DataCacher9GovWfd" -> parameters.cachers[].name
    label: str  # InspireCLI's description, e.g. "Use DataCacherDataCacher9"


@dataclass(frozen=True)
class WorkflowExternal:
    """One External Workflow module from `<wfd> -h`: `-extwfd<name> Location`
    ("External workflow") - the child .wfd it loads can be replaced per run."""

    name: str  # e.g. "CrlWfd" (the part after -extwfd) - parameters.externalWorkflows key


@dataclass(frozen=True)
class WorkflowInfo:
    """What one `InspireCLI <wfd> -h` run tells us about a workflow."""

    inputs: List[WorkflowInput]
    outputs: List[WorkflowOutput]
    param_inputs: List[WorkflowParamInput] = field(default_factory=list)
    cachers: List[WorkflowCacher] = field(default_factory=list)
    external_workflows: List[WorkflowExternal] = field(default_factory=list)


# "-difPostFunction Location" -> "PostFunction". Only the -dif prefix counts:
# -diUseRangeForProduction..., -diStartRecord... etc. are not inputs.
_DIF_LINE = re.compile(r"^-dif(?P<name>\S+)(?:\s+\S+)?$")


def _workflow_parameter_lines(help_text: str) -> Iterator[Tuple[str, Optional[str]]]:
    """Yields `(flag line, description)` for each entry of the "Workflow
    parameters:" list - a `-flag Type` line followed by an optional indented
    description line."""
    in_section = False
    pending: Optional[str] = None
    for raw_line in help_text.splitlines():
        line = raw_line.strip()
        if not in_section:
            in_section = line == "Workflow parameters:"
            continue
        if line == OUTPUTS_HEADER:
            break
        if not line:
            continue
        if raw_line[:1] in (" ", "\t"):  # indented: description of the flag above
            if pending is not None:
                yield pending, line
                pending = None
            continue
        if pending is not None:
            yield pending, None
        pending = line
    if pending is not None:
        yield pending, None


# "-usecacheDataCacher9GovWfd Bool" -> "DataCacher9GovWfd"
_USECACHE_LINE = re.compile(r"^-usecache(?P<name>\S+)(?:\s+\S+)?$")


def parse_workflow_cachers(help_text: str) -> List[WorkflowCacher]:
    """Extracts the DataCacher modules (`-usecache<name>` flags)."""
    cachers: List[WorkflowCacher] = []
    for flag_line, description in _workflow_parameter_lines(help_text):
        match = _USECACHE_LINE.match(flag_line)
        if match is not None:
            cachers.append(WorkflowCacher(match["name"], description or ""))
    return cachers


# "-extwfdCrlWfd Location" -> "CrlWfd"
_EXTWFD_LINE = re.compile(r"^-extwfd(?P<name>\S+)(?:\s+\S+)?$")


def parse_workflow_external_workflows(help_text: str) -> List[WorkflowExternal]:
    """Extracts the External Workflow modules (`-extwfd<name>` flags)."""
    externals: List[WorkflowExternal] = []
    for flag_line, _description in _workflow_parameter_lines(help_text):
        match = _EXTWFD_LINE.match(flag_line)
        if match is not None:
            externals.append(WorkflowExternal(match["name"]))
    return externals


def parse_workflow_inputs(help_text: str) -> List[WorkflowInput]:
    """Extracts the `-dif<name>` entries of the "Workflow parameters:" list.

    Each parameter is a `-flag Type` line followed by an indented description
    line ("Script file", "Input data file", ...), which becomes `kind`.
    A DataCacher's `-dif<name>` (its .tsd cache file - the same name as a
    `-usecache<name>` flag) is not a data input and is left out: it belongs
    to the Cacher section (`parse_workflow_cachers`).
    """
    cacher_names = {c.name for c in parse_workflow_cachers(help_text)}
    inputs: List[WorkflowInput] = []
    for flag_line, description in _workflow_parameter_lines(help_text):
        match = _DIF_LINE.match(flag_line)
        if match is not None and match["name"] not in cacher_names:
            inputs.append(WorkflowInput(match["name"], description or ""))
    return inputs


_PARAM_LINE = re.compile(r"^-(?P<flag>\S+)(?:\s+(?P<type>\S+))?$")
# Team convention: ParamInput modules are named ParamInput<N> (ClassName + number).
_DEFAULT_PARAM_MODULE = re.compile(r"^(?P<command>.+?)(?P<module>ParamInput\d*)$")


def _split_param_flag(flag: str, module_names: List[str]) -> Optional[tuple]:
    """`jobNameParamInput1` -> ("jobName", "ParamInput1"). The CLI flag is
    `-<command><moduleName>` with nothing between the two, so the split needs
    to know the module name: modules already used in config.yaml are tried
    first (longest first, so a custom name like "Params2" works too), then
    the standard `ParamInput<N>` name."""
    for module in module_names:
        if flag.endswith(module) and len(flag) > len(module):
            return flag[: -len(module)], module
    match = _DEFAULT_PARAM_MODULE.match(flag)
    if match is None:
        return None
    return match["command"], match["module"]


def parse_workflow_param_inputs(help_text: str, module_names: Iterable[str] = ()) -> List[WorkflowParamInput]:
    """Extracts ParamInput parameters from the "Workflow parameters:" list.

    Only flags ending in a ParamInput module name count - `-dif...` inputs,
    `-dof...` file modifiers and per-module options like
    `-useerrorrecoveringLayout1` are skipped. `module_names` adds module
    names beyond the standard `ParamInput<N>` (e.g. the ones in config.yaml).
    """
    modules = sorted({m.strip() for m in module_names if m and m.strip()}, key=len, reverse=True)
    params: List[WorkflowParamInput] = []
    for flag_line, label in _workflow_parameter_lines(help_text):
        match = _PARAM_LINE.match(flag_line)
        split = None if match is None else _split_param_flag(match["flag"], modules)
        if match is not None and split is not None:
            params.append(WorkflowParamInput(split[0], split[1], match["type"] or "", label or ""))
    return params

def read_workflow_info(
    inspire_path: str,
    wfd_path: str,
    icm: IcmConfig,
    timeout_seconds: float = 180.0,
    param_modules: Iterable[str] = (),
) -> WorkflowInfo:
    """Asks InspireCLI to describe `wfd_path` (`-h`) once and returns its
    `-dif` inputs, ParamInputs, DataCachers and module outputs.

    Logging into ICM and opening a large workflow can take a while, hence the
    generous default timeout - but it is bounded, so a hung InspireCLI can
    never leave the GUI's "Read from .wfd" buttons stuck forever.

    Raises WorkflowInspectError with InspireCLI's own last lines of output
    when no "Outputs:" list could be found (wrong path, ICM login failed,
    license problem, ...) - every workflow InspireCLI could open has one. The
    command line itself is never logged or put in the error, because it
    contains the ICM password.
    """
    command = build_help_command(inspire_path, wfd_path, icm)
    log.info("Reading workflow info: %s", wfd_path)
    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout_seconds,
            check=False,
            **_no_window_kwargs(),
        )
    except subprocess.TimeoutExpired as e:
        raise WorkflowInspectError(f"InspireCLI did not finish within {timeout_seconds:g}s.") from e
    except OSError as e:
        raise WorkflowInspectError(f"Could not start InspireCLI ({inspire_path}): {e}") from e

    output_text = decode_console_text(completed.stdout or b"")
    outputs = parse_workflow_outputs(output_text)
    if not outputs:
        tail = "\n".join(output_text.strip().splitlines()[-15:]) or "(no output)"
        raise WorkflowInspectError(
            f"No 'Outputs:' list in InspireCLI's response (exit code {completed.returncode}).\n{tail}"
        )
    return WorkflowInfo(
        inputs=parse_workflow_inputs(output_text),
        outputs=outputs,
        param_inputs=parse_workflow_param_inputs(output_text, param_modules),
        cachers=parse_workflow_cachers(output_text),
        external_workflows=parse_workflow_external_workflows(output_text),
    )
