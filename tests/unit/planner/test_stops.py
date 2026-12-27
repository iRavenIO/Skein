"""Stops and line hashes in the planner (docs/21 · Stops)."""

from __future__ import annotations

import dataclasses
import json
import shutil
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.model.plan import BoundLine, Plan, Problem, plan_hash
from skein.model.serialize import from_json
from skein.planner.stops import resolve_stop
from tests.support.v021 import project, write

FEATURE = """\
  START begin {input.a}
    AS [first]
  THEN work {first.value}
    AS [kind]
  # a comment

  THEN take the table
    | name | size |
    | a    | 1    |
  RUN [Each item]
    AS [passes]
  GO TO [End]

  SCENARIO OUTLINE: Each item
    THEN work {item}
      AS [echoed]
    RETURN {echoed.value}

    PER [item] IN {input.items}

  SCENARIO: End
    REQUIRES the slow place [slow]
    THEN work "x"
    FAIL "done"
"""
# Line numbers in the file (FLOW: is line 1).
START, KIND, KIND_AS, COMMENT, BLANK, TABLE, TABLE_ROW = 2, 4, 5, 6, 7, 8, 10
RUN_LINE, GO, OUTLINE, ECHOED, RETURN, PER, END, REQUIRES, END_WORK, FAIL = (
    11,
    13,
    15,
    16,
    18,
    20,
    22,
    23,
    24,
    25,
)
INPUTS = {"a": "x", "items": ["a", "b"]}


def planned(root: Path, text: str = FEATURE) -> tuple[Plan, str]:
    path = write(root, text)
    result = Skein(root).plan(path, INPUTS)
    assert result.plan is not None
    assert [p.code for p in result.problems if p.code != "P022"] == [], result.problems
    return result.plan, path.read_text()


@pytest.fixture
def plan_and_source(tmp_path: Path) -> tuple[Plan, str]:
    return planned(project(tmp_path))


def resolve(found: tuple[Plan, str], text: str, with_source: bool = True) -> object:
    plan, source = found
    return resolve_stop(plan, text, source if with_source else None)


def code(result: object) -> str:
    assert isinstance(result, Problem), result
    return result.code


def test_a_line_number_names_the_line_that_starts_there(plan_and_source: tuple[Plan, str]) -> None:
    assert resolve(plan_and_source, str(KIND)) == (KIND, "kind")
    assert resolve(plan_and_source, str(END_WORK)) == (END_WORK, "end.work")


def test_start_and_run_lines_are_stops(plan_and_source: tuple[Plan, str]) -> None:
    assert resolve(plan_and_source, str(START)) == (START, "first")
    assert resolve(plan_and_source, str(RUN_LINE)) == (RUN_LINE, "passes")
    assert resolve(plan_and_source, "passes") == (RUN_LINE, "passes")


def test_a_continuation_line_names_the_line_it_belongs_to(
    plan_and_source: tuple[Plan, str],
) -> None:
    assert resolve(plan_and_source, str(KIND_AS)) == (KIND, "kind")
    assert resolve(plan_and_source, str(TABLE_ROW)) == (TABLE, "take_table")
    assert resolve(plan_and_source, str(ECHOED + 1)) == (ECHOED, "each_item.echoed")


def test_a_root_key_and_a_scenario_key(plan_and_source: tuple[Plan, str]) -> None:
    assert resolve(plan_and_source, "kind") == (KIND, "kind")
    assert resolve(plan_and_source, "each_item.echoed") == (ECHOED, "each_item.echoed")
    # A scenario-local name needs its scenario prefix.
    assert code(resolve(plan_and_source, "echoed")) == "P033"


def test_p033_a_key_no_line_has_lists_the_keys_sorted(plan_and_source: tuple[Plan, str]) -> None:
    found = resolve(plan_and_source, "nothing")
    assert code(found) == "P033"
    assert isinstance(found, Problem) and found.hint is not None
    assert "each_item.echoed, end.work, first, kind, passes, take_table" in found.hint


@pytest.mark.parametrize("number", [999, 0])
def test_p033_no_line_starts_at_that_number(plan_and_source: tuple[Plan, str], number: int) -> None:
    assert code(resolve(plan_and_source, str(number))) == "P033"


