"""config.yaml tree <-> the flat values a config form shows.

A screen keeps one widget per field key below (``"icm.server"``,
``"parameters.outputs"``, ...). `fields_from_tree` gives every key a value
to show - defaults for keys a config does not have yet - and
`tree_from_fields` turns the values the user edited back into the tree that
is saved, keeping every section the form does not show exactly as loaded.

Both directions are written once here so the CustomTkinter and the Qt
screens cannot disagree about a default or about which values are trimmed.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, Tuple

from ..app_config import ENGINE_INSPIRE_CLI, ENGINES

# Text fields, in form order. Values are shown as strings and trimmed on the
# way back - except passwords (PASSWORD_FIELDS), kept exactly as typed.
TEXT_FIELDS: Tuple[str, ...] = (
    "settings.inspireLog",
    "settings.commandLine",
    "settings.temp",
    "settings.template",
    "tools.inspireCLI",
    "tools.inspirePSCLI",
    "app.jobTimeoutMinutes",
    "path.input",
    "path.output",
    "path.jobConfig",
    "icm.server",
    "icm.user",
    "icm.password",
    "icm.approvalState",
    "icm.preferredBranches",
    "database.driver",
    "database.server",
    "database.db",
    "database.user",
    "database.password",
)
PASSWORD_FIELDS: Tuple[str, ...] = ("icm.password", "database.password")
CHECK_FIELDS: Tuple[str, ...] = (
    "settings.enabled",
    "path.readSubFolders",
    "icm.useIcm",
    "icm.strictBranch",
    "externalToolsEnabled",
)
ENGINE_FIELD = "app.defaultProcessType"
# Row-list editors: field key -> the value type it holds.
LIST_FIELDS: Dict[str, type] = {
    "parameters.cachers": list,
    "parameters.inputs": dict,
    "parameters.externalWorkflows": dict,
    "parameters.paramInputs": list,
    "parameters.outputs": list,
    "externalTools": list,
    "formatters": list,
}
DEFAULT_PREFERRED_BRANCHES = "Main"

# (value, "icm.password") -> what the form shows (see ConfigDocument.reveal).
Reveal = Callable[[str, str], str]


def _section(tree: Dict[str, Any], name: str) -> Dict[str, Any]:
    return tree.get(name) or {}


def _timeout_text(value: Any) -> str:
    return "" if value in (None, 0, "0") else str(value)


def fields_from_tree(raw: Dict[str, Any], reveal: Reveal = lambda value, _key: value) -> Dict[str, Any]:
    """Every field key -> the value to show. `reveal` turns a stored
    (possibly encrypted) password into what the form shows."""
    settings, tools, app = _section(raw, "settings"), _section(raw, "tools"), _section(raw, "app")
    path, icm, database = _section(raw, "path"), _section(raw, "icm"), _section(raw, "database")
    parameters = _section(raw, "parameters")
    engine = app.get("defaultProcessType", ENGINE_INSPIRE_CLI)
    return {
        # Defaults keep a config saved before an option existed behaving as it always did.
        "settings.enabled": bool(settings.get("enabled", True)),
        "settings.inspireLog": settings.get("inspireLog", ""),
        "settings.commandLine": settings.get("commandLine", ""),
        "settings.temp": settings.get("temp", ""),
        "settings.template": settings.get("template", ""),
        "tools.inspireCLI": tools.get("inspireCLI", ""),
        "tools.inspirePSCLI": tools.get("inspirePSCLI", ""),
        ENGINE_FIELD: engine if engine in ENGINES else ENGINE_INSPIRE_CLI,
        "app.jobTimeoutMinutes": _timeout_text(app.get("jobTimeoutMinutes")),
        "path.input": path.get("input", ""),
        "path.readSubFolders": bool(path.get("readSubFolders")),
        "path.output": path.get("output", ""),
        "path.jobConfig": path.get("jobConfig", ""),
        "icm.useIcm": bool(icm.get("useIcm", True)),
        "icm.server": icm.get("server", ""),
        "icm.user": icm.get("user", ""),
        "icm.password": reveal(icm.get("password", ""), "icm.password"),
        "icm.approvalState": icm.get("approvalState", ""),
        "icm.preferredBranches": icm.get("preferredBranches", DEFAULT_PREFERRED_BRANCHES),
        "icm.strictBranch": icm.get("strictBranch") is True,
        "database.driver": database.get("driver", ""),
        "database.server": database.get("server", ""),
        "database.db": database.get("db", ""),
        "database.user": database.get("user", ""),
        "database.password": reveal(database.get("password", ""), "database.password"),
        "parameters.cachers": parameters.get("cachers") or [],
        "parameters.inputs": parameters.get("inputs") or {},
        "parameters.externalWorkflows": parameters.get("externalWorkflows") or {},
        "parameters.paramInputs": parameters.get("paramInputs") or [],
        "parameters.outputs": parameters.get("outputs") or [],
        # Only an explicit `true` runs External Tools (same as AppConfig.from_dict).
        "externalToolsEnabled": raw.get("externalToolsEnabled") is True,
        "externalTools": raw.get("externalTools") or [],
        "formatters": raw.get("formatters") or [],
    }


def tree_from_fields(raw: Dict[str, Any], fields: Dict[str, Any]) -> Dict[str, Any]:
    """The tree to save: `raw` (as loaded) with every section the form edits
    rebuilt from `fields`. Sections and `app` keys the form does not show
    are kept. Key order matches what earlier versions wrote, so a Save
    without edits leaves config.yaml unchanged."""

    def text(key: str) -> str:
        return str(fields.get(key) or "").strip()

    def check(key: str) -> bool:
        return bool(fields.get(key))

    result: Dict[str, Any] = dict(raw)
    result["settings"] = {
        "enabled": check("settings.enabled"),
        "inspireLog": text("settings.inspireLog"),
        "commandLine": text("settings.commandLine"),
        "temp": text("settings.temp"),
        "template": text("settings.template"),
    }
    result["tools"] = {"inspireCLI": text("tools.inspireCLI"), "inspirePSCLI": text("tools.inspirePSCLI")}
    result["app"] = {**_section(raw, "app"), "defaultProcessType": fields.get(ENGINE_FIELD) or ENGINE_INSPIRE_CLI}
    timeout = text("app.jobTimeoutMinutes")
    if timeout:
        # Kept as typed when not a number - config validation reports it on Save/Generate.
        result["app"]["jobTimeoutMinutes"] = int(timeout) if timeout.isdigit() else timeout
    else:
        result["app"].pop("jobTimeoutMinutes", None)
    result["formatters"] = fields.get("formatters") or []
    result["path"] = {
        "input": text("path.input"),
        "readSubFolders": check("path.readSubFolders"),
        "output": text("path.output"),
        "jobConfig": text("path.jobConfig"),
    }
    result["icm"] = {
        "useIcm": check("icm.useIcm"),
        "server": text("icm.server"),
        "user": text("icm.user"),
        "password": fields.get("icm.password") or "",
        "approvalState": text("icm.approvalState"),
        "preferredBranches": text("icm.preferredBranches") or DEFAULT_PREFERRED_BRANCHES,
        "strictBranch": check("icm.strictBranch"),
    }
    result["database"] = {
        "driver": text("database.driver"),
        "server": text("database.server"),
        "db": text("database.db"),
        "user": text("database.user"),
        "password": fields.get("database.password") or "",
    }
    result["parameters"] = {
        "cachers": fields.get("parameters.cachers") or [],
        "inputs": fields.get("parameters.inputs") or {},
        "externalWorkflows": fields.get("parameters.externalWorkflows") or {},
        "paramInputs": fields.get("parameters.paramInputs") or [],
        "outputs": fields.get("parameters.outputs") or [],
    }
    result["externalToolsEnabled"] = check("externalToolsEnabled")
    result["externalTools"] = fields.get("externalTools") or []
    return result
