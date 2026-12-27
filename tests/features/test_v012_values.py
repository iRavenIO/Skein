"""Stage 11, T11.1: Rows values through the context, the job and the planner."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.testing import plan_flow, run_flow
from tests.features.support import feature
from tests.support.rows import large_project


@pytest.mark.own_executor
def test_rows_pass_from_one_step_to_the_next(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    path = feature(
        root,
        """
  SCENARIO: Main
    THEN index 3 test rows
    THEN use the rows {index_test_rows.rows}
    THEN take the number {index_test_rows.rows.count}
""",
    )
    run = run_flow(path, root=root)
    assert run.status == "passed", run.explain()
    assert run.dir is not None
    used = run.outputs("use_rows")
    assert (used["count"], used["first"]) == (3, 0)
    assert Path(used["source"]) == run.dir / "steps/0001-index_test_rows/files/rows.jsonl"
    assert run.outputs("take_the_number") == {"n": 3}
    stored = run.outputs("index_test_rows")["rows"]
    assert stored["$type"] == "Rows" and stored["root"] == "run"
    assert stored["source"] == "steps/0001-index_test_rows/files/rows.jsonl"
    context = json.loads((run.dir / "context/root.json").read_text())
    assert context["outputs"]["index_test_rows"]["rows"] == stored
    job = json.loads((run.dir / "steps/0002-use_rows/attempt-1/job.json").read_text())
    assert job["params"]["r"] == stored
    assert stored["source"] in job["inputs"]
    assert stored["index"]["$file"] in job["inputs"]


def test_a_wrong_value_for_a_rows_parameter_is_a_plan_problem(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    path = feature(
        root,
        """
  SCENARIO: Main
    THEN take the number 3
    THEN use the rows {take_the_number.n}
    THEN use the rows {input.rows}
      AS [second]
    THEN index 3 test rows
    THEN take the number {index_test_rows.rows.nothing}
      AS [third]
""",
    )
    problems = plan_flow(path, {"rows": "data.csv"}, root=root)
    codes = sorted(problem.code for problem in problems)
    assert codes == ["D004", "D009", "D010"], problems
    lines = {p.code: p.location.line if p.location else 0 for p in problems}
    assert lines == {"D004": 5, "D009": 6, "D010": 9}


def test_a_rows_parameter_takes_no_literal(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    path = feature(root, "\n  SCENARIO: Main\n    THEN use the rows data/tickets.csv\n")
    problems = Skein(root).plan(path).problems
    assert len(problems) == 1 and "only a reference" in problems[0].message, problems
