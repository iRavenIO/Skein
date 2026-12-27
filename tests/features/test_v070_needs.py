"""`NEEDS` in a run: a scenario gets its inputs from its call (docs/20 · `NEEDS`)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.model.controls import Stop
from tests.support.v021 import journal, project, write

CALLS = """
  WHEN work the ticket
    AS [ticket]
  RUN [Hand over] {ticket.value}
    AS [one]
  RUN [Escalate] {ticket.value} because "the label was {not} clear"
    AS [two]
  THEN triage {one.value} for {two.value}
    AS [both]
  GO and end [Final] with {both.value}

  SCENARIO: Hand over
    NEEDS {item}
    THEN work {item}!
      AS [own]
    THEN work {own.value}!
      AS [more]
    RETURN {more.value}

  SCENARIO: Escalate
    NEEDS {item} because {reason}
    RUN [Hand over] {reason}
      AS [inner]
    THEN triage {item} for {inner.value}
      AS [done]
    RETURN {done.value}

  SCENARIO: Final
    NEEDS {item}
    THEN work {item}
      AS [end]
"""
ENDED = "the label was {not} clear!!:the ticket:the ticket!!"


def stepwise(root: Path, path: Path, inputs: dict[str, Any] | None = None) -> Any:
    """Run a flow and stop after every line; each part is a new process as far as the state
    of the run goes: it is rebuilt from the journal."""
    run = Skein(root).run(path, inputs or {}, executor="inline", stop=Stop.pause())
    for _ in range(60):
        if run.status != "paused":
            return run
        run = Skein(root).resume(run.id or "", executor="inline", stop=Stop.pause())
    raise AssertionError("the run does not end")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return project(tmp_path)


def test_one_input_a_sentence_and_a_quoted_text(root: Path) -> None:
    run = Skein(root).run(write(root, CALLS), executor="inline")
    assert run.status == "passed", run.explain()
    assert run.outputs("final.end") == {"value": ENDED}


def test_a_resume_after_every_line_gives_the_same_result(root: Path) -> None:
    run = stepwise(root, write(root, CALLS))
    assert run.status == "passed", run.explain()
    assert run.outputs("final.end") == {"value": ENDED}
    calls = [r for r in journal(run) if r["type"] == "call"]
    assert [r["given"] for r in calls] == [
        {"item": "the ticket"},
        {"item": "the ticket", "reason": "the label was {not} clear"},
        {"item": "the label was {not} clear"},
    ]


OUTLINE = """
  WHEN work me
    AS [who]
  RUN [Triage all] {input.list} for {who.value}
    AS [all]

  SCENARIO OUTLINE: Triage all
    NEEDS {things} for {name}
    THEN triage {thing} for {name}
      AS [done]
    RUN [Again] {done.value}
      AS [again]
    RETURN {again.value}
    PER [thing] IN {things}

  SCENARIO: Again
    NEEDS {text}
    THEN work {text}?
      AS [asked]
    RETURN {asked.value}
"""


@pytest.mark.parametrize("parallel", ["", "      IN PARALLEL {2}\n"])
def test_every_pass_of_an_outline_sees_the_inputs(root: Path, parallel: str) -> None:
    flow = OUTLINE.replace(
        "    PER [thing] IN {things}\n", f"    PER [thing] IN {{things}}\n{parallel}"
    )
    path = write(root, flow)
    for run in (
        Skein(root).run(path, {"list": ["a", "b", "c"]}, executor="inline"),
        stepwise(root, path, {"list": ["a", "b", "c"]}),
    ):
        assert run.status == "passed", run.explain()
        assert run.outputs("all")["results"] == ["me:a?", "me:b?", "me:c?"]
    given = [
        r["given"] for r in journal(run) if r["type"] == "call" and "things" in r.get("given", {})
    ]
    assert given == [{"things": ["a", "b", "c"], "name": "me"}]  # once, not per pass


def test_the_rows_of_a_file_are_given_whole(root: Path) -> None:
    (root / "data.csv").write_text("name,size\na,1\nb,2\n")
    path = write(
        root,
        """
  RUN [Rows]
    AS [all]

  SCENARIO OUTLINE: Rows
    RUN [One] {row}
      AS [one]
    RETURN {one.value}
    PER [row] IN {input.file}

  SCENARIO: One
    NEEDS {item}
    THEN triage {item.name} for {item.size}
      AS [t]
    RETURN {t.value}
""",
    )
    run = Skein(root).run(path, {"file": "data.csv"}, executor="inline")
    assert run.status == "passed", run.explain()
    assert run.outputs("all")["results"] == ["1:a", "2:b"]


def test_a_field_of_a_row_cannot_be_given(root: Path) -> None:
    (root / "data.csv").write_text("name\na\n")
    path = write(
        root,
        "  RUN [Rows]\n\n  SCENARIO OUTLINE: Rows\n    RUN [One] {row.name}\n"
        "    PER [row] IN {input.file}\n\n"
        "  SCENARIO: One\n    NEEDS {item}\n    THEN work {item}\n",
    )
    problems = Skein(root).plan(path, {"file": "data.csv"}).problems
    assert [p.code for p in problems] == ["D013"]


ROUTES = """
  WHEN the code is {input.n}
    AS [asked]
    ON the code is [two]
      GO to [Told] {asked.n} by "a route"
    ON it did [failed]
      GO to [Told] {run.failure.reason} by "a handler"
  THEN work on
    AS [rest]

  SCENARIO: Told
    NEEDS {what} by {whom}
    THEN triage {what} for {whom}
      AS [text]
"""


@pytest.mark.parametrize(("n", "text"), [(2, "a route:2"), (1, "a handler:error")])
def test_a_route_and_a_local_handler(root: Path, n: int, text: str) -> None:
    path = write(root, ROUTES)
    for run in (
        Skein(root).run(path, {"n": n}, executor="inline"),
        stepwise(root, path, {"n": n}),
    ):
        assert run.outputs("told.text") == {"value": text}, run.explain()


GLOBAL = """
  BACKGROUND:
    ON a step has [failed]
      GO to [Report] {run.failure.message} in {first.value?} for {later.value?}

  THEN work a
    AS [first]
  THEN work bad
    AS [wrong]
  THEN work b
    AS [later]

  SCENARIO: Report
    NEEDS {message} in {place} for {later_one}
    THEN triage {message} for {place}
      AS [told]
    THEN work {later_one}
      AS [nothing]
"""


def test_the_global_handler(root: Path) -> None:
    path = write(root, GLOBAL)
    for run in (Skein(root).run(path, executor="inline"), stepwise(root, path)):
        assert run.status == "failed"
        assert run.outputs("report.told") == {"value": "a:bad text bad"}, run.explain()
        assert run.outputs("report.nothing") == {"value": "None"}
        (jump,) = [r for r in journal(run) if r["type"] == "jump"]
        assert jump["given"]["message"] == "bad text bad"


def test_a_value_that_is_missing_fails_the_call(root: Path) -> None:
    path = write(
        root, "  RUN [One] {input.a}\n\n  SCENARIO: One\n    NEEDS {x}\n    THEN work {x.y}\n"
    )
    run = Skein(root).run(path, {"a": {"z": 1}}, executor="inline")
    assert run.status == "failed" and "One.x.y" in json.dumps(journal(run))