@pytest.mark.parametrize(
    ("number", "what"),
    [
        (GO, "a GO line"),
        (RETURN, "a RETURN line"),
        (FAIL, "a FAIL line"),
        (COMMENT, "a comment or a blank line"),
        (BLANK, "a comment or a blank line"),
        (REQUIRES, "part of a header"),
        (1, "a FLOW: header"),
        (OUTLINE, "a SCENARIO header"),
        (END, "a SCENARIO header"),
        (PER, "a PER line"),
    ],
)
def test_p034_a_line_the_engine_does_not_execute(
    plan_and_source: tuple[Plan, str], number: int, what: str
) -> None:
    found = resolve(plan_and_source, str(number))
    assert code(found) == "P034"
    assert isinstance(found, Problem) and what in found.message


def test_without_the_source_only_first_lines_and_headers_are_known(
    plan_and_source: tuple[Plan, str],
) -> None:
    assert resolve(plan_and_source, str(KIND), with_source=False) == (KIND, "kind")
    assert code(resolve(plan_and_source, str(GO), with_source=False)) == "P034"
    assert code(resolve(plan_and_source, str(OUTLINE), with_source=False)) == "P034"
    assert code(resolve(plan_and_source, str(KIND_AS), with_source=False)) == "P033"


def test_the_same_feature_planned_twice_gives_the_same_line_hashes(tmp_path: Path) -> None:
    root = project(tmp_path)
    first, _ = planned(root)
    second, _ = planned(root)
    hashes = [line.line_hash for line in first.lines]
    assert all(len(h) == 64 for h in hashes)
    assert hashes == [line.line_hash for line in second.lines]
    assert len(set(hashes)) == len(hashes)


def test_changing_one_lines_text_changes_only_that_lines_hash(tmp_path: Path) -> None:
    root = project(tmp_path)
    before, _ = planned(root)
    after, _ = planned(root, FEATURE.replace('THEN work "x"', 'THEN work "y"'))
    changed = [
        old.line.location.line
        for old, new in zip(before.lines, after.lines, strict=True)
        if old.line_hash != new.line_hash
    ]
    assert changed == [END_WORK]


def test_a_line_keeps_its_hash_when_a_line_is_inserted_above(tmp_path: Path) -> None:
    root = project(tmp_path)
    before, _ = planned(root)
    after, _ = planned(root, FEATURE.replace("  # a comment\n", "  # a comment\n  # another\n"))
    assert [line.line_hash for line in before.lines] == [line.line_hash for line in after.lines]
    assert [line.line.location.line for line in after.lines][1] == KIND


def test_the_line_hash_is_in_plan_json_but_not_in_the_plan_hash(tmp_path: Path) -> None:
    plan, _ = planned(project(tmp_path))
    blank = Plan(
        plan.feature,
        tuple(_blank(line) for line in plan.lines),
        plan.entry,
        _blank(plan.start) if plan.start else None,
        plan.required_inputs,
        sample=plan.sample,
    )
    assert plan_hash(blank) == plan.hash


def _blank(line: BoundLine) -> BoundLine:
    return dataclasses.replace(line, line_hash="")


def test_a_plan_json_of_0_2_2_loads_and_keeps_its_plan_hash() -> None:
    """The plan hash's definition did not change: the plan of a run made by skein 0.2.2,
    which has no line hashes, still hashes to the value in its journal."""
    folder = next((Path(__file__).parents[2] / "data/run-0.2.2/project/runs").iterdir())
    data = json.loads((folder / "plan.json").read_text())
    assert all("line_hash" not in line for line in data["lines"])
    old = from_json(Plan, data)
    started = json.loads((folder / "journal.jsonl").read_text().splitlines()[0])
    assert plan_hash(old) == started["plan_hash"]
    assert all(line.line_hash == "" for line in old.lines)


def test_skein_plan_does_not_print_the_line_hash(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = project(tmp_path)
    plan, _ = planned(root)
    shutil.copy(root / "flows/test.skein", root / "flows/again.skein")
    main(["plan", str(root / "flows/again.skein"), "--input", "a=x", "--input", 'items=["a"]'])
    printed = capsys.readouterr().out
    assert plan.lines[0].line_hash not in printed
    assert "line_hash" not in printed


def test_a_digit_that_is_no_number_is_taken_as_a_key(tmp_path: Path) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/a.py").write_text(
        'from skein import when\n\n\n@when("it prints")\ndef prints(ctx):\n    pass\n'
    )
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "a.skein").write_text("FLOW: a\n\n  WHEN it prints\n")
    for text in ("\u00b2", "\u0663"):
        found = Skein(tmp_path).resolve_stop(text, flow="a.skein")
        assert isinstance(found, Problem) and "no line has the key" in found.message
