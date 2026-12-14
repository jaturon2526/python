"""runner._clear_cacher_files: deletes .tsd cache files ticked "Clear"
before InspireCLI runs - strictly, since it deletes files."""

import textwrap
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from inspirecli.app_config import CacherEntry
from inspirecli.runner import _clear_cacher_files, generate


def _passes(*cachers):
    return [(SimpleNamespace(parameters=SimpleNamespace(cachers=list(cachers))), None)]


def _run(passes):
    logs = []
    ok = _clear_cacher_files(passes, lambda message, level: logs.append((level, message)))
    return ok, logs


def test_ticked_tsd_file_is_deleted(tmp_path):
    cache = tmp_path / "credit-card.tsd"
    cache.write_text("old cache")
    ok, logs = _run(_passes(CacherEntry("CacherCreditCard", True, str(cache), clear_before_run=True)))
    assert ok
    assert not cache.exists()
    assert any("cleared cache file" in message for _, message in logs)


def test_unticked_or_disabled_rows_keep_their_file(tmp_path):
    keep_a, keep_b = tmp_path / "a.tsd", tmp_path / "b.tsd"
    keep_a.write_text("x")
    keep_b.write_text("x")
    ok, _ = _run(_passes(
        CacherEntry("A", True, str(keep_a), clear_before_run=False),
        CacherEntry("B", False, str(keep_b), clear_before_run=True),  # cache not used -> nothing to protect
    ))
    assert ok
    assert keep_a.exists()
    assert keep_b.exists()


def test_missing_file_is_fine(tmp_path):
    ok, logs = _run(_passes(CacherEntry("C", True, str(tmp_path / "none.tsd"), clear_before_run=True)))
    assert ok
    assert any("no cache file to clear" in message for _, message in logs)


def test_non_tsd_paths_folders_and_unresolved_placeholders_are_never_deleted(tmp_path):
    data = tmp_path / "statement.csv"
    data.write_text("real data")
    folder = tmp_path / "cache.tsd"
    folder.mkdir()
    ok, logs = _run(_passes(
        CacherEntry("Csv", True, str(data), clear_before_run=True),
        CacherEntry("Dir", True, str(folder), clear_before_run=True),
        CacherEntry("Ph", True, "${path.nope}/x.tsd", clear_before_run=True),
        CacherEntry("Vcs", True, "vcs://Work/x.tsd", clear_before_run=True),
    ))
    assert ok
    assert data.exists()
    assert folder.is_dir()
    assert sum(level == "WARNING" for level, _ in logs) == 4


def test_a_file_that_cannot_be_deleted_stops_the_run(tmp_path):
    cache = tmp_path / "locked.tsd"
    cache.write_text("x")
    with patch.object(Path, "unlink", side_effect=PermissionError("in use")):
        ok, logs = _run(_passes(CacherEntry("C", True, str(cache), clear_before_run=True)))
    assert not ok
    assert any(level == "ERROR" for level, _ in logs)


def test_each_subfolder_pass_clears_its_own_cache(tmp_path):
    a, b = tmp_path / "A" / "c.tsd", tmp_path / "B" / "c.tsd"
    for f in (a, b):
        f.parent.mkdir()
        f.write_text("x")
    passes = _passes(CacherEntry("C", True, str(a), clear_before_run=True)) + _passes(
        CacherEntry("C", True, str(b), clear_before_run=True)
    )
    ok, _ = _run(passes)
    assert ok
    assert not a.exists()
    assert not b.exists()


def _config(tmp_path, cache_path):
    text = f"""\
        settings:
          inspireLog: "{tmp_path.as_posix()}/logs"
          commandLine: "{tmp_path.as_posix()}/working/commands.txt"
          temp: "{tmp_path.as_posix()}/working"
          template: "template.wfd"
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
        parameters:
          cachers:
            - name: CacherCreditCard
              enabled: true
              clearBeforeRun: true
              path: "{cache_path}"
          outputs:
            - moduleName: AllOutput
              config: "${{path.jobConfig}}/x.job"
        """
    file = tmp_path / "config.yaml"
    file.write_text(textwrap.dedent(text), encoding="utf-8")
    return file


def test_generate_clears_the_cache_before_running_inspirecli(tmp_path):
    (tmp_path / "data" / "cache").mkdir(parents=True)
    cache = tmp_path / "data" / "cache" / "credit-card.tsd"
    cache.write_text("stale")
    seen = {}
    with patch("inspirecli.runner.run_production", side_effect=lambda **_: seen.setdefault("exists", cache.exists())):
        result = generate(_config(tmp_path, "${path.input}/cache/credit-card.tsd"))
    assert result.success
    assert seen["exists"] is False


def test_generate_stops_when_the_cache_cannot_be_deleted(tmp_path):
    (tmp_path / "data").mkdir()
    cache = tmp_path / "data" / "c.tsd"
    cache.write_text("stale")
    with patch.object(Path, "unlink", side_effect=PermissionError("in use")), \
         patch("inspirecli.runner.run_production") as run:
        result = generate(_config(tmp_path, "${path.input}/c.tsd"))
    assert result.success is False
    assert "could not be deleted" in result.message
    run.assert_not_called()
