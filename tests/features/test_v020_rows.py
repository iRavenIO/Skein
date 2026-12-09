"""Stage 12, T12.11: the two rows of the test matrix that Stage 12 adds."""

import json
from pathlib import Path

import pytest

from skein.cli import main
from tests.features.support import feature
from tests.support.drivers import (  # noqa: F401
    SECRET,
    clean_environment,
    run,
    set_environment,
    settings_project,
    write_settings,
)
from tests.support.runlog import BASE_FIELDS, log_path, read_records

DESCRIBE = "\n  Scenario: Main\n    Then describe the notes hello\n    Then count the notes 3\n"


def test_row_64_settings_resolve_from_file_environment_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch, SKEIN_DRIVERS__NOTES__TIMEOUT_S="5")
    write_settings(root, "notes", "url: https://file.example\nretry:\n  max: 4\n")
    result = run(root, feature(root, DESCRIBE))
    assert result.status == "passed", result.explain()
    seen = result.outputs("describe_the_notes")
    assert seen["url"] == "https://file.example"  # the file beats the environment
    assert seen["timeout_s"] == 5.0  # the environment beats the default
    assert seen["retries"] == 4  # a group, from the file
    assert seen["token"] == "***"  # the secret came from the environment, and is masked
    monkeypatch.chdir(root)
    assert main(["config", "notes", "--json"]) == 0
    shown = {s["address"]: s for s in json.loads(capsys.readouterr().out)["settings"]}
    assert shown["drivers.notes.url"]["source"] == "file"
    assert shown["drivers.notes.timeout_s"]["source"] == "env"
    assert (
        shown["drivers.notes.token"]["source"] == "env"
        and shown["drivers.notes.token"]["value"] == "***"
    )
    assert shown["drivers.notes.retry.max"]["source"] == "file"
    assert SECRET not in json.dumps(shown)
    monkeypatch.delenv("SKEIN_DRIVERS__NOTES__TIMEOUT_S")
    (root / "config/drivers/notes.yaml").unlink()
    monkeypatch.setenv("SKEIN_DRIVERS__NOTES__URL", "https://env.example")
    again = run(root, feature(root, DESCRIBE))
    assert again.outputs("describe_the_notes")["timeout_s"] == 30.0  # the default


def test_row_65_every_record_of_the_run_log_has_every_base_field(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    result = run(root, feature(root, DESCRIBE))
    assert result.status == "passed", result.explain()
    found = read_records(log_path(root, result))
    assert {r["source"] for r in found} == {"core", "step", "driver"}
    assert all(set(r) == BASE_FIELDS for r in found)
    assert len({r["record_id"] for r in found}) == len(found)
    for record in (r for r in found if r["source"] != "core"):
        assert record["line"] and record["scenario"] == "Main" and record["frame"] == "root"
        assert record["keyword"] == "Then" and record["step"] and record["step_id"]
    assert all(r["run_id"] == result.id and r["feature"] == "test" for r in found)
