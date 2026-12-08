"""The source of an Each line against its sub-lines; slice and chunk parameters (T11.2)."""

import hashlib
import json
from typing import Any

import pytest

from skein.model.plan import Plan, plan_hash
from skein.model.serialize import to_json
from skein.planner.dataflow import check_references
from skein.planner.each import check_each
from tests.unit.planner.helpers import build

OUTPUTS = {
    "make_rows": {"rows": "Rows"},
    "make_file": {"video": "File"},
    "make_list": {"items": "list[str]"},
    "make_json": {"value": "dict"},
}


def feature(source: str, sublines: str = "", step: str = "Then use {each.x}") -> str:
    return (
        "Feature: F\n  Scenario: Main\n"
        "    Then make rows\n    Then make file\n    Then make list\n"
        f'    Each x in {{{source}}} run "Pass"\n'
        + "".join(f"      {line}\n" for line in sublines.splitlines() if line)
        + f"  Scenario: Pass\n    {step}\n"
    )


def problems(text: str, types: dict[str, str] | None = None) -> list[tuple[str, int]]:
    graph, plan = build(text, OUTPUTS, types)
    found = check_references(graph, plan) + check_each(graph, plan)
    return [(p.code, p.location.line if p.location else 0) for p in found]


@pytest.mark.parametrize(
    ("source", "sublines"),
    [
        ("make_rows.rows", "In batches of 500"),
        ("make_file.video", "In chunks of 64 MB"),
        ("make_list.items", ""),
        ("input.anything", "In chunks of 1 KB"),  # a value: checked at run time
        ("input.anything", ""),
    ],
)
def test_a_source_with_its_sub_line_plans(source: str, sublines: str) -> None:
    assert problems(feature(source, sublines)) == []


@pytest.mark.parametrize(
    ("source", "sublines", "code"),
    [
        ("make_list.items", "In batches of 5", "S038"),
        ("make_list.items", "In chunks of 5 KB", "S038"),
        ("make_rows.rows", "In chunks of 5 KB", "S038"),
        ("make_file.video", "In batches of 5", "S038"),
        ("make_rows.rows", "", "S039"),
        ("make_file.video", "", "S039"),
    ],
)
def test_a_sub_line_that_does_not_fit_the_source(source: str, sublines: str, code: str) -> None:
    assert problems(feature(source, sublines)) == [(code, 6)]


def test_both_sub_lines_on_rows_report_the_wrong_one() -> None:
    text = feature("make_rows.rows", "In batches of 5\nIn chunks of 1 KB")
    assert problems(text) == [("S038", 6)]


def test_a_value_that_is_not_a_source_is_still_d004() -> None:
    text = feature("make_json.value").replace(
        "Then make list\n", "Then make list\n    Then make json\n"
    )
    assert problems(text) == [("D004", 7)]


@pytest.mark.parametrize(
    ("source", "sublines", "type_name", "expected"),
    [
        ("make_rows.rows", "In batches of 5", "slice", []),
        ("make_file.video", "In chunks of 1 MB", "chunk", []),
        ("make_file.video", "In chunks of 1 MB", "slice", [("D004", 9)]),
        ("make_rows.rows", "In batches of 5", "chunk", [("D004", 9)]),
        ("make_list.items", "", "slice", [("D004", 8)]),
        ("input.items", "", "slice", []),  # not known: the engine checks it
    ],
)
def test_slice_and_chunk_parameters_take_the_matching_loop_variable(
    source: str, sublines: str, type_name: str, expected: list[tuple[str, int]]
) -> None:
    text = feature(source, sublines)
    assert problems(text, {"use": type_name}) == expected


def test_a_slice_parameter_takes_only_a_loop_variable() -> None:
    text = feature("make_rows.rows", "In batches of 5", step="Then use {make_list.items}")
    assert problems(text, {"use": "slice"}) == [("D004", 9)]


def _plan(text: str) -> Plan:
    graph, plan = build(text, OUTPUTS)
    return Plan(plan.feature, tuple(graph.lines), "Main", None, ())


def _hash_as_in_0_1_1(plan: Plan) -> str:
    """The hash of version 0.1.1, whose sub-lines had no batch or chunk."""

    def drop(data: Any) -> Any:
        if isinstance(data, list):
            return [drop(item) for item in data]
        if isinstance(data, dict):
            return {k: drop(v) for k, v in data.items() if k not in ("batch", "chunk")}
        return data

    data = drop(to_json(plan))
    data.pop("hash", None)
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def test_a_plan_without_batches_or_chunks_keeps_its_hash() -> None:
    plan = _plan(feature("make_list.items"))
    assert plan_hash(plan) == _hash_as_in_0_1_1(plan)
    sized = _plan(feature("make_rows.rows", "In batches of 5"))
    assert plan_hash(sized) != _hash_as_in_0_1_1(sized)
