"""Stage 12, T12.3: settings in planning, in the job and at the worker."""

import json
from pathlib import Path

import pytest

from skein import Skein
from tests.features.support import feature
from tests.support.drivers import (  # noqa: F401
    FEATURE,
    SECRET,
    clean_environment,
    run,
    set_environment,
    settings_project,
    write_settings,
)
from tests.support.resume import cut, records, resume


def project(tmp_path: Path, body: str = FEATURE) -> tuple[Path, Path]:
    root = settings_project(tmp_path)
    return root, feature(root, body)


def test_a_missing_setting_stops_the_run_with_c003(tmp_path: Path) -> None:
    root, path = project(tmp_path)
    result = run(root, path)
    assert (result.status, result.exit_status) == ("invalid", 2)
    assert result.dir is None  # nothing ran, no run.started
    assert sorted(p.message for p in result.problems if p.code == "C003") == [
        "drivers.notes.token is required and has no value",
        "drivers.notes.url is required and has no value",
    ]
    planned = Skein(root).plan(path)
    assert {p.code for p in planned.problems} == {"C003"}  # skein plan and skein check say so


def test_settings_from_the_yaml_file_and_defaults(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, path = project(tmp_path)
    write_settings(root, "notes", "url: https://file.example\nretry:\n  max: 5\n")
    set_environment(monkeypatch)
    result = run(root, path)
    assert result.status == "passed", result.explain()
    out = result.outputs("describe_the_notes")
    assert (out["url"], out["timeout_s"], out["retries"]) == ("https://file.example", 30.0, 5)
    assert out["token_length"] == len(SECRET)


def test_settings_from_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, path = project(tmp_path)
    set_environment(
        monkeypatch, SKEIN_DRIVERS__NOTES__TIMEOUT_S="7.5", SKEIN_DRIVERS__NOTES__RETRY__MAX="2"
    )
    result = run(root, path)
    assert result.status == "passed", result.explain()
    out = result.outputs("describe_the_notes")
    assert (out["url"], out["timeout_s"], out["retries"]) == ("https://env.example", 7.5, 2)


def test_settings_from_the_env_file_and_the_file_beats_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, path = project(tmp_path)
    env_file = tmp_path / "secrets.env"
    env_file.write_text(
        f"SKEIN_DRIVERS__NOTES__URL=https://envfile.example\nSKEIN_DRIVERS__NOTES__TOKEN={SECRET}\n"
    )
    result = run(root, path, env_file=env_file)
    assert result.status == "passed", result.explain()
    assert result.outputs("describe_the_notes")["url"] == "https://envfile.example"
    write_settings(root, "notes", "url: https://file.example\n")
    monkeypatch.setenv("SKEIN_DRIVERS__NOTES__URL", "https://shell.example")
    result = run(root, path, env_file=env_file)
    assert result.outputs("describe_the_notes")["url"] == "https://file.example"


def test_a_secret_in_the_yaml_file_is_c004(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, path = project(tmp_path)
    file = write_settings(root, "notes", f"url: u\ntoken: {SECRET}\n")
    set_environment(monkeypatch)
    result = run(root, path)
    assert (result.status, result.exit_status) == ("invalid", 2)
    (problem,) = result.problems
    assert problem.code == "C004" and problem.location is not None
    assert (problem.location.file, problem.location.line) == (str(file), 2)
    assert SECRET not in problem.message + (problem.hint or "")


def test_a_secret_reaches_the_driver_and_never_the_run_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, path = project(tmp_path)
    set_environment(monkeypatch)
    result = run(root, path)
    assert result.status == "passed", result.explain()
    assert result.dir is not None
    out = result.outputs("describe_the_notes")
    assert out["token_length"] == len(SECRET)  # the driver had it
    assert out["token"] != SECRET  # the output is masked
    folder = result.dir
    leaked = [
        p for p in folder.rglob("*") if p.is_file() and SECRET in p.read_text(errors="ignore")
    ]
    assert leaked == []
    log = next(folder.glob("steps/*/attempt-1/step.log")).read_text()
    assert "token is" in log and SECRET not in log
    job = json.loads(next(folder.glob("steps/*/attempt-1/job.json")).read_text())
    binding = job["drivers"]["notes"]
    assert binding["settings"]["url"] == "https://env.example"
    assert "token" not in binding["settings"]
    assert binding["secret_settings"] == {"token": "SKEIN_DRIVERS__NOTES__TOKEN"}
    assert "SKEIN_DRIVERS__NOTES__TOKEN" in job["secret_names"]


def test_the_step_does_not_see_the_drivers_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = FEATURE + "    THEN read the environment of the step\n"
    root, path = project(tmp_path, body)
    set_environment(monkeypatch)
    result = run(root, path)
    assert result.status == "passed", result.explain()
    assert result.outputs("read_the_environment")["names"] == []


def test_with_uses_the_other_bindings_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    body = """
  SCENARIO: Main
    THEN describe the notes hello
      AS [first]
    THEN describe the notes again
      WITH notes = other
      AS [second]
"""
    root, path = project(tmp_path, body)
    with (root / "skein.toml").open("a") as stream:
        stream.write('\n[drivers.other]\nuse = "tests.support.drivers:NotesImpl"\n')
    write_settings(root, "notes", "url: https://one.example\n")
    write_settings(root, "other", "url: https://two.example\n")
    set_environment(monkeypatch, SKEIN_DRIVERS__OTHER__TOKEN="other-tkn-77")
    result = run(root, path)
    assert result.status == "passed", result.explain()
    assert result.outputs("first")["url"] == "https://one.example"
    assert result.outputs("second")["url"] == "https://two.example"
    assert result.outputs("second")["token_length"] == len("other-tkn-77")


def test_only_the_bindings_a_plan_uses_are_resolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, path = project(tmp_path)
    with (root / "skein.toml").open("a") as stream:
        stream.write('\n[drivers.unused]\nuse = "tests.support.drivers:NotesImpl"\n')
    set_environment(monkeypatch)  # `unused` has no settings at all
    assert run(root, path).status == "passed"


def test_resume_after_the_yaml_file_changed_uses_the_new_value(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = FEATURE + "    THEN describe the notes again\n      AS [again]\n"
    root, path = project(tmp_path, body)
    write_settings(root, "notes", "url: https://before.example\n")
    set_environment(monkeypatch)
    first = run(root, path)
    assert first.status == "passed", first.explain()
    every = records(first)
    second_job = [i for i, r in enumerate(every) if r["type"] == "attempt.started"][1]
    cut(first, second_job)
    write_settings(root, "notes", "url: https://after.example\n")
    resumed = resume(root, first)  # no --force: settings are not in the plan hash
    assert resumed.status == "passed", resumed.explain()
    assert resumed.outputs("again")["url"] == "https://after.example"
    assert resumed.outputs("describe_the_notes")["url"] == "https://before.example"


def test_a_driver_without_a_config_works_as_before(tmp_path: Path) -> None:
    root = settings_project(tmp_path, binding="")
    path = feature(root, "\n  SCENARIO: Main\n    THEN read the environment of the step\n")
    result = run(root, path)
    assert result.status == "passed", result.explain()
