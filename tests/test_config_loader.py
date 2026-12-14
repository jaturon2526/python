"""Port of ConfigLoaderTest.kt."""

import textwrap

import pytest

from inspirecli.config_loader import ConfigPlaceholderError, load, load_with_input_override, resolve_config_file
from inspirecli.encryption import EncryptionKeyError, encrypt


def _write_temp_config(tmp_path, yaml_text: str):
    file = tmp_path / "config.yaml"
    file.write_text(textwrap.dedent(yaml_text), encoding="utf-8")
    return file


def test_loads_a_minimal_config_and_resolves_placeholders_across_sections(tmp_path):
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        parameters:
          paramInputs:
            - moduleName: ParamInput1
              command: InputPath
              value: "${path.input}"
          outputs:
            - moduleName: AllOutput
              fileType: PDF
              config: "${path.jobConfig}/GenFile.job"
        """,
    )

    config = load(file)

    assert config.parameters.param_inputs[0].value == "data"
    assert config.parameters.outputs[0].config == "job-config/GenFile.job"
    # Defaults for fields not present in the minimal YAML above:
    assert config.icm.preferred_branches == "Main"
    assert config.app.encoding == "UTF-8"
    assert config.external_tools == []
    assert config.settings.enabled is True


def test_settings_enabled_can_be_explicitly_disabled(tmp_path):
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          enabled: false
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        parameters: {}
        """,
    )

    config = load(file)

    assert config.settings.enabled is False


def test_external_tools_are_parsed_in_order_with_arguments_defaulting_to_empty(tmp_path):
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        externalTools:
          - path: "C:/tools/first.exe"
            arguments: "-a -b"
          - path: "cmd.exe"
        """,
    )

    config = load(file)

    assert len(config.external_tools) == 2
    assert config.external_tools[0].path == "C:/tools/first.exe"
    assert config.external_tools[0].arguments == "-a -b"
    assert config.external_tools[1].path == "cmd.exe"
    assert config.external_tools[1].arguments == ""
    # Secure default: tools listed but never explicitly enabled must not run.
    assert config.external_tools_enabled is False


def test_external_tools_enabled_can_be_explicitly_disabled(tmp_path):
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        externalToolsEnabled: false
        externalTools:
          - path: "cleanup.exe"
        """,
    )

    config = load(file)

    assert config.external_tools_enabled is False
    assert len(config.external_tools) == 1  # the list itself is untouched by the flag


def test_external_tool_timeout_seconds_defaults_to_none_and_can_be_set(tmp_path):
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        externalTools:
          - path: "no_timeout.exe"
          - path: "with_timeout.exe"
            timeoutSeconds: 45
          - path: "bad_timeout.exe"
            timeoutSeconds: "not-a-number"
        """,
    )

    config = load(file)

    assert config.external_tools[0].timeout_seconds is None
    assert config.external_tools[1].timeout_seconds == 45.0
    # A malformed value is tolerated (falls back to "unlimited") rather than
    # failing the whole config load - matches this file's ignore-bad-field
    # philosophy everywhere else.
    assert config.external_tools[2].timeout_seconds is None


def test_an_unresolvable_placeholder_fails_loudly_instead_of_embedding_literal_text(tmp_path):
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "${does.not.exist}"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        parameters: {}
        """,
    )

    with pytest.raises(ConfigPlaceholderError):
        load(file)


def test_resolve_config_file_prefers_an_explicit_path_that_exists(tmp_path):
    file = _write_temp_config(tmp_path, "settings: {}\n")
    resolved = resolve_config_file(str(file))
    assert resolved.resolve() == file.resolve()


def test_icm_use_icm_defaults_to_true(tmp_path):
    # A config.yaml written before the "Use ICM" checkbox existed - no
    # "useIcm" key at all - must keep using ICM exactly like before.
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        parameters: {}
        """,
    )

    config = load(file)

    assert config.icm.use_icm is True


def test_icm_use_icm_can_be_explicitly_disabled(tmp_path):
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
          useIcm: false
        parameters: {}
        """,
    )

    config = load(file)

    assert config.icm.use_icm is False


def test_path_read_sub_folders_defaults_to_false(tmp_path):
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        parameters: {}
        """,
    )

    config = load(file)

    assert config.path.read_sub_folders is False


def test_load_with_input_override_resolves_path_input_placeholders_against_the_override(tmp_path):
    # Regression test for the "Read sub folders" feature (Settings > Path in
    # the GUI): runner.generate() calls this once per subfolder of Input dir
    # so every ${path.input} placeholder elsewhere in the file - not just
    # path.input itself - resolves against that subfolder instead.
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "${path.input}/temp"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
          readSubFolders: true
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        parameters:
          inputs:
            DataFile: "${path.input}/records.csv"
          outputs:
            - moduleName: AllOutput
              fileType: PDF
              config: "${path.jobConfig}/GenFile.job"
        """,
    )

    config = load_with_input_override(file, "data/FolderA")

    assert config.path.input == "data/FolderA"
    assert config.path.read_sub_folders is True
    assert config.parameters.inputs["DataFile"] == "data/FolderA/records.csv"
    assert config.settings.temp == "data/FolderA/temp"
    # Untouched by the override - it doesn't reference ${path.input}:
    assert config.parameters.outputs[0].config == "job-config/GenFile.job"


