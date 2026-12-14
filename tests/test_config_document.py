"""ui_core.config_document: open / save config.yaml and the secret.key
auto-generation in `encrypt_sensitive_fields` - no window needed (moved
here from gui.py in the Qt plan's phase 1)."""

from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from inspirecli.encryption import decrypt, encrypt, load_secret_key, secret_key_path_for
from inspirecli.ui_core.config_document import ConfigDocument, ConfigDocumentError

KEY_16 = "0123456789abcdef"  # 16 bytes -> AES-128


class _FakeApp(ConfigDocument):
    """A document whose log is kept as (message, level) pairs."""

    def __init__(self, config_path):
        self.logs = []
        super().__init__(log=lambda message, level: self.logs.append((message, level)))
        self.path = config_path


def test_first_time_save_with_no_secret_key_and_nothing_encrypted_auto_generates_one(tmp_path):
    # "New machine, first time using the program" - exactly the case the
    # user asked for: no secret.key at all yet, and nothing in the form was
    # ever encrypted, so it's safe to turn encryption on automatically.
    config_path = tmp_path / "config.yaml"
    config_path.write_text("settings: {}\n", encoding="utf-8")
    app = _FakeApp(config_path)

    data = {"icm": {"password": "hunter2"}, "database": {"password": "dbpass"}}
    app.encrypt_sensitive_fields(data)

    key_path = secret_key_path_for(config_path)
    assert key_path.is_file()
    new_key = load_secret_key(key_path)
    assert new_key is not None

    assert data["icm"]["password"].startswith("ENC2:")
    assert data["database"]["password"].startswith("ENC2:")
    # And it must actually be usable - not just present.
    assert decrypt(data["icm"]["password"], new_key) == "hunter2"
    assert decrypt(data["database"]["password"], new_key) == "dbpass"

    assert any("generated a new one" in msg for msg, _level in app.logs)


def test_first_time_save_with_empty_passwords_still_generates_a_key_file(tmp_path):
    # Even with nothing to encrypt yet, generating the key now means the
    # *next* save (once a password is typed in) already has one - matches
    # "a new machine that's just starting to use the program".
    config_path = tmp_path / "config.yaml"
    config_path.write_text("settings: {}\n", encoding="utf-8")
    app = _FakeApp(config_path)

    data = {"icm": {"password": ""}, "database": {"password": ""}}
    app.encrypt_sensitive_fields(data)

    assert secret_key_path_for(config_path).is_file()


