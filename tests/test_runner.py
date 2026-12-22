"""Tests for runner.generate()'s "Read sub folders" support (path.readSubFolders):
a loop over each immediate subfolder of Input dir, run *before* (and around)
the existing loop over parameters.outputs - see runner._resolve_folder_passes.

run_production (the actual InspireCLI subprocess call) is mocked throughout;
these tests only care about what generate() decides to do before that point -
which folders it finds, what commands it builds per folder, and what
GenerationResult/log messages come out - not about InspireCLI itself (that's
covered separately in test_inspire_service.py).
"""

import textwrap
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

from inspirecli.external_tools import ExternalToolTimeoutError
from inspirecli.runner import generate


def _write_config(tmp_path: Path, yaml_text: str) -> Path:
    file = tmp_path / "config.yaml"
    file.write_text(textwrap.dedent(yaml_text), encoding="utf-8")
    return file


def _base_config_yaml(tmp_path: Path, *, read_sub_folders: bool) -> str:
    return f"""\
        settings:
          inspireLog: "{tmp_path.as_posix()}/logs"
          commandLine: "{tmp_path.as_posix()}/working/commands.txt"
          temp: "{tmp_path.as_posix()}/working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "{tmp_path.as_posix()}/data"
          output: "{tmp_path.as_posix()}/output"
          jobConfig: "{tmp_path.as_posix()}/job-config"
          readSubFolders: {str(read_sub_folders).lower()}
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "icm-s3cret"
        parameters:
          inputs:
            DataFile: "${{path.input}}/records.csv"
          outputs:
            - moduleName: AllOutput
              fileType: PDF
              config: "${{path.jobConfig}}/GenFile.job"
        """


def test_generate_without_read_sub_folders_behaves_as_a_single_pass_unchanged(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))

    # generate() deletes the batch file once InspireCLI has consumed it (see
    # the batch-file-cleanup tests below) - capture its content from inside
    # the mock, while it still exists, instead of reading it back afterwards.
    captured = {}

    def _fake_run_production(**kwargs):
        captured["batch_text"] = Path(kwargs["multi_text"]).read_text(encoding="utf-8")

    with patch("inspirecli.runner.run_production", side_effect=_fake_run_production) as mock_run:
        result = generate(file)

    assert result.success is True
    assert result.total == 1
    assert result.success_count == 1
    mock_run.assert_called_once()

    assert f"{tmp_path.as_posix()}/data/records.csv" in captured["batch_text"]


def test_generate_with_read_sub_folders_loops_folders_before_outputs(tmp_path):
    (tmp_path / "data" / "FolderA").mkdir(parents=True)
    (tmp_path / "data" / "FolderB").mkdir(parents=True)
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=True))

    messages = []
    captured = {}

    def _fake_run_production(**kwargs):
        captured["batch_text"] = Path(kwargs["multi_text"]).read_text(encoding="utf-8")

    with patch("inspirecli.runner.run_production", side_effect=_fake_run_production) as mock_run:
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert result.success is True
    # One output per folder, two folders -> two commands total.
    assert result.total == 2
    assert result.success_count == 2
    mock_run.assert_called_once()

    log_text = "\n".join(msg for _, msg in messages)
    assert "FolderA" in log_text
    assert "FolderB" in log_text
    assert "Found 2 subfolder(s)" in log_text

    batch_text = captured["batch_text"]
    # Each folder's own DataFile input path must appear - i.e. ${path.input}
    # really did resolve per-folder, not once against the base Input dir.
    # Subfolder paths come from the filesystem (str(Path)), so they use the
    # OS separator - backslashes on Windows. Compare in OS-native form.
    assert f"{tmp_path / 'data' / 'FolderA'}/records.csv" in batch_text
    assert f"{tmp_path / 'data' / 'FolderB'}/records.csv" in batch_text
    assert batch_text.count("AllOutput") == 2


def test_generate_with_read_sub_folders_and_no_subfolders_is_a_successful_noop(tmp_path):
    (tmp_path / "data").mkdir()  # exists, but empty - no subfolders
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=True))

    with patch("inspirecli.runner.run_production") as mock_run:
        result = generate(file)

    assert result.success is True
    assert result.total == 0
    mock_run.assert_not_called()  # nothing to process - InspireCLI must not run for an empty batch


def test_generate_with_read_sub_folders_and_missing_input_dir_is_a_failure(tmp_path):
    # tmp_path / "data" is never created.
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=True))

    with patch("inspirecli.runner.run_production") as mock_run:
        result = generate(file)

    assert result.success is False
    mock_run.assert_not_called()


def test_generate_deletes_the_batch_file_once_inspirecli_has_finished_running(tmp_path):
    # settings.commandLine is a disposable working file (fully rewritten from
    # scratch on every run) - once InspireCLI has actually run against it,
    # nothing needs it to stick around, so generate() cleans it up.
    (tmp_path / "data").mkdir()
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))
    batch_file = tmp_path / "working" / "commands.txt"

    with patch("inspirecli.runner.run_production") as mock_run:
        result = generate(file)

    assert result.success is True
    mock_run.assert_called_once()
    assert not batch_file.exists()


