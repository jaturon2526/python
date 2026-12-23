"""Port of `config/AppConfig.kt`.

Typed representation of `config/config.yaml`. In the Kotlin version, Jackson's
`@JsonIgnoreProperties(ignoreUnknown = true)` on every data class means an old
config file with an extra/typo'd field logs nothing and fails nothing at parse
time. `_from_dict()` below reproduces that: unknown keys in the YAML are simply
ignored, and every field with a Python default behaves like the Kotlin
constructor default. A field with *no* default (e.g. `Settings.template`) is
required, exactly like a non-null Kotlin constructor parameter with no default -
`_require()` raises a clear `ConfigFieldError` instead of a raw KeyError so the
failure reads like Jackson's "missing required field" error rather than a stack
trace.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


class ConfigFieldError(Exception):
    """Raised when a required field is missing from a config.yaml section."""


CONFIG_FILE_NAME = "config.yaml"
_PARAM_INPUTS = "parameters.paramInputs[]"


def _require(section: Dict[str, Any], key: str, path: str) -> Any:
    if key not in section or section[key] is None:
        raise ConfigFieldError(f"Missing required field '{key}' in '{path}' section of config.yaml")
    return section[key]


@dataclass
class Settings:
    inspire_log: str  # YAML: inspireLog - directory that receives InspireCLI's own -l run log
    command_line: str  # YAML: commandLine - where the generated -multiple batch file is written
    temp: str  # InspireCLI -tempdir
    template: str  # Path/VCS-URI of the .wfd workflow to run
    # "Enable InspireCLI generation" checkbox (Settings section in the GUI) -
    # defaults to True so a config.yaml saved before this option existed keeps
    # generating exactly like before, zero behaviour change. Set to False when
    # the user only wants to run externalTools (e.g. testing/tweaking those
    # without touching InspireCLI at all) - see runner.generate(), which skips
    # the whole batch-build-and-run-InspireCLI step entirely when this is off.
    enabled: bool = True

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Settings":
        return Settings(
            inspire_log=_require(d, "inspireLog", "settings"),
            command_line=_require(d, "commandLine", "settings"),
            temp=_require(d, "temp", "settings"),
            template=_require(d, "template", "settings"),
            enabled=bool(d.get("enabled", True)),
        )


@dataclass
class ToolsConfig:
    inspire_cli: str  # YAML: inspireCLI
    # YAML: inspirePSCLI - InspirePSCLI.exe, the Inspire Production Server
    # console client. Only needed when app.defaultProcessType is InspirePSCLI;
    # absent in every config saved before that engine existed.
    inspire_pscli: str = ""

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "ToolsConfig":
        return ToolsConfig(
            inspire_cli=_require(d, "inspireCLI", "tools"),
            inspire_pscli=d.get("inspirePSCLI", "") or "",
        )


ENGINE_INSPIRE_CLI = "InspireCLI"
ENGINE_INSPIRE_PSCLI = "InspirePSCLI"
ENGINES = (ENGINE_INSPIRE_CLI, ENGINE_INSPIRE_PSCLI)

# File name each Tools path must point to - picking the other console (they
# sit side by side in the Inspire Designer folder) fails in confusing ways.
INSPIRE_CLI_EXE = "InspireCLI.exe"
INSPIRE_PSCLI_EXE = "InspirePSCLI.exe"


def wrong_executable(path: str, expected_name: str) -> str:
    """"" when `path` is (case-insensitively) a file named `expected_name`,
    otherwise a message saying so. Only the name is checked, not existence.
    Windows and / separators both count, and the name may leave out ".exe"
    (the Linux InspireCLI / InspirePSCLI have no extension)."""
    name = path.strip().replace("\\", "/").rsplit("/", 1)[-1]
    expected = expected_name.lower()
    if name.lower() in (expected, expected.removesuffix(".exe")):
        return ""
    return f"Expected {expected_name}, got {name or '(empty)'}"


@dataclass
class AppMeta:
    # YAML: defaultProcessType - which engine Generate runs: InspireCLI (local
    # InspireCLI.exe, the default) or InspirePSCLI (jobs sent to the Inspire
    # Production Server instances listed under `formatters`).
    default_process_type: str = ENGINE_INSPIRE_CLI
    encoding: str = "UTF-8"
    # YAML: jobTimeoutMinutes - InspirePSCLI engine only: a job running longer
    # than this has its InspirePSCLI client ended and is reported as timed
    # out. 0 / absent = no limit.
    job_timeout_minutes: int = 0

    @staticmethod
    def from_dict(d: Optional[Dict[str, Any]]) -> "AppMeta":
        d = d or {}
        engine = d.get("defaultProcessType", ENGINE_INSPIRE_CLI)
        if engine not in ENGINES:
            raise ConfigFieldError(
                f"app.defaultProcessType must be one of {', '.join(ENGINES)} - got {engine!r}"
            )
        return AppMeta(
            default_process_type=engine,
            encoding=d.get("encoding", "UTF-8"),
            job_timeout_minutes=_int_field(d, "jobTimeoutMinutes", "app", 0, 0) or 0,
        )

    @property
    def uses_pscli(self) -> bool:
        return self.default_process_type == ENGINE_INSPIRE_PSCLI

    @property
    def job_timeout_seconds(self) -> Optional[float]:
        return self.job_timeout_minutes * 60.0 if self.job_timeout_minutes else None


DEFAULT_IPS_PORT = 30354  # InspireProductionServer's default -p
DEFAULT_IPS_MAX_THREADS = 4


def _int_field(d: Dict[str, Any], key: str, path: str, default: Optional[int], minimum: int) -> Optional[int]:
    raw = d.get(key)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ConfigFieldError(f"'{key}' in '{path}' must be a whole number - got {raw!r}") from None
    if value < minimum:
        raise ConfigFieldError(f"'{key}' in '{path}' must be at least {minimum} - got {value}")
    return value


@dataclass
class FormatterConfig:
    """One Inspire Production Server instance (`formatters[]` in YAML) that
    InspirePSCLI can send jobs to. `max_threads` should match the instance's
    own -threadcount: it is how many jobs this program keeps running there at
    once. `http_port` is the instance's -httpport (started with
    -enablehttpconnections) - used for /isready and /metrics; without it the
    instance can only be checked with `InspirePSCLI -api ping`."""

    name: str
    host: str
    port: int = DEFAULT_IPS_PORT
    http_port: Optional[int] = None
    max_threads: int = DEFAULT_IPS_MAX_THREADS
    enabled: bool = True

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "FormatterConfig":
        path = "formatters[]"
        host = str(_require(d, "host", path)).strip()
        if not host:
            raise ConfigFieldError("Missing required field 'host' in 'formatters[]' section of config.yaml")
        return FormatterConfig(
            name=str(d.get("name") or "").strip() or host,
            host=host,
            port=_int_field(d, "port", path, DEFAULT_IPS_PORT, 1),
            http_port=_int_field(d, "httpPort", path, None, 1),
            max_threads=_int_field(d, "maxThreads", path, DEFAULT_IPS_MAX_THREADS, 1),
            enabled=d.get("enabled", True) is not False,
        )

    @property
    def label(self) -> str:
        return f"{self.name} ({self.host}:{self.port})"


def _check_formatter_names(formatters: List[FormatterConfig]) -> None:
    seen = set()
    for formatter in formatters:
        key = formatter.name.lower()
        if key in seen:
            raise ConfigFieldError(f"Formatter name '{formatter.name}' is used more than once")
        seen.add(key)


@dataclass
class PathsConfig:
    input: str
    output: str
    job_config: str  # YAML: jobConfig
    read_sub_folders: bool = False  # YAML: readSubFolders - see runner.generate()

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "PathsConfig":
        return PathsConfig(
            input=_require(d, "input", "path"),
            output=_require(d, "output", "path"),
            job_config=_require(d, "jobConfig", "path"),
            read_sub_folders=bool(d.get("readSubFolders", False)),
        )


@dataclass
class DatabaseConfig:
    """Kept for schema compatibility with the original config. Not currently read
    anywhere in this codebase - see README "Findings" - presumably consumed by
    another tool sharing the same config file.
    """

    driver: str = ""
    server: str = ""
    db: str = ""
    user: str = ""
    password: str = ""

    @staticmethod
    def from_dict(d: Optional[Dict[str, Any]]) -> "DatabaseConfig":
        d = d or {}
        return DatabaseConfig(
            driver=d.get("driver", ""),
            server=d.get("server", ""),
            db=d.get("db", ""),
            user=d.get("user", ""),
            password=d.get("password", ""),
        )


@dataclass
class IcmConfig:
    server: str
    user: str
    password: str
    approval_state: str = ""  # YAML: approvalState
    preferred_branches: str = "Main"  # YAML: preferredBranches
    use_icm: bool = True  # YAML: useIcm - "Use ICM" checkbox in the GUI, see inspire_service.run_production
    # YAML: strictBranch - branches go into vcs paths as FBNI:<branch> instead
    # of B:<branch>: no silent fallback to Main, an error instead if the file
    # isn't in the branch. Verified on InspireCLI R17 SP5: with B:Develop an
    # External Workflow came back as a different version than the Develop one
    # (message 7880 "... is different"), with FBNI:Develop it matched.
    strict_branch: bool = False

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "IcmConfig":
        return IcmConfig(
            server=_require(d, "server", "icm"),
            user=_require(d, "user", "icm"),
            password=_require(d, "password", "icm"),
            approval_state=d.get("approvalState", ""),
            preferred_branches=d.get("preferredBranches", "Main"),
            # Defaults to True (not False) so a config.yaml written before this
            # option existed - no "useIcm" key at all - keeps using ICM exactly
            # like every version before this feature, with zero behaviour change.
            use_icm=bool(d.get("useIcm", True)),
            strict_branch=d.get("strictBranch") is True,
        )


@dataclass
class ParamInputEntry:
    """One `-<command><moduleName> "<value>"` CLI flag, e.g. `-InputPathParamInput1 "..."`."""

    module_name: str  # YAML: moduleName
    command: str
    value: str

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "ParamInputEntry":
        return ParamInputEntry(
            module_name=_require(d, "moduleName", _PARAM_INPUTS),
            command=_require(d, "command", _PARAM_INPUTS),
            value=_require(d, "value", _PARAM_INPUTS),
        )


@dataclass
class OutputSpec:
    """One output to generate from the workflow. `file_type` is kept as a raw
    string here (matching the YAML) and resolved against OutputFileType /
    DataOutputFileType at the point of use - see `resolve_output_type`.
    """

    module_name: str  # YAML: moduleName
    config: str
    file_type: Optional[str] = None  # YAML: fileType
    filename: Optional[str] = None
    # YAML: dataCodec - `-datacodec` for a Data Output file type (else not sent).
    data_codec: Optional[str] = None

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "OutputSpec":
        return OutputSpec(
            module_name=_require(d, "moduleName", "parameters.outputs[]"),
            config=_require(d, "config", "parameters.outputs[]"),
            file_type=d.get("fileType"),
            filename=d.get("filename"),
            data_codec=str(d.get("dataCodec") or "").strip() or None,
        )


@dataclass
class CacherEntry:
    """One DataCacher module of the workflow. InspireCLI lists it in `-h` as

        -usecache<name> Bool        Use DataCacher...
        -dif<name> Location         Cache file location...

    so a cacher is rendered as `-usecache<name> "true"|"false"`, plus
    `-dif<name> "<path>"` (the .tsd cache file) only while it is enabled.
    """

    name: str  # e.g. "DataCacher9GovWfd" - the part after -usecache / -dif
    enabled: bool = False  # only an explicit `enabled: true` turns the cache on
    path: str = ""  # .tsd cache file
    # YAML: clearBeforeRun - delete the .tsd at the start of every Generate so
    # a run never reuses data cached by an earlier one. Only an explicit
    # `true` turns it on (an older config never starts deleting files).
    clear_before_run: bool = False
    # YAML: waitBeforeParallel - InspirePSCLI only: jobs run one at a time
    # until this cacher's .tsd exists, then in parallel. Which job builds
    # which cache depends on how the workflow is written, so the user marks
    # the caches to wait for. None marked -> the first cache file to appear
    # (see runner._cache_ready_check).
    wait_before_parallel: bool = False

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "CacherEntry":
        name = str(_require(d, "name", "parameters.cachers[]")).strip()
        if not name:
            raise ConfigFieldError("Empty 'name' in 'parameters.cachers[]' section of config.yaml")
        return CacherEntry(
            name=name,
            enabled=d.get("enabled") is True,
            path=str(d.get("path") or "").strip(),
            clear_before_run=d.get("clearBeforeRun") is True,
            wait_before_parallel=d.get("waitBeforeParallel") is True,
        )


@dataclass
class ParametersConfig:
    inputs: Dict[str, str] = field(default_factory=dict)  # `-dif<key> "<value>"` entries
    param_inputs: List[ParamInputEntry] = field(default_factory=list)  # YAML: paramInputs
    outputs: List[OutputSpec] = field(default_factory=list)
    cachers: List[CacherEntry] = field(default_factory=list)  # DataCacher modules
    # YAML: externalWorkflows - `-extwfd<module> "<child .wfd>"` per External
    # Workflow module (the child workflow to load instead of the one saved in
    # the parent). The ICM branch / approval state are added to vcs paths.
    external_workflows: Dict[str, str] = field(default_factory=dict)

    @staticmethod
    def from_dict(d: Optional[Dict[str, Any]]) -> "ParametersConfig":
        d = d or {}
        inputs = dict(d.get("inputs") or {})
        cachers = [CacherEntry.from_dict(x) for x in (d.get("cachers") or [])]
        _check_cacher_names(cachers, inputs)
        return ParametersConfig(
            inputs=inputs,
            param_inputs=[ParamInputEntry.from_dict(x) for x in (d.get("paramInputs") or [])],
            outputs=[OutputSpec.from_dict(x) for x in (d.get("outputs") or [])],
            cachers=cachers,
            external_workflows={
                str(k): str(v or "").strip() for k, v in (d.get("externalWorkflows") or {}).items()
            },
        )


def _check_cacher_names(cachers: List[CacherEntry], inputs: Dict[str, str]) -> None:
    """A cacher's cache file is passed as `-dif<name>`, so the same name in
    Inputs too would put two different -dif<name> flags on one command line."""
    seen = set()
    for cacher in cachers:
        if cacher.name in seen:
            raise ConfigFieldError(f"Cacher '{cacher.name}' is listed more than once in 'parameters.cachers'")
        seen.add(cacher.name)
        if cacher.name in inputs:
            raise ConfigFieldError(
                f"'{cacher.name}' is in both Cacher and Inputs - remove it from Inputs "
                "(the Cacher row already passes its cache file as -dif)"
            )


@dataclass
class ExternalToolSpec:
    """One entry in `externalTools` - an arbitrary program (a .exe, or
    cmd.exe/powershell.exe with its own args) to run after InspireCLI
    finishes generating output. Deliberately *not* part of `parameters`:
    unlike `outputs`, these have nothing to do with what InspireCLI itself
    generates - see runner.generate()'s "External tools" step, which runs
    every one of these, in order, once InspireCLI is done, regardless of
    whether InspireCLI's own run succeeded.
    """

    path: str
    arguments: str = ""
    # YAML: timeoutSeconds - opt-in per-tool safety net (see
    # external_tools.run_external_tool's docstring). None/absent (the
    # default, and every config.yaml saved before this option existed) means
    # unlimited - exactly the old behaviour, unchanged.
    timeout_seconds: Optional[float] = None

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "ExternalToolSpec":
        raw_timeout = d.get("timeoutSeconds")
        timeout_seconds = None
        if raw_timeout not in (None, ""):
            try:
                timeout_seconds = float(raw_timeout)
            except (TypeError, ValueError):
                # Malformed value (e.g. a typo'd non-numeric string) -
                # tolerate it like everywhere else in this file: fall back to
                # "unlimited" rather than failing the whole config load over
                # one bad field.
                timeout_seconds = None
        return ExternalToolSpec(
            path=_require(d, "path", "externalTools[]"),
            arguments=d.get("arguments", "") or "",
            timeout_seconds=timeout_seconds,
        )


@dataclass
class AppConfig:
    settings: Settings
    tools: ToolsConfig
    path: PathsConfig
    icm: IcmConfig
    app: AppMeta = field(default_factory=AppMeta)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    parameters: ParametersConfig = field(default_factory=ParametersConfig)
    # Missing entirely (a config.yaml saved before this feature existed) ->
    # empty list, i.e. "nothing to run" - same zero-behaviour-change-by-
    # default approach as icm.useIcm defaulting to True.
    external_tools: List["ExternalToolSpec"] = field(default_factory=list)
    # "Enable External Tools" checkbox (top of the External Tools section in
    # the GUI). A separate on/off switch from the `externalTools` list itself
    # so a user can keep their tool entries configured but temporarily turn
    # running them off, without having to delete/re-add every row.
    # SECURITY: defaults to False (secure by default). externalTools run
    # arbitrary commands through the OS shell, so a config.yaml that lists
    # tools but never explicitly opted in (key absent) must not execute them.
    # Configs saved by the GUI always write this key, so they are unaffected.
    # See runner._run_external_tools, which logs a warning when skipping.
    external_tools_enabled: bool = False
    # YAML: formatters - Inspire Production Server instances for the
    # InspirePSCLI engine (app.defaultProcessType). Ignored by InspireCLI.
    formatters: List[FormatterConfig] = field(default_factory=list)

    @property
    def enabled_formatters(self) -> List[FormatterConfig]:
        return [f for f in self.formatters if f.enabled]

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "AppConfig":
        return AppConfig(
            settings=Settings.from_dict(_require(d, "settings", CONFIG_FILE_NAME)),
            tools=ToolsConfig.from_dict(_require(d, "tools", CONFIG_FILE_NAME)),
            path=PathsConfig.from_dict(_require(d, "path", CONFIG_FILE_NAME)),
            icm=IcmConfig.from_dict(_require(d, "icm", CONFIG_FILE_NAME)),
            app=AppMeta.from_dict(d.get("app")),
            database=DatabaseConfig.from_dict(d.get("database")),
            parameters=ParametersConfig.from_dict(d.get("parameters")),
            external_tools=[ExternalToolSpec.from_dict(x) for x in (d.get("externalTools") or [])],
            external_tools_enabled=d.get("externalToolsEnabled") is True,
            formatters=_formatters_from(d.get("formatters")),
        )


def _formatters_from(raw: Any) -> List[FormatterConfig]:
    formatters = [FormatterConfig.from_dict(x) for x in (raw or [])]
    _check_formatter_names(formatters)
    return formatters
