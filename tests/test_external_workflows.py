"""External Workflows section: `-extwfd<module> "<child .wfd>"` with the ICM
branch / approval state put into vcs paths (InspireCLI applies neither
-icmpreferredbranches nor -icmapprovalstates to child workflows)."""

import textwrap
from pathlib import Path
from unittest.mock import patch

from inspirecli.app_config import ParametersConfig
from inspirecli.inspire_service import (
    WorkflowExternal,
    create_batch_command,
    parse_workflow_external_workflows,
    parse_workflow_inputs,
    parse_workflow_param_inputs,
)
from inspirecli.runner import generate

HELP = """\
Workflow parameters:
-difPostFunction Location
  Script file
-extwfdCrlWfd Location
  External workflow
-extwfdGovWfd Location
  External workflow
-jobNameParamInput1 String
  JobName
Outputs:
Print_PS (Output)
"""

CHILD = "vcs://Work/5_KTC (TKTC)/TKTC-KTC-Credit_Card_Statement/KTC_STM_CRL_EXTERNAL_ALL_PART.wfd"


def test_extwfd_modules_are_read_from_help():
    assert parse_workflow_external_workflows(HELP) == [WorkflowExternal("CrlWfd"), WorkflowExternal("GovWfd")]


def test_extwfd_is_not_mistaken_for_an_input_or_param():
    assert [i.name for i in parse_workflow_inputs(HELP)] == ["PostFunction"]
    assert [(p.command, p.module) for p in parse_workflow_param_inputs(HELP)] == [("jobName", "ParamInput1")]


def test_config_reads_external_workflows_and_old_configs_have_none():
    params = ParametersConfig.from_dict({"externalWorkflows": {"CrlWfd": f" {CHILD} ", "GovWfd": None}})
    assert params.external_workflows == {"CrlWfd": CHILD, "GovWfd": ""}
    assert ParametersConfig.from_dict({}).external_workflows == {}


def test_batch_command_renders_extwfd_and_skips_empty_paths():
    command = create_batch_command(
        wfd_path="t.wfd", output_name="Out", output_filename=None, config_path="o.job", inputs={},
        param_inputs=[], output_type=None, working_path="w",
        external_workflows={"CrlWfd": "vcs:B:Develop:S:DEV//Work/c.wfd", "GovWfd": ""},
    )
    i = command.index("-extwfdCrlWfd")
    assert command[i + 1] == '"vcs:B:Develop:S:DEV//Work/c.wfd"'
    assert "-extwfdGovWfd" not in command


def _config(tmp_path, externals_yaml):
    text = f"""\
        settings:
          inspireLog: "{tmp_path.as_posix()}/logs"
          commandLine: "{tmp_path.as_posix()}/working/commands.txt"
          temp: "{tmp_path.as_posix()}/working"
          template: "vcs://Work/master.wfd"
        tools:
          inspireCLI: "InspireCLI.exe"
        path:
          input: "{tmp_path.as_posix()}/data"
          output: "{tmp_path.as_posix()}/out"
          jobConfig: "{tmp_path.as_posix()}/job"
        icm:
          server: "s"
          user: "u"
          password: "p"
          preferredBranches: "Develop"
          approvalState: "DEV"
        parameters:
          externalWorkflows:
{externals_yaml}
          outputs:
            - moduleName: AllOutput
              config: "x.job"
        """
    file = tmp_path / "config.yaml"
    file.write_text(textwrap.dedent(text), encoding="utf-8")
    return file


def test_generate_puts_branch_and_state_into_each_external_workflow(tmp_path):
    (tmp_path / "data").mkdir()
    externals = (
        f'            CrlWfd: "{CHILD}"\n'
        '            GovWfd: "vcs:FBNI:Develop//Work/gov.wfd"\n'  # explicit parameters win
        '            LocalWfd: "D:/wfd/local.wfd"\n'
    )
    captured, logs = {}, []

    def fake_run(**kwargs):
        captured["batch"] = Path(kwargs["multi_text"]).read_text(encoding="utf-8")

    with patch("inspirecli.runner.run_production", side_effect=fake_run):
        result = generate(_config(tmp_path, externals), on_log=lambda message, level: logs.append(message))

    assert result.success
    batch = captured["batch"]
    assert '-extwfdCrlWfd "vcs:B:Develop:S:DEV//Work/5_KTC (TKTC)/TKTC-KTC-Credit_Card_Statement/' in batch
    assert '-extwfdGovWfd "vcs:FBNI:Develop//Work/gov.wfd"' in batch
    assert '-extwfdLocalWfd "D:/wfd/local.wfd"' in batch
    assert any(m.startswith("External workflow CrlWfd: vcs:B:Develop:S:DEV//") for m in logs)