def test_generate_keeps_the_batch_file_when_run_production_itself_raises(tmp_path):
    # If InspireCLI failed to even run (e.g. the .exe path is wrong), the
    # batch file was never actually consumed - leave it in place rather than
    # deleting evidence that might help troubleshoot the failure.
    (tmp_path / "data").mkdir()
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))
    batch_file = tmp_path / "working" / "commands.txt"

    with patch("inspirecli.runner.run_production", side_effect=RuntimeError("boom")):
        result = generate(file)

    assert result.success is False
    assert batch_file.exists()


def test_generate_logs_a_warning_but_still_succeeds_if_the_batch_file_cannot_be_deleted(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))

    messages = []
    with patch("inspirecli.runner.run_production"), patch(
        "inspirecli.runner.Path.unlink", side_effect=OSError("locked")
    ):
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    # Failing to delete a leftover working file is a warning, not a reason to
    # report the whole generation as failed - the real generation work (build
    # commands, run InspireCLI) already succeeded by this point.
    assert result.success is True
    assert any(level == "WARNING" and "could not delete batch file" in msg for level, msg in messages)


# --------------------------------------------------------------- externalTools


def _config_yaml_with_external_tools(tmp_path: Path, tools_yaml: str) -> str:
    # NOTE: `tools_yaml` must use the same 8-space indentation as
    # _base_config_yaml's own triple-quoted body - _write_config runs
    # textwrap.dedent() once, over the *combined* string, so mixing an
    # already-dedented block in here would drag the common-prefix
    # calculation down to 0 and leave the base config's lines indented
    # (invalid YAML).
    # externalToolsEnabled defaults to False (secure default), so tests that
    # expect the tools to run opt in explicitly unless they set it themselves.
    if "externalToolsEnabled" not in tools_yaml:
        tools_yaml = "\n        externalToolsEnabled: true" + tools_yaml
    return _base_config_yaml(tmp_path, read_sub_folders=False) + tools_yaml


def test_a_config_with_no_external_tools_runs_none_and_logs_nothing_about_them(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))

    messages = []
    with patch("inspirecli.runner.run_production"), patch("inspirecli.runner.run_external_tool") as mock_tool:
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert result.success is True
    mock_tool.assert_not_called()
    assert not any("external tool" in msg.lower() for _, msg in messages)


