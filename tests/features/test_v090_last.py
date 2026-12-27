"""T20.6: `{last.started}`, `{last.finished}` and `{last.run}` (docs/09 · The last run)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.results import Run
from skein.model.controls import Stop
from tests.support.v021 import journal, project, write

READ = (
    "  THEN work {last.started}\n    AS [since]\n"
    "  THEN work {last.finished}\n    AS [until]\n"
    "  THEN work run {last.run}\n    AS [which]\n"
)


def values(run: Run) -> list[str]:
    assert run.status == "passed", run.explain()
    return [str(run.outputs(key)["value"]).strip() for key in ("since", "until", "which")]


def data(run: Run) -> dict[str, Any]:
    assert run.dir is not None
    found: dict[str, Any] = json.loads((run.dir / "run.json").read_text())
    return found


def go(root: Path, path: Path, **options: Any) -> Run:
    return Skein(root).run(path, **{"executor": "inline", **options})


@pytest.mark.parametrize(
    ("start", "config", "before"),
    [
        ("  START every 5 min\n", "", timedelta(minutes=5)),
        ("  START every {config.often}\n", '[config]\noften = "2 h"\n', timedelta(hours=2)),
        ("  START every day at 07:00\n", "", timedelta(hours=24)),
        ("", "", timedelta(hours=24)),
    ],
)
def test_the_first_run(tmp_path: Path, start: str, config: str, before: timedelta) -> None:
    root = project(tmp_path, "", config)
    run = go(root, write(root, start + READ))
    since, until, which = values(run)
    began = datetime.fromisoformat(data(run)["started"])
    assert began - datetime.fromisoformat(since) == before
    assert (until, which) == (since, "run")


def test_the_next_run_has_the_times_of_the_last_one(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(root, READ)
    first = data(go(root, path))
    second = go(root, path)
    assert values(second) == [first["started"], first["finished"], f"run {first['id']}"]
    assert journal(second)[0]["last"] == {
        "started": first["started"],
        "finished": first["finished"],
        "run": first["id"],
    }


def test_only_a_run_of_this_flow_that_passed_counts(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(root, READ + "  THEN work {input.how}\n")
    first = go(root, path, inputs={"how": "well"})
    assert go(root, path, inputs={"how": "bad"}).status == "failed"
    assert go(root, path, inputs={"how": "well"}, dry_run=True).status == "passed"
    assert go(root, write(root, "  THEN work one\n", "other.skein")).status == "passed"
    assert values(go(root, path, inputs={"how": "well"}))[2] == f"run {first.id}"


def test_a_run_that_passed_with_failed_passes_counts(tmp_path: Path) -> None:
    body = (
        "  RUN [Every one]\n" + READ + "\n  SCENARIO OUTLINE: Every one\n    THEN work {item}\n\n"
        "    PER [item] IN {input.items}\n      ALLOW {50%} FAILURES\n"
    )
    root = project(tmp_path)
    path = write(root, body)
    first = go(root, path, inputs={"items": ["bad", "good"]})
    assert first.exit_status == 5, first.explain()
    assert values(go(root, path, inputs={"items": ["good"]}))[2] == f"run {first.id}"


def test_a_resume_and_a_rerun_see_the_same_values(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(root, READ)
    first = go(root, path)
    paused = go(root, path, stop=Stop.to(2))
    assert paused.status == "paused" and paused.id is not None
    third = go(root, path)
    resumed = Skein(root).resume(paused.id, executor="inline")
    assert values(resumed)[2] == f"run {first.id}"
    assert third.id is not None
    again = Skein(root).rerun(third.id, "which", executor="inline")
    assert values(again)[2] == f"run {first.id}"


def test_a_flow_that_does_not_ask_has_no_record(tmp_path: Path) -> None:
    root = project(tmp_path)
    assert "last" not in journal(go(root, write(root, "  THEN work one\n")))[0]


def test_the_values_in_a_doc_string_and_a_return(tmp_path: Path) -> None:
    root = project(tmp_path)
    run = go(root, write(root, "  THEN work one\n  RETURN {last.run} AS [before]\n"))
    assert run.status == "passed", run.explain()
    assert data(run)["returned"] == {"before": ""}


@pytest.mark.parametrize("text", ["{last.stopped}", "{last.started.day}"])
def test_an_unknown_fact(tmp_path: Path, text: str) -> None:
    root = project(tmp_path)
    (problem,) = Skein(root).plan(write(root, f"  THEN work {text}\n")).problems
    assert problem.code == "D007"
    assert problem.hint == "Use {last.started}, {last.finished} or {last.run}."


def test_last_is_a_reserved_word(tmp_path: Path) -> None:
    root = project(tmp_path)
    problems = Skein(root).plan(write(root, "  THEN work one\n    AS [last]\n")).problems
    assert [p.code for p in problems] == ["P011"]
