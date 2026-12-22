"""Port of `config/ConfigLoader.kt`.

Loads `config.yaml` into an `AppConfig`. The original Groovy version used
`ConfigSlurper`, which both read the file *and* executed it as Groovy code -
that is how `"${path.input}"` referring to another config value worked, but it
also meant a config file could contain arbitrary executable Groovy. The Kotlin
port (and this one) replaced that with plain, non-executable YAML plus a small
`${a.b.c}` placeholder resolver that runs *before* the raw YAML tree is turned
into `AppConfig`, so nothing downstream needs to know placeholders ever existed.
"""

from __future__ import annotations

import copy
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml

from .app_config import CONFIG_FILE_NAME, AppConfig
from .encryption import EncryptionKeyError, decrypt, is_encrypted, load_secret_key, secret_key_path_for

_PLACEHOLDER = re.compile(r"\$\{(\w+(?:\.\w+)*)\}", re.ASCII)


class ConfigNotFoundError(Exception):
    def __init__(self, tried_paths: List[Path]) -> None:
        tried = "\n".join(f"  - {p.resolve()}" for p in tried_paths)
        super().__init__(f"Configuration file not found. Tried, in order:\n{tried}")


class ConfigPlaceholderError(Exception):
    def __init__(self, placeholder: str, in_string: str) -> None:
        super().__init__(
            f'Could not resolve ${{{placeholder}}} in config value "{in_string}" - '
            f"check that '{placeholder}' exists earlier in config.yaml."
        )


def resolve_config_file(explicit_path: Optional[str]) -> Path:
    """Same four-location fallback search the Groovy/Kotlin versions used:
    current working directory in front, then a few likely alternates (for
    "double-clicked the .bat/.exe from somewhere else" cases).

    Used by the GUI only. An explicit path (a path chosen in the GUI) always
    wins when given and it exists. The CLI does not search: it needs a path
    (`cli.main`).
    """
    if explicit_path:
        explicit = Path(explicit_path)
        if explicit.exists():
            return explicit
        print(f"WARNING: config path given does not exist: {explicit.resolve()}")
        print("         falling back to the default search locations below.")

    cwd = Path.cwd()
    candidates = [
        cwd / "config" / CONFIG_FILE_NAME,
        cwd / CONFIG_FILE_NAME,
        Path("config") / CONFIG_FILE_NAME,
        Path(CONFIG_FILE_NAME),
    ]

    for candidate in candidates:
        if candidate.exists():
            return candidate

    raise ConfigNotFoundError(candidates)


# Computed placeholders - not keys of config.yaml, derived from it.
ICM_LOCATION_PLACEHOLDER = "icm.location"


def _computed(root: dict, dotted_path: str) -> Optional[str]:
    if dotted_path == ICM_LOCATION_PLACEHOLDER:
        # Imported here: inspire_service is the heavier module and doesn't need config_loader.
        from .inspire_service import icm_location_placeholder

        icm = root.get("icm") or {}
        return icm_location_placeholder(
            str(icm.get("preferredBranches", "Main") or ""),
            str(icm.get("approvalState", "") or ""),
            use_icm=bool(icm.get("useIcm", True)),
            strict_branch=icm.get("strictBranch") is True,
        )
    return None


def _lookup(root: dict, dotted_path: str) -> Optional[str]:
    computed = _computed(root, dotted_path)
    if computed is not None:
        return computed
    current: Any = root
    for segment in dotted_path.split("."):
        if not isinstance(current, dict) or segment not in current:
            return None
        current = current[segment]
    return None if current is None else str(current)


def _resolve_placeholders(node: Any, root: dict) -> Any:
    """Walks the raw YAML tree and replaces every `${a.b.c}` placeholder found
    inside a string value with the value at that dotted path in `root` (also as
    a string). Recurses into nested dicts and lists; leaves every other value
    type untouched.

    Deliberately simple: no multi-pass resolution (a placeholder cannot itself
    point at a value that still contains another placeholder) and no cycle
    detection - the real config never needs that.
    """
    if isinstance(node, dict):
        return {k: _resolve_placeholders(v, root) for k, v in node.items()}
    if isinstance(node, list):
        return [_resolve_placeholders(v, root) for v in node]
    if isinstance(node, str):

        def _replace(match: "re.Match[str]") -> str:
            path = match.group(1)
            value = _lookup(root, path)
            if value is None:
                raise ConfigPlaceholderError(path, node)
            return value

        return _PLACEHOLDER.sub(_replace, node)
    return node


def _decrypt_secrets_in_raw_tree(raw_tree: dict, file: Path) -> None:
    """Decrypts `icm.password` / `database.password` *directly in the raw YAML
    tree, in place*, before `_resolve_placeholders` runs - not after
    `AppConfig` is built.

    That ordering matters: this config supports things like

        parameters:
          paramInputs:
            - moduleName: ParamInput1
              command: dbPwd
              value: "${database.password}"

    (passing the DB password to InspireCLI as a `-dbPwd...` flag). Placeholder
    substitution (`${a.b.c}` -> the value at that path) happens by looking
    values up straight out of this raw tree - if decryption ran afterwards
    (on the typed `AppConfig`, as an earlier version of this function did),
    `${database.password}` would resolve to the literal `ENC:...` ciphertext
    string instead of the real password, because at substitution time the
    tree still held the encrypted value. Decrypting here first means every
    `${icm.password}` / `${database.password}` reference anywhere in the file
    - not just the `icm.password`/`database.password` fields themselves -
    sees the real plaintext.

    A config.yaml that has never been encrypted (plain values, no `ENC:`
    prefix on either field) round-trips through this completely unchanged and
    needs no key file at all - this only ever raises when it actually has to.
    """
    icm = raw_tree.get("icm") or {}
    database = raw_tree.get("database") or {}
    icm_password = icm.get("password")
    database_password = database.get("password")

    if not is_encrypted(icm_password) and not is_encrypted(database_password):
        return

    key_path = secret_key_path_for(file)
    key = load_secret_key(key_path)
    if key is None:
        raise EncryptionKeyError(
            f"{file} has encrypted values but no secret key file was found at: {key_path}\n"
            "Put the secret.key file used to encrypt it there before loading/generating."
        )

    if is_encrypted(icm_password):
        icm["password"] = decrypt(icm_password, key)
    if is_encrypted(database_password):
        database["password"] = decrypt(database_password, key)