def test_external_tools_run_in_order_after_inspirecli_succeeds(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(
        tmp_path,
        _config_yaml_with_external_tools(
            tmp_path,
            """
        externalTools:
          - path: "first.exe"
            arguments: "-a"
          - path: "second.exe"
            arguments: "-b"
        """,
        ),
    )

    calls = []

    def _fake_run_external_tool(path, arguments, on_output=None, timeout_seconds=None, stop_event=None):
        calls.append((path, arguments))
        return 0

    with patch("inspirecli.runner.run_production"), patch(
        "inspirecli.runner.run_external_tool", side_effect=_fake_run_external_tool
    ):
        result = generate(file)

    assert result.success is True
    assert calls == [("first.exe", "-a"), ("second.exe", "-b")]


def test_external_tools_still_run_even_if_inspirecli_itself_fails(tmp_path):
    # Deliberate: externalTools is a separate, unrelated process from
    # InspireCLI's own generation - it must run regardless of whether
    # InspireCLI succeeded, not only on the happy path.
    (tmp_path / "data").mkdir()
    file = _write_config(
        tmp_path,
        _config_yaml_with_external_tools(
            tmp_path,
            """
        externalTools:
          - path: "cleanup.exe"
            arguments: ""
        """,
        ),
    )

    with patch("inspirecli.runner.run_production", side_effect=RuntimeError("boom")), patch(
        "inspirecli.runner.run_external_tool"
    ) as mock_tool:
        result = generate(file)

    assert result.success is False  # InspireCLI's own failure is unaffected
    mock_tool.assert_called_once()
    args, kwargs = mock_tool.call_args
    assert args == ("cleanup.exe", "")
    assert "on_output" in kwargs


def test_one_failing_external_tool_does_not_stop_the_rest(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(
        tmp_path,
        _config_yaml_with_external_tools(
            tmp_path,
            """
        externalTools:
          - path: "broken.exe"
            arguments: ""
          - path: "fine.exe"
            arguments: ""
        """,
        ),
    )

    calls = []

    def _fake_run_external_tool(path, arguments, on_output=None, timeout_seconds=None, stop_event=None):
        calls.append(path)
        if path == "broken.exe":
            raise RuntimeError("could not start")
        return 0

    messages = []
    with patch("inspirecli.runner.run_production"), patch(
        "inspirecli.runner.run_external_tool", side_effect=_fake_run_external_tool
    ):
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert calls == ["broken.exe", "fine.exe"]  # both ran despite the first raising
    assert result.success is True  # externalTools failures don't affect the main result
    assert any(level == "ERROR" and "could not start" in msg for level, msg in messages)


def test_a_nonzero_exit_code_from_an_external_tool_is_logged_as_a_warning(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(
        tmp_path,
        _config_yaml_with_external_tools(
            tmp_path,
            """
        externalTools:
          - path: "tool.exe"
            arguments: ""
        """,
        ),
    )

    messages = []
    with patch("inspirecli.runner.run_production"), patch(
        "inspirecli.runner.run_external_tool", return_value=2
    ):
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert result.success is True
    assert any(level == "WARNING" and "exited with code 2" in msg.lower() for level, msg in messages)


def test_an_external_tool_timing_out_is_logged_as_a_warning_and_does_not_stop_the_rest(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(
        tmp_path,
        _config_yaml_with_external_tools(
            tmp_path,
            """
        externalTools:
          - path: "stuck.exe"
            timeoutSeconds: 5
          - path: "fine.exe"
        """,
        ),
    )

    calls = []

    def _fake_run_external_tool(path, arguments, on_output=None, timeout_seconds=None, stop_event=None):
        calls.append(path)
        if path == "stuck.exe":
            assert timeout_seconds == 5.0  # the per-tool value from config.yaml reached run_external_tool
            raise ExternalToolTimeoutError('"stuck.exe" did not finish within 5s and was terminated.')
        return 0

    messages = []
    with patch("inspirecli.runner.run_production"), patch(
        "inspirecli.runner.run_external_tool", side_effect=_fake_run_external_tool
    ):
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert calls == ["stuck.exe", "fine.exe"]  # timing out on the first one didn't block the second
    assert result.success is True  # externalTools failures (including timeouts) don't affect the main result
    assert any(level == "WARNING" and "did not finish within 5s" in msg for level, msg in messages)
    # Must not also be logged as the generic "✗ Error" ERROR branch.
    assert not any(level == "ERROR" and "stuck.exe" in msg for level, msg in messages)


# ------------------------------------------------------- settings.enabled=False


def _config_yaml_with_settings_disabled(tmp_path: Path, tools_yaml: str = "") -> str:
    # Same "settings" block _base_config_yaml builds, but with `enabled: false`
    # added - can't reuse _base_config_yaml directly since it doesn't expose an
    # `enabled` knob, and this needs to sit *inside* the settings: block.
    return (
        f"""\
        settings:
          enabled: false
          inspireLog: "{tmp_path.as_posix()}/logs"
          commandLine: "{tmp_path.as_posix()}/working/commands.txt"
          temp: "{tmp_path.as_posix()}/working"
          template: "template.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "{tmp_path.as_posix()}/data"
          output: "{tmp_path.as_posix()}/output"
          jobConfig: "{tmp_path.as_posix()}/job-config"
        icm:
          server: "1.2.3.4"
          user: "u"
          password: "icm-s3cret"
        parameters:
          outputs:
            - moduleName: AllOutput
              fileType: PDF
              config: "${{path.jobConfig}}/GenFile.job"
        """
        + tools_yaml
    )


def test_disabling_inspirecli_generation_skips_straight_to_external_tools(tmp_path):
    # "Enable InspireCLI generation" unchecked in the GUI (settings.enabled:
    # false in config.yaml) - InspireCLI must not even be attempted, only
    # externalTools should run.
    file = _write_config(
        tmp_path,
        _config_yaml_with_settings_disabled(
            tmp_path,
            """
        externalToolsEnabled: true
        externalTools:
          - path: "only_this.exe"
            arguments: ""
        """,
        ),
    )

    calls = []

    def _fake_run_external_tool(path, arguments, on_output=None, timeout_seconds=None, stop_event=None):
        calls.append(path)
        return 0

    messages = []
    with patch("inspirecli.runner.run_production") as mock_run, patch(
        "inspirecli.runner.run_external_tool", side_effect=_fake_run_external_tool
    ):
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    mock_run.assert_not_called()  # InspireCLI itself must never even be attempted
    assert calls == ["only_this.exe"]
    assert result.success is True
    assert any("disabled" in msg.lower() for _, msg in messages)


def test_disabling_inspirecli_generation_with_no_external_tools_is_a_successful_noop(tmp_path):
    file = _write_config(tmp_path, _config_yaml_with_settings_disabled(tmp_path))

    with patch("inspirecli.runner.run_production") as mock_run, patch(
        "inspirecli.runner.run_external_tool"
    ) as mock_tool:
        result = generate(file)

    mock_run.assert_not_called()
    mock_tool.assert_not_called()
    assert result.success is True


# --------------------------------------------------- externalToolsEnabled=False


def test_disabling_external_tools_skips_them_but_leaves_inspirecli_untouched(tmp_path):
    # "Enable External Tools" unchecked - the configured tool rows must stay
    # in config.yaml (this only turns off *running* them), and InspireCLI's
    # own generation must proceed completely normally either way.
    (tmp_path / "data").mkdir()
    file = _write_config(
        tmp_path,
        _config_yaml_with_external_tools(
            tmp_path,
            """
        externalToolsEnabled: false
        externalTools:
          - path: "first.exe"
            arguments: "-a"
        """,
        ),
    )

    messages = []
    with patch("inspirecli.runner.run_production") as mock_run, patch(
        "inspirecli.runner.run_external_tool"
    ) as mock_tool:
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    mock_run.assert_called_once()  # InspireCLI itself is unaffected by this flag
    mock_tool.assert_not_called()
    assert result.success is True
    assert any(
        level == "WARNING" and "external tools are disabled" in msg.lower() for level, msg in messages
    )


def test_disabling_external_tools_with_none_configured_logs_nothing_about_them(tmp_path):
    # The flag being off is irrelevant (and silent) when there's nothing
    # configured to run anyway - matches the "no externalTools at all" case.
    (tmp_path / "data").mkdir()
    file = _write_config(
        tmp_path,
        _config_yaml_with_external_tools(tmp_path, "\n        externalToolsEnabled: false\n"),
    )

    messages = []
    with patch("inspirecli.runner.run_production"), patch("inspirecli.runner.run_external_tool") as mock_tool:
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert result.success is True
    mock_tool.assert_not_called()
    assert not any("external tool" in msg.lower() for _, msg in messages)


def test_all_outputs_failing_skips_inspirecli_but_still_runs_external_tools(tmp_path):
    # Regression: with zero prepared commands, generate() used to write an
    # empty -multiple batch file and invoke InspireCLI on it anyway.
    (tmp_path / "data").mkdir()
    file = _write_config(
        tmp_path,
        _config_yaml_with_external_tools(
            tmp_path,
            """
        externalTools:
          - path: "after.exe"
        """,
        ),
    )

    with patch("inspirecli.runner.create_batch_command", side_effect=RuntimeError("boom")), patch(
        "inspirecli.runner.run_production"
    ) as mock_run, patch("inspirecli.runner.run_external_tool", return_value=0) as mock_tool:
        result = generate(file)

    assert result.success is False
    assert result.failure_count == result.total == 1
    assert "InspireCLI was not run" in result.message
    mock_run.assert_not_called()
    mock_tool.assert_called_once()
    assert not (tmp_path / "working" / "commands.txt").exists()


def test_no_outputs_configured_skips_inspirecli(tmp_path):
    (tmp_path / "data").mkdir()
    yaml_text = _base_config_yaml(tmp_path, read_sub_folders=False)
    yaml_text = yaml_text[: yaml_text.index("          outputs:")]
    file = _write_config(tmp_path, yaml_text)

    with patch("inspirecli.runner.run_production") as mock_run:
        result = generate(file)

    assert result.success is False
    assert result.total == 0
    assert "No outputs configured" in result.message
    mock_run.assert_not_called()


def test_failed_run_deletes_batch_file_when_it_contains_a_password(tmp_path):
    # M6: a ${database.password} paramInput puts the plaintext password into
    # commands.txt. On InspireCLI failure the file used to be kept for
    # troubleshooting - leaving the password on disk. It must be deleted.
    (tmp_path / "data").mkdir()
    yaml_text = _base_config_yaml(tmp_path, read_sub_folders=False) + """
        database:
          password: "db-s3cret"
        """
    yaml_text = yaml_text.replace(
        "          outputs:",
        "          paramInputs:\n"
        "            - moduleName: ParamInput1\n"
        "              command: dbPwd\n"
        '              value: "${database.password}"\n'
        "          outputs:",
    )
    file = _write_config(tmp_path, yaml_text)
    batch_file = tmp_path / "working" / "commands.txt"

    captured = {}

    def _fail(**kwargs):
        captured["batch_text"] = Path(kwargs["multi_text"]).read_text(encoding="utf-8")
        raise RuntimeError("boom")

    messages = []
    with patch("inspirecli.runner.run_production", side_effect=_fail):
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert "db-s3cret" in captured["batch_text"]  # precondition: secret really was in it
    assert result.success is False
    assert not batch_file.exists()
    assert any(level == "WARNING" and "contains credentials" in msg for level, msg in messages)


def test_failed_run_keeps_batch_file_and_says_where_when_it_has_no_secrets(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))

    messages = []
    with patch("inspirecli.runner.run_production", side_effect=RuntimeError("boom")):
        generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert (tmp_path / "working" / "commands.txt").exists()
    assert any("kept for troubleshooting" in msg for _, msg in messages)


def test_generate_puts_icm_branch_and_approval_state_into_the_wfd_path(tmp_path):
    # Regression: in -multiple mode InspireCLI ignored the global
    # -icmpreferredbranches/-icmapprovalstates and opened Main v28 instead of
    # Develop/DEV v30 - so they now go into the vcs path itself.
    (tmp_path / "data").mkdir()
    yaml_text = (
        _base_config_yaml(tmp_path, read_sub_folders=False)
        .replace('template: "template.wfd"', 'template: "vcs://Work/A B/Statement.wfd"')
        .replace('password: "icm-s3cret"', 'password: "icm-s3cret"\n          preferredBranches: "Develop"\n          approvalState: "DEV"')
    )
    file = _write_config(tmp_path, yaml_text)
    messages, captured = [], {}

    def _fake_run_production(**kwargs):
        captured["batch_text"] = Path(kwargs["multi_text"]).read_text(encoding="utf-8")

    with patch("inspirecli.runner.run_production", side_effect=_fake_run_production):
        result = generate(file, on_log=lambda msg, level: messages.append(msg))

    assert result.success is True
    assert captured["batch_text"].startswith('"vcs:B:Develop:S:DEV//Work/A B/Statement.wfd" -o "AllOutput"')
    assert "ICM: .wfd opened as vcs:B:Develop:S:DEV//Work/A B/Statement.wfd" in messages


def test_failed_inspirecli_run_counts_every_prepared_output_as_failed(tmp_path):
    # Regression: "Successful: 1 / Failed: 0" was printed after
    # "Inspire Production failed with exit code 3" - prepared != produced.
    (tmp_path / "data").mkdir()
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))
    messages = []
    with patch("inspirecli.runner.run_production", side_effect=RuntimeError("exit code 3")):
        result = generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    assert result.success is False
    assert (result.success_count, result.failure_count, result.total) == (0, 1, 1)
    log_text = "\n".join(msg for _, msg in messages)
    assert "Successful: 0" in log_text
    assert "Failed: 1" in log_text


def test_log_lines_have_configured_passwords_masked(tmp_path):
    (tmp_path / "data").mkdir()
    yaml_text = _base_config_yaml(tmp_path, read_sub_folders=False) + """
        database:
          password: "db-s3cret"
        """
    file = _write_config(tmp_path, yaml_text)

    def _echo(**kwargs):
        kwargs["on_output"]("Processing line 1 of 1: '... PWD=db-s3cret;'")

    messages = []
    with patch("inspirecli.runner.run_production", side_effect=_echo):
        generate(file, on_log=lambda msg, level: messages.append((level, msg)))

    log_text = "\n".join(msg for _, msg in messages)
    assert "db-s3cret" not in log_text
    assert "PWD=********;" in log_text


def test_mask_secrets_leaves_log_readable_for_very_short_passwords():
    # Regression: an icm.password of "p" turned every "p" in the log into
    # "********" (e.g. "vcs:B:Develo********").
    from types import SimpleNamespace

    from inspirecli.runner import mask_secrets

    config = SimpleNamespace(icm=SimpleNamespace(password="p"), database=SimpleNamespace(password="db-s3cret"))
    line = "vcs:B:Develop:S:DEV// PWD=db-s3cret;"
    assert mask_secrets(line, config) == "vcs:B:Develop:S:DEV// PWD=********;"


def test_pscli_engine_without_pscli_exe_is_refused(tmp_path):
    (tmp_path / "data").mkdir()
    yaml_text = _base_config_yaml(tmp_path, read_sub_folders=False) + """
        app:
          defaultProcessType: InspirePSCLI
        """
    file = _write_config(tmp_path, yaml_text)
    with patch("inspirecli.runner.run_production") as mock_run:
        result = generate(file)
    mock_run.assert_not_called()  # never silently falls back to the local InspireCLI
    assert result.success is False
    assert "InspirePSCLI" in result.message


def _pscli_config(tmp_path, extra_parameters=""):
    (tmp_path / "data").mkdir(exist_ok=True)
    pscli = tmp_path / "InspirePSCLI.exe"
    pscli.write_text("", encoding="utf-8")
    text = _base_config_yaml(tmp_path, read_sub_folders=False).replace(
        '          inspireCLI: "InspireCLI.exe"\n',
        f'          inspireCLI: "InspireCLI.exe"\n          inspirePSCLI: "{pscli.as_posix()}"\n',
    )
    text = text.replace("        parameters:\n", "        parameters:\n" + extra_parameters)
    text += """
        app:
          defaultProcessType: InspirePSCLI
        formatters:
          - {name: IPS-1, host: 127.0.0.1, port: 30354, httpPort: 8080}
          - {name: IPS-OFF, host: 127.0.0.1, port: 30355, enabled: false}
        """
    return _write_config(tmp_path, text)


class _FakeDispatcher:
    instances = []

    def __init__(self, pscli_path, formatters, emit, **kwargs):
        self.pscli_path, self.formatters, self.emit = pscli_path, formatters, emit
        self.kwargs = kwargs
        self.exit_code = _FakeDispatcher.exit_code
        _FakeDispatcher.instances.append(self)

    def close_workflows(self, wfds):
        self.closed = list(wfds)

    def run(self, jobs, first_job_alone=False):
        from inspirecli.pscli_dispatch import JobResult

        self.jobs, self.first_job_alone = jobs, first_job_alone
        self.emit("  [IPS-1] Running commandline ... PWD=icm-s3cret;", "INFO")
        return [JobResult(job, "IPS-1", self.exit_code, 1.0) for job in jobs]


def _run_pscli(file, exit_code=0, stop_event=None):
    _FakeDispatcher.instances = []
    _FakeDispatcher.exit_code = exit_code
    logs = []
    with patch("inspirecli.runner.Dispatcher", _FakeDispatcher), \
            patch("inspirecli.runner.run_production") as mock_run:
        result = generate(file, on_log=lambda msg, level: logs.append((level, msg)), stop_event=stop_event)
    mock_run.assert_not_called()
    return result, _FakeDispatcher.instances[0], logs


def test_pscli_engine_sends_prepared_outputs_to_the_enabled_formatters(tmp_path):
    result, dispatcher, logs = _run_pscli(_pscli_config(tmp_path))

    assert result.success
    assert (result.success_count, result.failure_count) == (1, 0)
    assert [f.name for f in dispatcher.formatters] == ["IPS-1"]  # unticked one left out
    job = dispatcher.jobs[0]
    assert job.label == "AllOutput"
    assert job.wfd == "template.wfd"
    assert "-tempdir" not in job.args
    assert job.args[:2] == ["-o", "AllOutput"]
    assert f"{tmp_path.as_posix()}/data/records.csv" in job.args  # unquoted value
    assert not any(a.startswith('"') for a in job.args)
    assert dispatcher.first_job_alone is False
    assert not (tmp_path / "working" / "commands.txt").exists()  # no batch file in this engine
    log_text = "\n".join(m for _, m in logs)
    assert "icm-s3cret" not in log_text  # server output is masked too


def test_pscli_engine_runs_first_job_alone_with_a_cacher(tmp_path):
    cacher = "          cachers:\n            - {name: C1, enabled: true}\n"
    _, dispatcher, _ = _run_pscli(_pscli_config(tmp_path, cacher))
    assert dispatcher.first_job_alone is True


def test_pscli_engine_failed_job_is_counted(tmp_path):
    result, _, logs = _run_pscli(_pscli_config(tmp_path), exit_code=1022)
    assert not result.success
    assert (result.success_count, result.failure_count) == (0, 1)
    assert any("1022 Unknown or no output" in m for _, m in logs)


def test_pscli_engine_without_any_used_formatter_is_refused(tmp_path):
    file = _pscli_config(tmp_path)
    file.write_text(file.read_text(encoding="utf-8").replace("httpPort: 8080}", "httpPort: 8080, enabled: false}"),
                    encoding="utf-8")
    with patch("inspirecli.runner.Dispatcher") as dispatcher:
        result = generate(file)
    dispatcher.assert_not_called()
    assert not result.success
    assert "Formatter" in result.message


def test_pscli_engine_with_the_wrong_exe_is_refused(tmp_path):
    file = _pscli_config(tmp_path)
    wrong = tmp_path / "InspireCLI.exe"
    wrong.write_text("", encoding="utf-8")
    file.write_text(file.read_text(encoding="utf-8").replace("InspirePSCLI.exe\"", "InspireCLI.exe\""), encoding="utf-8")
    with patch("inspirecli.runner.Dispatcher") as dispatcher:
        result = generate(file)
    dispatcher.assert_not_called()
    assert not result.success
    assert "Expected InspirePSCLI.exe" in result.message


def test_duplicate_output_is_warned_about(tmp_path):
    (tmp_path / "data").mkdir()
    text = _base_config_yaml(tmp_path, read_sub_folders=False) + """
            - moduleName: AllOutput
              fileType: PDF
              config: "${path.jobConfig}/GenFile.job"
        """
    logs = []
    with patch("inspirecli.runner.run_production"):
        generate(_write_config(tmp_path, text), on_log=lambda msg, level: logs.append((level, msg)))
    assert any(level == "WARNING" and "#2 AllOutput" in msg and "same as #1" in msg for level, msg in logs)


def test_every_run_writes_a_masked_log_file_in_the_inspire_log_dir(tmp_path):
    (tmp_path / "data").mkdir()
    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))

    def _echo(**kwargs):
        kwargs["on_output"]("Processing line 1 of 1: '... -icmpassword icm-s3cret'")

    with patch("inspirecli.runner.run_production", side_effect=_echo):
        generate(file)
    logs = list((tmp_path / "logs").glob("generate_*.log"))  # dir created on demand
    assert len(logs) == 1
    text = logs[0].read_text(encoding="utf-8")
    assert "Starting Inspire CLI generation..." in text  # lines from before the config loaded
    assert "Generation Summary:" in text
    assert "icm-s3cret" not in text
    assert "-icmpassword ********" in text