def test_load_with_input_override_does_not_mutate_the_files_own_input(tmp_path):
    # Calling load_with_input_override for one subfolder must not leak into a
    # later normal load() of the same file (e.g. the base config still loaded
    # once up front by runner.generate before the per-folder loop starts).
    file = _write_temp_config(
        tmp_path,
        """\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        parameters: {}
        """,
    )

    load_with_input_override(file, "data/FolderA")
    config = load(file)

    assert config.path.input == "data"


def _config_yaml_with_icm_password(password: str) -> str:
    return f"""\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "{password}"
        database:
          password: "{password}"
        parameters: {{}}
        """


def test_load_decrypts_icm_and_database_password_when_a_secret_key_file_exists(tmp_path):
    secret_key = "0123456789abcdef"  # 16 bytes
    (tmp_path / "secret.key").write_text(secret_key, encoding="utf-8")

    encrypted = encrypt("s3cr3t", secret_key)
    file = _write_temp_config(tmp_path, _config_yaml_with_icm_password(encrypted))

    config = load(file)

    assert config.icm.password == "s3cr3t"
    assert config.database.password == "s3cr3t"


def test_load_leaves_plain_never_encrypted_passwords_untouched_with_no_key_file(tmp_path):
    # No secret.key next to this file at all - a config that never opted into
    # encryption must load exactly as it always did.
    file = _write_temp_config(tmp_path, _config_yaml_with_icm_password("plain-password"))

    config = load(file)

    assert config.icm.password == "plain-password"
    assert config.database.password == "plain-password"


def test_load_raises_a_clear_error_when_encrypted_but_no_secret_key_file_is_present(tmp_path):
    encrypted = encrypt("s3cr3t", "0123456789abcdef")
    file = _write_temp_config(tmp_path, _config_yaml_with_icm_password(encrypted))
    # Deliberately no secret.key written next to it.

    with pytest.raises(EncryptionKeyError):
        load(file)


def test_load_with_input_override_also_decrypts_secrets(tmp_path):
    secret_key = "0123456789abcdef"
    (tmp_path / "secret.key").write_text(secret_key, encoding="utf-8")

    encrypted = encrypt("s3cr3t", secret_key)
    file = _write_temp_config(tmp_path, _config_yaml_with_icm_password(encrypted))

    config = load_with_input_override(file, "data/FolderA")

    assert config.icm.password == "s3cr3t"
    assert config.database.password == "s3cr3t"


def test_a_placeholder_referencing_database_password_resolves_to_plaintext_not_ciphertext(tmp_path):
    # Regression test: decryption must happen *before* placeholder
    # resolution, so a config that passes the DB password through to
    # InspireCLI via a paramInputs value like "${database.password}" (e.g. a
    # "-dbPwd..." flag) gets the real password, not the "ENC:..." string
    # still sitting in the raw YAML at substitution time.
    secret_key = "0123456789abcdef"
    (tmp_path / "secret.key").write_text(secret_key, encoding="utf-8")
    encrypted = encrypt("mydbpass", secret_key)

    file = _write_temp_config(
        tmp_path,
        f"""\
        settings:
          inspireLog: "logs"
          commandLine: "working/commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "icmpass"
        database:
          password: "{encrypted}"
        parameters:
          paramInputs:
            - moduleName: ParamInput1
              command: dbPwd
              value: "${{database.password}}"
        """,
    )

    config = load(file)

    assert config.database.password == "mydbpass"
    assert config.parameters.param_inputs[0].value == "mydbpass"


@pytest.mark.parametrize("raw_value", ["true", "'yes'", "1", "'false'"])
def test_external_tools_enabled_requires_a_real_yaml_boolean_true(tmp_path, raw_value):
    # Only an explicit YAML boolean `true` enables shell commands - a quoted
    # string or a number must not (bool("false") would be True!).
    file = _write_temp_config(
        tmp_path,
        f"""\
        settings:
          inspireLog: "logs"
          commandLine: "commands.txt"
          temp: "working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "data"
          output: "output"
          jobConfig: "job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "p"
        externalToolsEnabled: {raw_value}
        """,
    )
    assert load(file).external_tools_enabled is (raw_value == "true")
