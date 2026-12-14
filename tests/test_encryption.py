"""Tests for `encryption.py` - AES-GCM (and legacy AES-CBC) value encryption used to
protect `icm.password` / `database.password` at rest in config.yaml. See that
module's docstring for the C# EncryptionHelper this format is ported from.
"""

import base64

import pytest

from inspirecli.encryption import (
    EncryptionKeyError,
    decrypt,
    encrypt,
    generate_secret_key,
    is_encrypted,
    load_secret_key,
    save_secret_key,
    secret_key_path_for,
)

KEY_16 = "0123456789abcdef"  # 16 bytes -> AES-128
KEY_32 = "0123456789abcdef0123456789abcdef"  # 32 bytes -> AES-256


def test_encrypt_then_decrypt_round_trips():
    encrypted = encrypt("hunter2", KEY_16)
    assert encrypted.startswith("ENC2:")
    assert encrypted != "hunter2"
    assert decrypt(encrypted, KEY_16) == "hunter2"


def test_encrypt_is_idempotent_on_an_already_encrypted_value():
    once = encrypt("hunter2", KEY_16)
    twice = encrypt(once, KEY_16)
    assert twice == once  # not double-encrypted
    assert decrypt(twice, KEY_16) == "hunter2"


def test_encrypt_uses_a_fresh_iv_each_time_so_ciphertext_differs():
    a = encrypt("hunter2", KEY_16)
    b = encrypt("hunter2", KEY_16)
    assert a != b  # random IV per call
    assert decrypt(a, KEY_16) == "hunter2"
    assert decrypt(b, KEY_16) == "hunter2"


def test_encrypt_and_decrypt_handle_empty_and_none_as_empty_string():
    assert encrypt("", KEY_16) == ""
    assert encrypt(None, KEY_16) == ""
    assert decrypt("", KEY_16) == ""
    assert decrypt(None, KEY_16) == ""


def test_decrypt_returns_plain_never_encrypted_text_unchanged_without_a_key_check():
    # A config that never turned encryption on should round-trip untouched -
    # no key validation should even run for plain text.
    assert decrypt("plain-password", "not a valid key length at all") == "plain-password"


def test_is_encrypted():
    assert is_encrypted("ENC2:abc:def") is True
    assert is_encrypted("ENC:abc:def") is True  # legacy CBC format
    assert is_encrypted("plaintext") is False
    assert is_encrypted("") is False
    assert is_encrypted(None) is False


def test_aes_256_key_also_works():
    encrypted = encrypt("hunter2", KEY_32)
    assert decrypt(encrypted, KEY_32) == "hunter2"


def test_invalid_key_length_raises_a_clear_error_on_encrypt():
    with pytest.raises(EncryptionKeyError):
        encrypt("hunter2", "too-short")


def test_invalid_key_length_raises_a_clear_error_on_decrypt():
    encrypted = encrypt("hunter2", KEY_16)
    with pytest.raises(EncryptionKeyError):
        decrypt(encrypted, "too-short")


def test_wrong_key_fails_instead_of_silently_returning_garbage():
    encrypted = encrypt("hunter2", KEY_16)
    other_key = "fedcba9876543210"  # different, but also 16 bytes
    with pytest.raises(ValueError):  # bad padding, or UnicodeDecodeError (a ValueError subclass)
        decrypt(encrypted, other_key)


def test_secret_key_path_for_sits_next_to_the_config_file(tmp_path):
    config_file = tmp_path / "sub" / "config.yaml"
    config_file.parent.mkdir()
    config_file.write_text("settings: {}\n", encoding="utf-8")
    assert secret_key_path_for(config_file) == (tmp_path / "sub" / "secret.key").resolve()


def test_load_secret_key_returns_none_when_file_is_missing(tmp_path):
    assert load_secret_key(tmp_path / "secret.key") is None


def test_load_secret_key_strips_whitespace(tmp_path):
    key_file = tmp_path / "secret.key"
    key_file.write_text(f"  {KEY_16}\n", encoding="utf-8")
    assert load_secret_key(key_file) == KEY_16


def test_load_secret_key_returns_none_for_an_empty_file(tmp_path):
    key_file = tmp_path / "secret.key"
    key_file.write_text("   \n", encoding="utf-8")
    assert load_secret_key(key_file) is None


def test_generate_secret_key_is_a_valid_aes_256_length():
    key = generate_secret_key()
    assert len(key.encode("utf-8")) == 32  # AES-256, the strongest of the 3 valid sizes
    # Must actually work as a real key, not just be the right length.
    encrypted = encrypt("hunter2", key)
    assert decrypt(encrypted, key) == "hunter2"


def test_generate_secret_key_is_random_each_time():
    first = generate_secret_key()
    second = generate_secret_key()
    assert first != second


def test_save_secret_key_writes_the_key_to_disk(tmp_path):
    key_path = tmp_path / "secret.key"
    save_secret_key(key_path, "abc123")
    assert key_path.read_text(encoding="utf-8") == "abc123"


def test_save_secret_key_creates_missing_parent_directories(tmp_path):
    key_path = tmp_path / "nested" / "sub" / "secret.key"
    save_secret_key(key_path, "abc123")
    assert key_path.read_text(encoding="utf-8") == "abc123"


def test_save_then_load_secret_key_round_trips(tmp_path):
    key_path = tmp_path / "secret.key"
    key = generate_secret_key()
    save_secret_key(key_path, key)
    assert load_secret_key(key_path) == key


@pytest.mark.parametrize("bad_value", ["ENC:no-colon-here", "ENC:!!!notbase64!!!:abc"])
def test_decrypt_malformed_value_raises_value_error(bad_value):
    with pytest.raises(ValueError, match="Malformed encrypted value"):
        decrypt(bad_value, "0123456789abcdef")


# Written by the old AES-CBC code / the team's C# tool: KEY_16, IV bytes 0..15.
LEGACY_CBC_VALUE = "ENC:AAECAwQFBgcICQoLDA0ODw==:aK5dn7xeiuzcGf4EawBVBgmE8PU7jrleRR6oWZ2Nzrg="


def test_legacy_cbc_value_still_decrypts():
    assert decrypt(LEGACY_CBC_VALUE, KEY_16) == "hunter2 ไทย"


def test_legacy_value_is_left_alone_by_encrypt():
    # The GUI re-encrypts the *decrypted* form value, which is how a config
    # moves to ENC2: - encrypt() itself never touches an encrypted value.
    assert encrypt(LEGACY_CBC_VALUE, KEY_16) == LEGACY_CBC_VALUE


def test_wrong_key_is_reported_not_returned_as_garbage():
    encrypted = encrypt("hunter2", KEY_16)
    with pytest.raises(ValueError, match="wrong secret.key"):
        decrypt(encrypted, KEY_32)
    with pytest.raises(ValueError, match="wrong secret.key"):
        decrypt(LEGACY_CBC_VALUE, "fedcba9876543210")


def test_tampered_value_is_rejected():
    encrypted = encrypt("hunter2", KEY_16)
    nonce, cipher = encrypted[len("ENC2:"):].split(":")
    raw = bytearray(base64.b64decode(cipher))
    raw[0] ^= 1
    tampered = f"ENC2:{nonce}:{base64.b64encode(bytes(raw)).decode()}"
    with pytest.raises(ValueError, match="wrong secret.key or the value was changed"):
        decrypt(tampered, KEY_16)
