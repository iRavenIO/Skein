import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein

STEPS = (
    "from skein import Result, then\n"
    '@then("make {n:int}", outputs={"n": int})\n'
    "def make(ctx, n):\n"
    '    """Make."""\n'
    '    return Result(0, outputs={"n": n})\n'
)


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/make.py").write_text(STEPS)
    return Skein(tmp_path)


def run(project: Skein, body: str, inputs: dict[str, Any] | None = None) -> Any:
    path = Path(project.root) / "test.feature"
    path.write_text("FEATURE: Test\n" + body)
    result = project.run(path, inputs, executor="inline")
    assert result.status == "passed", result.explain()
    return result


def test_outputs_of_a_called_scenario_are_readable_by_the_caller(project: Skein) -> None:
    result = run(
        project,
        "  SCENARIO: Main\n"
        "    RUN [Produce]\n"
        "      AS [called]\n"
        "    THEN make {produce.inner.n}\n"
        "      AS [after]\n"
        "  SCENARIO: Produce\n"
        "    THEN make 7\n"
        "      AS [inner]\n",
    )
    assert result.outputs("after") == {"n": 7}
    assert result.path == ("Main", "Produce")
    types = [e["frame"] for e in result.executions]
    assert types == ["root", "root", "root"]


def test_return_value_under_as(project: Skein) -> None:
    result = run(
        project,
        "  SCENARIO: Main\n"
        "    RUN [Produce]\n"
        "      AS [produced]\n"
        "    THEN make {produced.value}\n"
        "      AS [after]\n"
        "  SCENARIO: Produce\n"
        "    THEN make 7\n"
        "      AS [inner]\n"
        "    RETURN {inner.n}\n",
    )
    assert result.outputs("produced") == {"value": 7}
    assert result.outputs("after") == {"n": 7}


def test_a_scenario_without_return_commits_nothing_for_the_run_line(project: Skein) -> None:
    result = run(
        project,
        "  SCENARIO: Main\n    RUN [Produce]\n      AS [produced]\n"
        "  SCENARIO: Produce\n    THEN make 1\n      AS [inner]\n",
    )
    with pytest.raises(KeyError):
        result.outputs("produced")
    assert result.outputs("produce.inner") == {"n": 1}


def test_return_in_the_entry_scenario_ends_the_run(project: Skein) -> None:
    result = run(
        project, "  SCENARIO: Main\n    THEN make 1\n      AS [first]\n    RETURN {first.n}\n"
    )
    assert result.outputs("first") == {"n": 1}
    assert [record["result"] for e in result.executions for record in e["attempts"]][0]["code"] == 0


def test_a_run_line_produces_value_only_when_its_scenario_returns(project: Skein) -> None:
    path = Path(project.root) / "plan.feature"
    path.write_text(
        "FEATURE: Test\n  SCENARIO: Main\n"
        "    RUN [Produce]\n      AS [produced]\n"
        "    THEN make {produced.value}\n      AS [after]\n"
        "  SCENARIO: Produce\n    THEN make 1\n      AS [inner]\n"
    )
    assert project.plan(path).problems


NONE_RETURN = (
    "  SCENARIO: Main\n    RUN [Produce]\n      AS [produced]\n    THEN make 2\n      AS [after]\n"
    "  SCENARIO: Produce\n    RETURN {input.nothing?}\n"
)


def test_a_returned_none_commits_a_null_value(project: Skein) -> None:
    result = run(project, NONE_RETURN)
    assert result.status == "passed", result.explain()
    assert result.outputs("produced") == {"value": None}
    assert result.outputs("after") == {"n": 2}


def test_a_returned_none_is_committed_when_a_run_resumes_after_the_return(
    project: Skein,
) -> None:
    result = run(project, NONE_RETURN)
    records = [json.loads(line) for line in (result.dir / "journal.jsonl").read_text().splitlines()]
    last_return = max(i for i, r in enumerate(records) if r["type"] == "return")
    assert records[last_return]["returned"] is True
    keep = records[: last_return + 1]
    # Drop the commit that followed the return, as a crash between the two would.
    (result.dir / "journal.jsonl").write_text("".join(json.dumps(r) + "\n" for r in keep))
    resumed = project.resume(result.id, executor="inline")
    assert resumed.status == "passed", resumed.explain()
    assert resumed.outputs("produced") == {"value": None}