def test_unwritable_log_dir_only_warns(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "logs").write_text("a file, not a folder", encoding="utf-8")
    logs = []
    with patch("inspirecli.runner.run_production"):
        result = generate(_write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False)),
                          on_log=lambda msg, level: logs.append((level, msg)))
    assert result.success
    assert any(level == "WARNING" and "cannot write the run log" in msg for level, msg in logs)


def test_pscli_engine_works_without_icm_and_keeps_paths_as_they_are(tmp_path):
    file = _pscli_config(tmp_path)
    text = file.read_text(encoding="utf-8").replace('          password: "icm-s3cret"\n',
                                                    '          password: "icm-s3cret"\n          useIcm: false\n')
    text = text.replace('template: "template.wfd"', 'template: "vcs://Work/A/main.wfd"')
    text = text.replace("        icm:\n", "        icm:\n          preferredBranches: Develop\n")
    file.write_text(text, encoding="utf-8")
    result, dispatcher, _ = _run_pscli(file)
    assert result.success
    assert dispatcher.jobs[0].wfd == "vcs://Work/A/main.wfd"  # no branch put into the path


def test_cache_ready_check_looks_at_enabled_local_cache_files(tmp_path):
    from types import SimpleNamespace

    from inspirecli.app_config import CacherEntry
    from inspirecli.runner import _cache_ready_check

    cache = tmp_path / "cc.tsd"
    cachers = [CacherEntry("CC", True, str(cache)), CacherEntry("OFF", False, str(tmp_path / "x.tsd")),
               CacherEntry("VCS", True, "vcs://Work/c.tsd")]
    passes = [(SimpleNamespace(parameters=SimpleNamespace(cachers=cachers)), None)]
    ready = _cache_ready_check(passes)
    assert ready() is False
    cache.write_text("", encoding="utf-8")
    assert ready() is True
    assert _cache_ready_check([(SimpleNamespace(parameters=SimpleNamespace(cachers=cachers[1:])), None)]) is None


