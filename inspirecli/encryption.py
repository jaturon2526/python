"""Optional at-rest encryption for sensitive `config.yaml` values
(`icm.password`, `database.password`).

Two value formats, same `secret.key`:

- ``ENC2:<nonce>:<ciphertext+tag>`` - AES-GCM (authenticated: a wrong key or
  an edited value fails loudly instead of decrypting to garbage). Everything
  `encrypt()` writes since v1.16.2 (SonarQube S5542, Nov 2026).
- ``ENC:<iv>:<ciphertext>`` - AES-CBC + PKCS7, the format of the team's C#
  tool (`EncryptionHelper` / `encrypt.json.configuration`) this module was
  first ported from. Still decrypted, never written: the GUI shows the
  decrypted value and Save Config writes it back as ``ENC2:``, so a config
  moves to the new format on its next save. The C# tool cannot read
  ``ENC2:`` values.

Both use a fresh random IV/nonce per value and the same "already encrypted?
leave it alone" idempotency guard.

Design choice vs. the C# original: instead of a separate stand-alone
encrypt/decrypt executable, this module is called directly from two places
already inside this app -

  - `gui.py`'s `save_config()` encrypts `icm.password` / `database.password`
    right before writing config.yaml.
  - `config_loader.load()` / `load_with_input_override()` decrypt those same
    two fields right after building the typed `AppConfig`, so every other
    module (`runner.py`, `inspire_service.py`) only ever sees plaintext in
    memory and never needs to know encryption exists.

No separate tool needed because both call sites already live inside this one
codebase - see the chat thread for the fuller trade-off discussion (a
stand-alone tool would only earn its keep if encryption/decryption had to run
somewhere this app itself doesn't, e.g. an unattended deploy script).

The secret key is a small standalone text file (`secret.key`, kept next to
`config.yaml` - see `_secret_key_path` in `gui.py` and `config_loader.py`),
never hard-coded and never inside `config.yaml` itself, so `config.yaml` can
be shared/copied/backed up without also handing over the key. Encryption is
opt-in and backward compatible: no `secret.key` file next to a config.yaml
that has never been encrypted means Save Config keeps writing plain values
exactly like before this feature existed - nothing breaks for a config that
hasn't opted in.
"""

from __future__ import annotations

import base64
import os
import secrets
from pathlib import Path
from typing import Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .fs_utils import atomic_write_text

_PREFIX = "ENC2:"  # AES-GCM - what encrypt() writes
_LEGACY_PREFIX = "ENC:"  # AES-CBC + PKCS7 (C# tool format) - read only
_PREFIXES = (_PREFIX, _LEGACY_PREFIX)
_GCM_NONCE_BYTES = 12  # 96-bit nonce, the size GCM is designed for
_VALID_KEY_BYTE_LENGTHS = (16, 24, 32)  # AES-128 / AES-192 / AES-256


class EncryptionKeyError(Exception):
    """Raised when the secret-key file is missing (but needed - a value in
    config.yaml is encrypted) or the key inside it is not a valid AES key
    length.

    NOTE on the C# original: it only checked `secretKey.Length < 16`, which
    checks character count, not the UTF-8 byte count AES actually cares
    about, and doesn't reject a key that's some length other than exactly
    16/24/32 bytes - such a key passes that check but then throws a raw
    CryptographicException from .NET at encrypt/decrypt time. This module
    validates the real requirement up front so a bad key file fails with a
    clear message instead of a stack trace deep inside the crypto call.
    """


def _key_bytes(key: str) -> bytes:
    key_bytes = key.encode("utf-8")
    if len(key_bytes) not in _VALID_KEY_BYTE_LENGTHS:
        raise EncryptionKeyError(
            "Secret key must be exactly 16, 24, or 32 bytes when UTF-8 encoded "
            f"(AES-128/192/256) - the configured key is {len(key_bytes)} bytes. "
            "Fix the secret.key file's contents."
        )
    return key_bytes


def encrypt(plain_text: Optional[str], key: str) -> str:
    """Encrypts `plain_text` with AES-GCM, returning
    `ENC2:<nonce b64>:<ciphertext+tag b64>`.

    Empty/None values and values already encrypted (either format) are
    returned unchanged, so calling this on every Save Config never
    double-encrypts.
    """
    if not plain_text or is_encrypted(plain_text):
        return plain_text or ""

    nonce = os.urandom(_GCM_NONCE_BYTES)
    cipher_bytes = AESGCM(_key_bytes(key)).encrypt(nonce, plain_text.encode("utf-8"), None)
    return f"{_PREFIX}{_b64(nonce)}:{_b64(cipher_bytes)}"