JOB_CONFIG_PLACEHOLDER = "${path.jobConfig}"


def resolve_value(value: str, raw_tree: dict) -> str:
    """Resolves `${a.b.c}` placeholders in a single string against
    `raw_tree`; returns `value` unchanged if a placeholder can't be resolved
    (callers use this for convenience features, never for generation)."""
    try:
        return _resolve_placeholders(value, raw_tree)
    except ConfigPlaceholderError:
        return value


def to_placeholder_path(selected: str, base_dir: str, placeholder: str = JOB_CONFIG_PLACEHOLDER) -> str:
    """Turns a picked file into the form config.yaml uses.

    A file inside `base_dir` (the resolved `path.jobConfig`) becomes
    `${path.jobConfig}/<relative path>` - so the config keeps working when
    jobConfig is moved or the config is copied to another machine. A file
    anywhere else is kept as its absolute path. Forward slashes either way,
    matching the rest of config.yaml. Comparison is case-insensitive on
    Windows (os.path.normcase) but the original spelling is kept.
    """
    abs_selected = os.path.abspath(selected)
    if not base_dir.strip():
        return Path(abs_selected).as_posix()
    abs_base = os.path.abspath(base_dir).rstrip("\\/")
    prefix = os.path.normcase(abs_base) + os.sep
    if not os.path.normcase(abs_selected).startswith(prefix):
        return Path(abs_selected).as_posix()
    relative = abs_selected[len(abs_base) + 1:].replace("\\", "/")
    return f"{placeholder}/{relative}"


# Sections a "New Config" carries over from the current one (machine/server
# settings); everything workflow-specific starts empty.
NEW_CONFIG_COPIED_SECTIONS = ("tools", "settings", "path", "icm", "database")


def new_config_tree(current: Dict[str, Any]) -> Dict[str, Any]:
    """Raw tree for the GUI's "New Config" button: deep copies of
    Tools / Settings / Path / ICM / Database (and the hidden `app` metadata)
    from `current`, with Cacher / Inputs / Param Inputs / Outputs / External
    Tools left empty for the user to fill in. `current` is not modified."""
    tree: Dict[str, Any] = {}
    if "app" in current:
        tree["app"] = copy.deepcopy(current["app"])
    for section in NEW_CONFIG_COPIED_SECTIONS:
        tree[section] = copy.deepcopy(current.get(section) or {})
    tree["parameters"] = {"cachers": [], "inputs": {}, "externalWorkflows": {}, "paramInputs": [], "outputs": []}
    tree["externalToolsEnabled"] = False
    tree["externalTools"] = []
    # Formatters describe the environment (which IPS servers), not the job -
    # copied like Tools / ICM.
    tree["formatters"] = copy.deepcopy(current.get("formatters") or [])
    return tree


def config_from_raw_tree(raw_tree: dict) -> AppConfig:
    """Builds an AppConfig from an in-memory raw tree - e.g. the GUI's
    current, possibly unsaved form - resolving `${a.b.c}` placeholders the
    same way `load()` does. Passwords must already be plaintext (the GUI form
    holds them decrypted). Raises ConfigPlaceholderError / ConfigFieldError.
    """
    return AppConfig.from_dict(_resolve_placeholders(raw_tree, raw_tree))


def load(file: Path) -> AppConfig:
    with open(file, encoding="utf-8") as f:
        raw_tree = yaml.safe_load(f) or {}
    _decrypt_secrets_in_raw_tree(raw_tree, file)
    resolved = _resolve_placeholders(raw_tree, raw_tree)
    return AppConfig.from_dict(resolved)


def load_with_input_override(file: Path, input_override: str) -> AppConfig:
    """Same as `load()`, but `path.input` in the raw tree is replaced with
    `input_override` *before* placeholder resolution runs - so every
    `${path.input}` reference anywhere else in the file (a `-dif` input path,
    a `.job` config path, `settings.temp`, anything) resolves against
    `input_override` instead of the file's own `path.input` value.

    This is what powers the "Read sub folders" option (Settings > Path in the
    GUI, `path.readSubFolders` in config.yaml): `runner.generate()` calls this
    once per immediate subfolder of Input dir, so each pass sees
    `${path.input}` as that subfolder - see runner.py for the loop.
    """
    with open(file, encoding="utf-8") as f:
        raw_tree = yaml.safe_load(f) or {}
    raw_tree = dict(raw_tree)
    raw_tree["path"] = dict(raw_tree.get("path") or {})
    raw_tree["path"]["input"] = input_override
    _decrypt_secrets_in_raw_tree(raw_tree, file)
    resolved = _resolve_placeholders(raw_tree, raw_tree)
    return AppConfig.from_dict(resolved)