def _cacher_passes(*cachers):
    from types import SimpleNamespace

    return [(SimpleNamespace(parameters=SimpleNamespace(cachers=list(cachers))), None)]


def test_cache_ready_check_waits_for_every_ticked_cacher(tmp_path):
    from inspirecli.app_config import CacherEntry
    from inspirecli.runner import _cache_ready_check

    main, card, other = tmp_path / "main.tsd", tmp_path / "card.tsd", tmp_path / "other.tsd"
    logs = []
    ready = _cache_ready_check(
        _cacher_passes(
            CacherEntry("Main", True, str(main), wait_before_parallel=True),
            CacherEntry("Card", True, str(card), wait_before_parallel=True),
            CacherEntry("Other", True, str(other)),  # not ticked: never waited for
        ),
        lambda message, level: logs.append(message),
    )
    main.write_text("", encoding="utf-8")
    assert ready() is False  # "any file" would have said ready here
    card.write_text("", encoding="utf-8")
    assert ready() is True
    assert any("Main, Card" in m for m in logs)


def test_cache_ready_check_warns_about_a_ticked_cacher_it_cannot_check(tmp_path):
    from inspirecli.app_config import CacherEntry
    from inspirecli.runner import _cache_ready_check

    logs = []
    cache = tmp_path / "cc.tsd"
    ready = _cache_ready_check(
        _cacher_passes(
            CacherEntry("VCS", True, "vcs://Work/c.tsd", wait_before_parallel=True),
            CacherEntry("CC", True, str(cache)),
            CacherEntry("OffTicked", False, str(tmp_path / "off.tsd"), wait_before_parallel=True),
        ),
        lambda message, level: logs.append((level, message)),
    )
    assert logs == [("WARNING", "⚠ Cacher VCS: 'Wait' is ticked but its cache file cannot be checked from here "
                                "(vcs://Work/c.tsd) - not waited for")]
    cache.write_text("", encoding="utf-8")
    assert ready() is True  # falls back to "the first cache file"