def decrypt(value: Optional[str], key: str) -> str:
    """Decrypts a value written by `encrypt()` (``ENC2:``) or by the older
    CBC format / the C# tool (``ENC:``) with the same key.

    A value that is not encrypted is returned unchanged - plain,
    never-encrypted text (an older config.yaml, or a machine that hasn't set
    up a secret.key yet) round-trips without needing a key at all. Raises
    ValueError for a malformed value, a wrong key or a tampered ``ENC2:``
    value.
    """
    if not value or not is_encrypted(value):
        return value or ""
    prefix = _PREFIX if value.startswith(_PREFIX) else _LEGACY_PREFIX
    key_bytes = _key_bytes(key)
    nonce, cipher_bytes = _split_value(value[len(prefix):])

    if prefix == _PREFIX:
        try:
            plain_bytes = AESGCM(key_bytes).decrypt(nonce, cipher_bytes, None)
        except InvalidTag:
            raise ValueError("Cannot decrypt value: wrong secret.key or the value was changed") from None
    else:
        plain_bytes = _decrypt_legacy_cbc(key_bytes, nonce, cipher_bytes)
    return plain_bytes.decode("utf-8")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _split_value(body: str) -> "tuple[bytes, bytes]":
    try:
        iv_b64, cipher_b64 = body.split(":", 1)
        return base64.b64decode(iv_b64, validate=True), base64.b64decode(cipher_b64, validate=True)
    except ValueError as e:  # incl. binascii.Error - malformed value, not a crypto failure
        raise ValueError(f"Malformed encrypted value (expected 'ENC2:<iv>:<ciphertext>'): {e}") from e


def _decrypt_legacy_cbc(key_bytes: bytes, iv: bytes, cipher_bytes: bytes) -> bytes:
    """Reads an old ``ENC:`` (AES-CBC + PKCS7) value so it can be re-saved as
    ``ENC2:``. Decrypt-only migration path: nothing is encrypted with CBC
    any more (see `encrypt`)."""
    decryptor = Cipher(algorithms.AES(key_bytes), modes.CBC(iv)).decryptor()  # NOSONAR - read-only migration of legacy ENC: values, see docstring
    padded = decryptor.update(cipher_bytes) + decryptor.finalize()
    unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
    try:
        return unpadder.update(padded) + unpadder.finalize()
    except ValueError:
        raise ValueError("Cannot decrypt value: wrong secret.key or the value was changed") from None


def is_encrypted(value: Optional[str]) -> bool:
    """True if `value` is in either encrypted format (``ENC2:`` or ``ENC:``)."""
    return bool(value) and value.startswith(_PREFIXES)


def secret_key_path_for(config_file: Path) -> Path:
    """The secret.key file this config.yaml's encrypted values (if any) pair
    with - always the file named `secret.key` sitting right next to
    `config_file`, wherever that is (the dev repo's `config/`, a `dist/config`
    produced by `build_exe.bat`, or a config.yaml opened from anywhere else
    via "Open Config...").
    """
    return config_file.resolve().parent / "secret.key"


def load_secret_key(key_path: Path) -> Optional[str]:
    """Reads the secret key out of `key_path`. Returns None if the file
    doesn't exist (or is empty), so callers can tell "encryption not set up
    on this machine" (fine, nothing to do) apart from "the key is wrong"
    (a hard failure raised by `_key_bytes` once someone actually tries to use
    it).
    """
    if not key_path.is_file():
        return None
    key = key_path.read_text(encoding="utf-8").strip()
    return key or None


def generate_secret_key() -> str:
    """Generates a brand-new AES-256 key as a 32-character hex string (32
    ASCII characters = 32 UTF-8 bytes, satisfying `_key_bytes`'s length check
    with the strongest of the three valid AES key sizes).

    Only ever safe to call when nothing has been encrypted with a *different*
    key yet - see `gui.py`'s `_encrypt_sensitive_fields`, the only caller,
    which checks that before generating one. A new random key can never
    decrypt values an old, now-missing key produced, so this must never be
    used to paper over a lost key file that already has `ENC2:`/`ENC:` values
    depending on it.

    Uses `secrets` (not `random`) because this value protects real
    passwords - `random` is not cryptographically secure.
    """
    return secrets.token_hex(16)


def save_secret_key(key_path: Path, key: str) -> None:
    """Writes `key` to `key_path` as plain text.

    Creates the parent directory first if it doesn't already exist - in
    practice that parent is always the folder config.yaml already lives in
    (see `secret_key_path_for`), so this is just a defensive no-op in the
    normal case, not something callers need to arrange themselves.
    """
    atomic_write_text(key_path, key)