def test_existing_secret_key_is_used_as_is_never_replaced(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("settings: {}\n", encoding="utf-8")
    key_path = secret_key_path_for(config_path)
    key_path.write_text(KEY_16, encoding="utf-8")
    app = _FakeApp(config_path)

    data = {"icm": {"password": "hunter2"}, "database": {}}
    app.encrypt_sensitive_fields(data)

    assert load_secret_key(key_path) == KEY_16  # untouched
    assert decrypt(data["icm"]["password"], KEY_16) == "hunter2"
    assert not any("generated a new one" in msg for msg, _level in app.logs)


def test_stray_encrypted_value_with_missing_key_is_left_untouched_not_auto_generated(tmp_path):
    # This is the case explicitly called out as dangerous: config.yaml
    # already has an ENC: value (encrypted elsewhere, or its secret.key was
    # lost/not copied along with the file) but no secret.key sits next to it
    # here. Auto-generating a *new* key would not be able to decrypt that
    # existing value (impossible by construction - see encryption.py) and
    # would misleadingly suggest encryption "works" for this config again.
    # Must be left completely alone: no key file created, value untouched.
    config_path = tmp_path / "config.yaml"
    config_path.write_text("settings: {}\n", encoding="utf-8")
    app = _FakeApp(config_path)

    stray_ciphertext = encrypt("some old password", KEY_16)
    data = {"icm": {"password": stray_ciphertext}, "database": {"password": "newplainpass"}}
    app.encrypt_sensitive_fields(data)

    assert not secret_key_path_for(config_path).exists()
    assert data["icm"]["password"] == stray_ciphertext  # untouched
    assert data["database"]["password"] == "newplainpass"  # also untouched - no key available
    assert app.logs == []


def test_stray_encrypted_value_in_database_password_also_blocks_auto_generation(tmp_path):
    config_path = tmp_path / "config.yaml"
    config_path.write_text("settings: {}\n", encoding="utf-8")
    app = _FakeApp(config_path)

    stray_ciphertext = encrypt("old db password", KEY_16)
    data = {"icm": {"password": "plainpass"}, "database": {"password": stray_ciphertext}}
    app.encrypt_sensitive_fields(data)

    assert not secret_key_path_for(config_path).exists()
    assert data["icm"]["password"] == "plainpass"
    assert data["database"]["password"] == stray_ciphertext


# ------------------------------------------------------------------ reveal


def test_reveal_decrypts_with_the_key_and_warns_without_it(tmp_path):
    doc = _FakeApp(tmp_path / "config.yaml")
    stored = encrypt("hunter2", KEY_16)
    assert doc.reveal("plain", "icm.password", None) == "plain"
    assert doc.reveal(stored, "icm.password", KEY_16) == "hunter2"
    assert doc.reveal(stored, "icm.password", None) == stored
    assert "no secret.key" in doc.logs[-1][0]
    assert doc.reveal(stored, "icm.password", "fedcba9876543210") == stored  # wrong key: shown as stored
    assert "Could not decrypt icm.password" in doc.logs[-1][0]


def test_secret_key_is_none_without_an_open_config():
    assert ConfigDocument(log=lambda *_: None).secret_key() is None


# ------------------------------------------------------------------ open / save


@pytest.fixture
def no_app_state():
    with patch("inspirecli.ui_core.config_document.app_state") as state:
        yield state


def test_load_reads_the_file_and_remembers_it(tmp_path, no_app_state):
    path = tmp_path / "config.yaml"
    path.write_text("settings:\n  template: ${path.input}/a.wfd\n", encoding="utf-8")
    doc = _FakeApp(None)
    raw = doc.load(path)
    assert raw == {"settings": {"template": "${path.input}/a.wfd"}}  # placeholders kept literal
    assert doc.path == path
    assert doc.raw is raw
    no_app_state.save_last_config_path.assert_called_once_with(path)


def test_load_failure_keeps_the_open_config(tmp_path, no_app_state):
    doc = _FakeApp(tmp_path / "open.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("a: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigDocumentError) as error:
        doc.load(bad)
    assert error.value.title == "Failed to load config"
    assert doc.path == tmp_path / "open.yaml"


def test_save_writes_encrypted_yaml_and_keeps_the_tree(tmp_path, no_app_state):
    path = tmp_path / "config.yaml"
    doc = _FakeApp(path)
    data = {"app": {"name": "x"}, "icm": {"password": "pw"}, "database": {}}
    doc.save(data)
    saved = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert list(saved) == ["app", "icm", "database"]
    assert decrypt(saved["icm"]["password"], load_secret_key(secret_key_path_for(path))) == "pw"
    assert doc.raw is data
    no_app_state.save_last_config_path.assert_not_called()  # same file as before


def test_save_as_switches_to_the_new_file(tmp_path, no_app_state):
    doc = _FakeApp(None)
    target = tmp_path / "chosen.yaml"
    doc.save({"settings": {}}, target)
    assert doc.path == target
    no_app_state.save_last_config_path.assert_called_once_with(target)


def test_save_without_any_path_is_refused():
    with pytest.raises(ConfigDocumentError):
        _FakeApp(None).save({})


def test_failed_write_keeps_the_previous_file_and_path(tmp_path, no_app_state):
    doc = _FakeApp(tmp_path / "open.yaml")
    with patch("inspirecli.ui_core.config_document.atomic_write_text", side_effect=OSError("disk full")):
        with pytest.raises(ConfigDocumentError) as error:
            doc.save({"settings": {}}, tmp_path / "other.yaml")
    assert str(error.value) == "disk full"
    assert doc.path == tmp_path / "open.yaml"
    no_app_state.save_last_config_path.assert_not_called()


def test_unusable_key_file_is_an_encryption_error(tmp_path, no_app_state):
    path = tmp_path / "config.yaml"
    secret_key_path_for(path).write_text("too-short", encoding="utf-8")
    with pytest.raises(ConfigDocumentError) as error:
        _FakeApp(path).save({"icm": {"password": "pw"}})
    assert error.value.title == "Encryption error"
    assert not path.exists()


def test_startup_path_prefers_the_last_config_then_the_default(tmp_path, no_app_state):
    last = tmp_path / "last.yaml"
    last.write_text("{}", encoding="utf-8")
    no_app_state.load_last_config_path.return_value = last
    assert _FakeApp(None).startup_path() == last

    no_app_state.load_last_config_path.return_value = tmp_path / "gone.yaml"
    doc = _FakeApp(None)
    with patch("inspirecli.ui_core.config_document.resolve_config_file", return_value=Path("config/config.yaml")):
        assert doc.startup_path() == Path("config/config.yaml")
    assert "no longer found" in doc.logs[0][0]


def test_startup_path_without_any_config(no_app_state):
    from inspirecli.config_loader import ConfigNotFoundError

    no_app_state.load_last_config_path.return_value = None
    doc = _FakeApp(None)
    with patch("inspirecli.ui_core.config_document.resolve_config_file", side_effect=ConfigNotFoundError([])):
        assert doc.startup_path() is None
    assert doc.logs[0][1] == "WARNING"


def test_new_config_warns_when_a_password_could_not_be_decrypted(tmp_path, no_app_state):
    doc = _FakeApp(tmp_path / "a" / "config.yaml")
    form = {"icm": {"password": encrypt("old", KEY_16)}, "database": {}}
    tree = doc.create_from(form, tmp_path / "new.yaml")
    assert tree["icm"]["password"] == form["icm"]["password"]
    assert "could not be decrypted" in doc.logs[-1][0]