def test_describe_cacher_mentions_wait():
    from inspirecli.app_config import CacherEntry
    from inspirecli.runner import _describe_cacher

    text = _describe_cacher(CacherEntry("CC", True, "D:/c.tsd", True, wait_before_parallel=True))
    assert text.endswith("cleared before this run, InspirePSCLI waits for it before running in parallel)")


def test_pscli_engine_passes_stop_and_timeout_and_skips_external_tools_after_a_stop(tmp_path):
    import threading

    file = _pscli_config(tmp_path)
    text = file.read_text(encoding="utf-8")
    indent = text.split("defaultProcessType:")[0].rsplit("\n", 1)[1]
    file.write_text(
        text.replace("defaultProcessType: InspirePSCLI", f"defaultProcessType: InspirePSCLI\n{indent}jobTimeoutMinutes: 30"),
        encoding="utf-8",
    )
    stop = threading.Event()
    stop.set()
    with patch("inspirecli.runner._run_external_tools") as tools:
        result, dispatcher, logs = _run_pscli(file, exit_code=3007, stop_event=stop)

    assert dispatcher.kwargs["stop_event"] is stop
    assert dispatcher.kwargs["job_timeout_seconds"] == 1800
    assert result.stopped
    assert not result.success
    assert (result.success_count, result.failure_count) == (0, 0)  # stopped, not failed
    assert any(m == "  Stopped: 1" for _, m in logs)
    tools.assert_not_called()
    assert any("External Tools skipped" in m for _, m in logs)


