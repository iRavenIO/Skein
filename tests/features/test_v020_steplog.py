"""Stage 12, T12.5: a step and its driver write structured records to step.jsonl."""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.features.support import feature
from tests.support.drivers import (  # noqa: F401
    SECRET,
    clean_environment,
    run,
    set_environment,
    settings_project,
)

TWO_LINES = """
  Scenario: Main
    Then count the notes 5
    Then describe the notes hello
"""


def records(root: Path, run_dir: Path, ref: str) -> list[dict[str, Any]]:
    lines = next(run_dir.glob(f"steps/*-{ref}/attempt-1/step.jsonl")).read_text().splitlines()
    return [json.loads(line) for line in lines]


def test_a_step_and_its_driver_write_records_with_the_base_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    result = run(root, feature(root, TWO_LINES))
    assert result.status == "passed", result.explain()
    assert result.dir is not None
    [driver_record] = records(root, result.dir, "count_the_notes")
    assert driver_record["source"] == "driver" and driver_record["driver"] == "notes"
    assert driver_record["message"] == "counting 5 notes"
    assert driver_record["fields"] == {"notes": 5}
    assert driver_record["feature"] == "test" and driver_record["scenario"] == "Main"
    assert driver_record["line"] == 4 and driver_record["keyword"] == "Then"
    assert driver_record["step"] == "count_the_notes"
    assert driver_record["step_id"].endswith("count_the_notes")
    assert driver_record["run_id"] == result.id and driver_record["frame"]
    assert driver_record["record_id"] == f"{result.id}/1/run/1/1"
    [step_record] = records(root, result.dir, "describe_the_notes")
    assert step_record["source"] == "step" and step_record["driver"] is None
    assert step_record["line"] == 5 and step_record["execution"] == 2


def test_no_secret_reaches_step_jsonl(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = settings_project(tmp_path)
    set_environment(monkeypatch)
    result = run(root, feature(root, TWO_LINES))
    assert result.dir is not None
    [step_record] = records(root, result.dir, "describe_the_notes")
    assert step_record["message"] == "token is ***"
    for path in result.dir.rglob("step.jsonl"):
        assert SECRET not in path.read_text()
