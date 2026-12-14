"""The config.yaml a screen has open: where it is, what was loaded, and how
it is saved - with `icm.password` / `database.password` encrypted by the
`secret.key` next to it (see encryption.py).

Moved out of gui.py unchanged in behaviour. Messages for the user go to the
`log` callback; failures a screen shows in a dialog are raised as
`ConfigDocumentError` with the dialog title.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import yaml

from .. import app_state
from ..config_loader import ConfigNotFoundError, new_config_tree, resolve_config_file
from ..encryption import (
    EncryptionKeyError,
    decrypt,
    encrypt,
    generate_secret_key,
    is_encrypted,
    load_secret_key,
    save_secret_key,
    secret_key_path_for,
)
from ..fs_utils import atomic_write_text

LogCallback = Callable[[str, str], None]


class ConfigDocumentError(Exception):
    """A load/save failure to show the user: `title` for the dialog, the
    message as `str(error)`."""

    def __init__(self, title: str, message: str) -> None:
        super().__init__(message)
        self.title = title


class ConfigDocument:
    def __init__(self, log: LogCallback) -> None:
        self.log = log
        self.path: Optional[Path] = None
        self.raw: Dict[str, Any] = {}

    # ----------------------------------------------------------- open

    def startup_path(self) -> Optional[Path]:
        """The config to open when the window starts: the one open last time
        (if it still exists), else config/config.yaml found the usual way."""
        last_path = app_state.load_last_config_path()
        if last_path is not None:
            if last_path.exists():
                return last_path
            self.log(f"Previously used config.yaml no longer found: {last_path}", "WARNING")
        try:
            return resolve_config_file(None)
        except ConfigNotFoundError:
            self.log("No config.yaml found in the current directory. Use 'Open Config...' to pick one.", "WARNING")
            return None

    def load(self, path: Path) -> Dict[str, Any]:
        """Reads `path` (placeholders kept literal) and makes it the open
        config; remembered for the next start."""
        try:
            with open(path, encoding="utf-8") as f:
                raw = yaml.safe_load(f) or {}
        except Exception as e:  # noqa: BLE001 - any read/parse problem is shown the same way
            raise ConfigDocumentError("Failed to load config", str(e)) from e
        self.path, self.raw = path, raw
        app_state.save_last_config_path(path)
        self.log(f"Loaded configuration from: {path}", "INFO")
        return raw

    # ---------------------------------------------------- passwords

    def secret_key(self) -> Optional[str]:
        """`secret.key` next to the open config, or None (encryption not on for it)."""
        if self.path is None:
            return None
        return load_secret_key(secret_key_path_for(self.path))

    def reveal(self, value: str, field_label: str, secret_key: Optional[str]) -> str:
        """What the form shows for a stored password: decrypted when it can
        be, else the stored value with a warning in the log. Never raises: a
        value left untouched is saved back unchanged (encrypt() skips
        anything already encrypted), so nothing is corrupted."""
        if not is_encrypted(value):
            return value
        if secret_key is None:
            self.log(
                f"⚠ {field_label} is encrypted but no secret.key was found next to the config "
                "file - showing the encrypted value as-is.",
                "WARNING",
            )
            return value
        try:
            return decrypt(value, secret_key)
        except Exception as e:  # noqa: BLE001
            self.log(f"⚠ Could not decrypt {field_label}: {e}", "WARNING")
            return value

    @staticmethod
    def has_stray_encrypted_value(data: Dict[str, Any]) -> bool:
        """An `icm.password` / `database.password` is already encrypted.
        With no secret.key next to the config that means the key was lost or
        not copied: a new key could not decrypt it, so none is generated."""
        icm = data.get("icm") or {}
        database = data.get("database") or {}
        return is_encrypted(icm.get("password")) or is_encrypted(database.get("password"))

    def encrypt_sensitive_fields(self, data: Dict[str, Any]) -> None:
        """Encrypts the passwords in `data` in place before saving. No
        secret.key yet: one is generated next to the config - unless a value
        is already encrypted (see has_stray_encrypted_value); then plain
        values stay plain and the stray encrypted one is left as is.
        Raises EncryptionKeyError for an unusable key file."""
        secret_key = self.secret_key()
        if secret_key is None:
            if self.has_stray_encrypted_value(data):
                return
            key_path = secret_key_path_for(self.path)
            secret_key = generate_secret_key()
            save_secret_key(key_path, secret_key)
            self.log(f"🔑 No secret.key found next to this config - generated a new one at: {key_path}", "INFO")

        newly_encrypted = []
        for section, field in (("icm", "icm.password"), ("database", "database.password")):
            values = data.get(section) or {}
            if values.get("password") and not is_encrypted(values["password"]):
                values["password"] = encrypt(values["password"], secret_key)
                newly_encrypted.append(field)
        if newly_encrypted:
            self.log(f"🔒 Encrypted before saving: {', '.join(newly_encrypted)}", "INFO")

    # ----------------------------------------------------------- save

    def save(self, data: Dict[str, Any], path: Optional[Path] = None) -> None:
        """Encrypts the passwords in `data` (in place) and writes it to
        `path` (default: the open config) atomically - a failed write leaves
        the old file intact and the open config unchanged. On success `data`
        is the loaded tree and `path` the open config, remembered for the
        next start."""
        target = path if path is not None else self.path
        if target is None:
            raise ConfigDocumentError("Failed to save config", "No config file chosen.")
        previous_path, self.path = self.path, target  # the secret.key next to the target is used
        try:
            self.encrypt_sensitive_fields(data)
            text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, explicit_start=True)
            atomic_write_text(target, text)
        except EncryptionKeyError as e:
            self.path = previous_path
            raise ConfigDocumentError("Encryption error", str(e)) from e
        except (OSError, yaml.YAMLError) as e:
            self.path = previous_path
            raise ConfigDocumentError("Failed to save config", str(e)) from e
        self.raw = data
        if path is not None:
            app_state.save_last_config_path(path)
        self.log(f"Config saved to: {target}", "INFO")

    def create_from(self, current_form: Dict[str, Any], new_path: Path) -> Dict[str, Any]:
        """"New Config": saves a new config at `new_path` with Tools /
        Settings / Path / ICM / Formatters / Database copied from
        `current_form` (unsaved edits included) and the row lists empty, and
        makes it the open config. On failure the open config is unchanged.
        Returns the new tree with passwords as typed (for the form)."""
        if self.path is not None and new_path.resolve() == self.path.resolve():
            raise ConfigDocumentError(
                "New Config", "Choose a different file name - this would overwrite the config that is open now."
            )
        previous_path = self.path
        tree = new_config_tree(current_form)
        stray = self.has_stray_encrypted_value(tree)  # before save() encrypts the copy
        self.save(copy.deepcopy(tree), new_path)
        self.log(
            f"📄 New config created: {new_path} - copied Tools, Settings, Path, ICM, Formatters and Database; "
            "Cacher / Inputs / Param Inputs / Outputs / External Tools are empty.",
            "INFO",
        )
        if stray and (previous_path is None or secret_key_path_for(previous_path) != secret_key_path_for(new_path)):
            self.log(
                f"⚠ Warning: a password could not be decrypted and was copied encrypted - copy the original "
                f"secret.key to {secret_key_path_for(new_path).parent} or re-type the password and Save.",
                "WARNING",
            )
        return tree