def test_pscli_engine_has_no_timeout_unless_configured(tmp_path):
    _, dispatcher, _ = _run_pscli(_pscli_config(tmp_path))
    assert dispatcher.kwargs["job_timeout_seconds"] is None


def test_stopped_inspirecli_run_is_reported_and_skips_external_tools(tmp_path):
    import threading

    from inspirecli.inspire_service import ProductionStopped

    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))
    (tmp_path / "data").mkdir(exist_ok=True)
    logs = []
    stop = threading.Event()
    stop.set()  # the Stop button - run_production then raises ProductionStopped
    with patch("inspirecli.runner.run_production", side_effect=ProductionStopped()), \
            patch("inspirecli.runner._run_external_tools") as tools:
        result = generate(file, on_log=lambda msg, level: logs.append((level, msg)), stop_event=stop)

    assert result.stopped
    assert not result.success
    assert "Stopped by user" in result.message
    tools.assert_not_called()
    assert not any(level == "ERROR" and "InspireCLI error" in m for level, m in logs)


def test_pscli_engine_closes_the_workflow_before_clearing_cache_files(tmp_path):
    # A run stopped earlier leaves the workflow open on IPS and its .tsd
    # locked (WinError 32 on delete) - close it first, then clear.
    cache = tmp_path / "cache.tsd"
    cache.write_text("old", encoding="utf-8")
    order = []
    cacher = (
        "          cachers:\n"
        f"            - {{name: C1, enabled: true, clearBeforeRun: true, path: '{cache.as_posix()}'}}\n"
    )
    real_clear = __import__("inspirecli.runner", fromlist=["_clear_cacher_files"])._clear_cacher_files

    def close(self, wfds):
        order.append(("close", list(wfds)))

    def clear(passes, emit):
        order.append(("clear", cache.exists()))
        return real_clear(passes, emit)

    with patch.object(_FakeDispatcher, "close_workflows", close), patch("inspirecli.runner._clear_cacher_files", clear):
        result, _, _ = _run_pscli(_pscli_config(tmp_path, cacher))

    assert order == [("close", ["template.wfd"]), ("clear", True)]
    assert result.success
    assert not cache.exists()


