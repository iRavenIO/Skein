"""The `PER` line of an outline against its source; slice and chunk parameters (T11.2, T13.7)."""

import dataclasses

import pytest

from skein.model.plan import Plan, plan_hash
from skein.planner.dataflow import check_references as flow
from skein.planner.outline import check_outlines
from tests.unit.planner.helpers import build

OUTPUTS = {
    "make_rows": {"rows": "Rows"},
    "make_file": {"video": "File"},
    "make_list": {"items": "list[str]"},
    "make_json": {"value": "dict"},
}


def feature(source: str, sublines: str = "", step: str = "THEN use {x}") -> str:
    return (
        "FEATURE: F\n  SCENARIO: Main\n"
        "    THEN make rows\n    THEN make file\n    THEN make list\n"
        "    RUN [Pass]\n"
        f"  SCENARIO OUTLINE: Pass\n    {step}\n\n    PER [x] IN {{{source}}}\n"
        + "".join(f"      {line}\n" for line in sublines.splitlines() if line)
    )


PER_LINE = 10  # the line of PER in the text above


def problems(
    text: str, types: dict[str, str] | None = None, inputs: dict[str, object] | None = None
) -> list[tuple[str, int]]:
    graph, plan = build(text, OUTPUTS, types)
    plan = dataclasses.replace(plan, inputs=inputs)
    found = [*plan.resolution, *flow(graph, plan), *check_outlines(graph, plan)]
    return [(p.code, p.location.line if p.location else 0) for p in found]


@pytest.mark.parametrize(
    ("source", "sublines"),
    [
        ("make_rows.rows", "IN BATCHES OF 500"),
        ("make_rows.rows", ""),  # one row per pass
        ("make_file.video", "IN CHUNKS OF 64 MB"),
        ("make_file.video", ""),  # a list file: the run indexes it
        ("make_file.video", "IN BATCHES OF 5"),
        ("make_list.items", ""),
        ("input.anything", "IN CHUNKS OF 1 KB"),  # a value: checked at run time
        ("input.anything", ""),
    ],
)
def test_a_source_with_its_sub_line_plans(source: str, sublines: str) -> None:
    assert problems(feature(source, sublines)) == []


@pytest.mark.parametrize(
    ("source", "sublines", "code"),
    [
        ("make_list.items", "IN BATCHES OF 5", "S038"),
        ("make_list.items", "IN CHUNKS OF 5 KB", "S038"),
        ("make_rows.rows", "IN CHUNKS OF 5 KB", "S038"),
    ],
)
def test_a_sub_line_that_does_not_fit_the_source(source: str, sublines: str, code: str) -> None:
    assert problems(feature(source, sublines)) == [(code, PER_LINE)]


def test_a_known_path_that_is_not_a_list_file_needs_chunks() -> None:
    text = feature("input.f")
    assert problems(text, inputs={"f": "data/video.bin"}) == [("S039", PER_LINE)]
    assert problems(text, inputs={"f": "data/tickets.csv"}) == []
    assert problems(feature("input.f", "IN CHUNKS OF 1 KB"), inputs={"f": "data/video.bin"}) == []
    assert problems(text, inputs={"f": ["a", "b"]}) == []  # a list


def test_a_value_that_is_not_a_source_is_still_d004() -> None:
    text = feature("make_json.value").replace(
        "THEN make list\n", "THEN make list\n    THEN make json\n"
    )
    assert problems(text) == [("D004", 7)]


@pytest.mark.parametrize(
    ("source", "sublines", "type_name", "expected"),
    [
        ("make_rows.rows", "IN BATCHES OF 5", "slice", []),
        ("make_file.video", "IN CHUNKS OF 1 MB", "chunk", []),
        ("make_file.video", "IN CHUNKS OF 1 MB", "slice", [("D004", 8)]),
        ("make_rows.rows", "IN BATCHES OF 5", "chunk", [("D004", 8)]),
        ("make_rows.rows", "", "slice", []),  # one row per pass is a Slice of one row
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
    text = feature("make_rows.rows", "IN BATCHES OF 5", step="THEN use {make_list.items}")
    assert problems(text, {"use": "slice"}) == [("D004", 8)]


def _plan(text: str, sample: int | None = None) -> Plan:
    graph, plan = build(text, OUTPUTS)
    return Plan(plan.feature, tuple(graph.lines), "Main", None, (), sample=sample)


def test_a_sampled_plan_has_another_hash() -> None:
    # In 0.2.0 a plan without batches or chunks kept the hash of 0.1.1; docs/20 · From 0.2.0
    # to 0.2.1 gives that up. A plan records `--sample`, so the two runs have two hashes.
    text = feature("make_list.items")
    assert plan_hash(_plan(text)) == plan_hash(_plan(text))
    assert plan_hash(_plan(text, 5)) != plan_hash(_plan(text))
    sized = _plan(feature("make_rows.rows", "IN BATCHES OF 5"))
    assert plan_hash(sized) != plan_hash(_plan(feature("make_rows.rows", "IN BATCHES OF 6")))


def test_both_sub_lines_on_rows_report_the_wrong_one() -> None:
    from skein.language.parser import parse
    from tests.unit.planner.helpers import TABLE

    text = feature("make_rows.rows", "IN BATCHES OF 5\nIN CHUNKS OF 1 KB")
    _, found = parse(text, TABLE)
    assert [(p.code, p.location.line if p.location else 0) for p in found] == [("S038", PER_LINE)]