def test_pscli_engine_does_not_close_anything_without_a_cache_file_to_clear(tmp_path):
    cacher = "          cachers:\n            - {name: C1, enabled: true}\n"
    _, dispatcher, _ = _run_pscli(_pscli_config(tmp_path, cacher))
    assert not hasattr(dispatcher, "closed")


def test_describe_cacher_on_off_and_clear():
    from inspirecli.app_config import CacherEntry
    from inspirecli.runner import _describe_cacher

    assert _describe_cacher(CacherEntry(name="C1", enabled=False)) == "DataCacher C1: OFF"
    on = _describe_cacher(CacherEntry(name="C1", enabled=True, path="D:/c.tsd", clear_before_run=True))
    assert on == "DataCacher C1: ON  (cache file: D:/c.tsd, cleared before this run)"


def test_unknown_output_file_type_is_warned_and_left_to_the_job_config(tmp_path):
    from inspirecli.app_config import OutputSpec
    from inspirecli.config_loader import load
    from inspirecli.runner import _output_command

    file = _write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False))
    config = load(file)
    logs = []
    _, command = _output_command(config, OutputSpec("AllOutput", "x.job", "NOTATYPE"), lambda m, level: logs.append(m))
    assert any("Unknown file type 'NOTATYPE'" in m for m in logs)
    assert "-e" not in command


def test_data_output_file_type_reaches_the_command(tmp_path):
    from inspirecli.app_config import OutputSpec
    from inspirecli.config_loader import load
    from inspirecli.runner import _output_command

    config = load(_write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False)))
    logs = []
    _, command = _output_command(config, OutputSpec("Report", "x.job", "XLSX"), lambda m, level: logs.append(m))
    assert command[command.index("-dataoutputtype") + 1] == "XLSX"
    assert logs == []


def test_output_data_codec_reaches_the_command(tmp_path):
    from inspirecli.app_config import OutputSpec
    from inspirecli.config_loader import load
    from inspirecli.runner import _output_command

    config = load(_write_config(tmp_path, _base_config_yaml(tmp_path, read_sub_folders=False)))
    spec = OutputSpec.from_dict({"moduleName": "Report", "config": "x.job", "fileType": "CSV", "dataCodec": " UTF-8 "})
    _, command = _output_command(config, spec, lambda *_: None)
    assert command[command.index("-datacodec") + 1] == '"UTF-8"'
    assert OutputSpec.from_dict({"moduleName": "R", "config": "x.job", "dataCodec": ""}).data_codec is None


def test_stop_during_external_tools_skips_the_rest(tmp_path):
    from inspirecli import runner
    from inspirecli.app_config import ExternalToolSpec
    from inspirecli.external_tools import ExternalToolStoppedError

    stop = threading.Event()
    calls, logged = [], []

    def _fake_run_external_tool(path, arguments, on_output=None, timeout_seconds=None, stop_event=None):
        calls.append(path)
        if path == "second.exe":
            stop.set()  # Stop pressed while the second tool runs
            raise ExternalToolStoppedError(path)
        return 0

    config = MagicMock(external_tools_enabled=True, external_tools=[
        ExternalToolSpec(path=name) for name in ("first.exe", "second.exe", "third.exe", "fourth.exe")
    ])
    with patch("inspirecli.runner.run_external_tool", side_effect=_fake_run_external_tool):
        runner._run_external_tools(config, lambda text, level: logged.append(text), stop)

    assert calls == ["first.exe", "second.exe"]
    assert "  ⏹ Stopped" in logged
    assert "External Tools stopped - 2 tool(s) not run." in logged
