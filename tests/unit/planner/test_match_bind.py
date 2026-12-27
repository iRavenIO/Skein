import json
from dataclasses import replace
from typing import Any

import pytest

from skein.model.binding import Literal, Reference, Table, Template
from skein.model.definitions import StepDef
from skein.model.feature import GoTo, Line, Location, Return, Run, SubLines
from skein.model.plan import BoundLine, Problem
from skein.model.serialize import from_json, to_json
from skein.planner.bind import bind_line
from skein.planner.match import match_line
from skein.registry.sources import StepSources


def line(text: str, **kwargs: Any) -> Line:
    return replace(
        Line("THEN", "THEN", "task", text, None, SubLines(), (), Location("test.skein", 4)),
        **kwargs,
    )


def step(pattern: str, name: str = "work", keyword: str = "Then") -> StepDef:
    kind = {"Start": "start", "Wait": "wait", "Watch": "watch"}.get(keyword, "task")
    return StepDef(f"steps:{name}", keyword, kind, pattern, name=name)


def test_first_matching_source_wins() -> None:
    local = step("work {value:int}")
    packaged = step("work {value:int}", "packaged")
    sources = StepSources([("local", [local]), ("package", [packaged, local])])
    assert match_line(line("Work 42"), sources) == local


def test_nonmatching_source_does_not_shadow_later_source() -> None:
    packaged = step("work {value:int}")
    sources = StepSources([("local", [step("other")]), ("package", [packaged])])
    assert match_line(line("work 42"), sources) == packaged


def test_ambiguity_in_winning_source() -> None:
    sources = StepSources([("local", [step("work {value}"), step("work {number:int}", "number")])])
    problem = match_line(line("work 42"), sources)
    assert isinstance(problem, Problem)
    assert problem.code == "P001"
    assert "work {number:int} (number" in (problem.hint or "")  # which step it is
    assert problem.location == Location("test.skein", 4)
    assert "local" in problem.message
    assert problem.hint is not None
    assert "work {number:int}" in problem.hint


def test_miss_suggests_three_patterns_of_same_keyword() -> None:
    sources = StepSources(
        [
            (
                "local",
                [
                    step("work {value:int}"),
                    step("worker {value}"),
                    step("working {value}"),
                    step("walk {value}"),
                    step("wrok 4", keyword="Wait"),
                ],
            )
        ]
    )
    problem = match_line(line("wrok 4"), sources)
    assert isinstance(problem, Problem)
    assert problem.code == "P002"
    hint = problem.hint
    assert hint is not None
    assert hint.startswith("Closest patterns:")
    assert hint.count(";") == 2
    assert "{value}" in hint
    assert ":int" not in hint
    assert "wrok 4" not in hint


def test_no_candidates_gives_actionable_hint() -> None:
    problem = match_line(line("work"), StepSources())
    assert isinstance(problem, Problem)
    assert problem.hint is not None
    assert "Add a THEN step" in problem.hint


@pytest.mark.parametrize(
    ("type_name", "raw", "expected"),
    [
        ("str", "hello", "hello"),
        ("int", "42", 42),
        ("float", "4.2", 4.2),
        ("duration", "2 h", 7200.0),
        ("list", "a, b", ["a", "b"]),
        ("file", "data/input.txt", "data/input.txt"),
        ("files", "data/*.txt", "data/*.txt"),
    ],
)
def test_literal_binding_is_json_safe(type_name: str, raw: str, expected: object) -> None:
    bound = bind_line(line(f"work {raw}"), step(f"work {{value:{type_name}}}"))
    assert isinstance(bound, BoundLine)
    assert bound.params == {"value": Literal(expected)}
    assert from_json(BoundLine, json.loads(json.dumps(to_json(bound)))) == bound


@pytest.mark.parametrize(
    ("type_name", "raw"),
    [
        ("int", "many"),
        ("float", "NaN"),
        ("duration", "forever"),
        ("json", "literal"),
    ],
)
def test_literal_type_errors(type_name: str, raw: str) -> None:
    problems = bind_line(line(f"work {raw}"), step(f"work {{value:{type_name}}}"))
    assert isinstance(problems, list) and len(problems) == 1
    assert problems[0].code == "P004"
    assert problems[0].location == Location("test.skein", 4)
    assert "value" in problems[0].message


def test_all_literal_errors_are_reported() -> None:
    problems = bind_line(
        line("work many for forever"), step("work {count:int} for {delay:duration}")
    )
    assert isinstance(problems, list) and len(problems) == 2


def test_reference_and_template_are_not_converted_or_reparsed() -> None:
    bound = bind_line(line("work {input.count}"), step("work {value:int}"))
    assert isinstance(bound, BoundLine)
    assert bound.params["value"] == Reference("input", ("count",))
    bound = bind_line(line("work MR {input.count} is ready"), step("work {value}"))
    assert isinstance(bound, BoundLine)
    assert bound.params["value"] == Template(("MR ", Reference("input", ("count",)), " is ready"))


def test_as_name_and_doc_string() -> None:
    bound = bind_line(
        line("work", sublines=SubLines(as_name="chosen", doc_string="Rubric\ntext")), step("work")
    )
    assert isinstance(bound, BoundLine)
    assert bound.ref_name == "chosen"
    assert bound.params["text"] == Literal("Rubric\ntext")
    default = bind_line(line("work"), step("work"))
    assert isinstance(default, BoundLine) and default.ref_name == "work"


def test_call_reference_names() -> None:
    raw = line("", control=Run("Score one check"), kind="scenario")
    bound = bind_line(raw, None)
    assert isinstance(bound, BoundLine)
    assert bound.step_id is None and bound.ref_name == "score_one_check"
    alias = bind_line(replace(raw, sublines=SubLines(as_name="scores")), None)
    assert isinstance(alias, BoundLine) and alias.ref_name == "scores"


def test_a_return_line_binds_its_value() -> None:
    value = Reference("ref", ("score", "value"))
    bound = bind_line(line("", control=Return(value), kind="scenario"), None)
    assert isinstance(bound, BoundLine) and bound.params == {"value": value}


def test_a_table_is_bound_as_it_was_parsed() -> None:
    table = Table(("a",), ((Literal("x"),),))
    bound = bind_line(line("work", sublines=SubLines(table=table)), step("work"))
    assert isinstance(bound, BoundLine) and bound.params["table"] == table


def test_jump_has_no_reference_name() -> None:
    bound = bind_line(line("", control=GoTo("Done"), kind="scenario"), None)
    assert isinstance(bound, BoundLine) and bound.ref_name is None


def test_unmatched_binding_reports_problem() -> None:
    for definition in (None, step("other"), step("work", keyword="Wait")):
        problems = bind_line(line("work"), definition)
        assert isinstance(problems, list) and problems[0].code == "P003"


@pytest.mark.parametrize("word", ["GIVEN", "WHEN", "THEN"])
@pytest.mark.parametrize("keyword", ["Then", "Given", "When"])
def test_any_task_keyword_matches_any_task_step(word: str, keyword: str) -> None:
    work = step("work {value:int}", keyword=keyword)
    sources = StepSources([("local", [work])])
    found = match_line(line("work 4", keyword=word, written_keyword=word), sources)
    assert found == work


def test_the_longer_form_of_a_sentence_is_meant() -> None:
    plain = step("{text} is one of {labels:any}", "plain")
    sure = step("{text} is one of {labels:any} at {limit:float}", "sure")
    for order in ([plain, sure], [sure, plain]):
        sources = StepSources([("package", order)])
        assert match_line(line("{t.x} is one of a, b"), sources) == plain
        assert match_line(line("{t.x} is one of a, b at 0.7"), sources) == sure
        assert match_line(line("{t.x} is one of a, {t.y}"), sources) == plain
    other = step("{text} is one of {labels:any} at {place} today", "other")
    third = step("{text} is {what} of {labels:any} at {limit:float}", "third")
    unclear = StepSources([("package", [plain, sure, third])])
    assert match_line(line("{t.x} is one of a at 1"), unclear) == sure
    crossed = StepSources([("package", [step("{a} under {b}", "a"), step("{a} from {b}", "b")])])
    problem = match_line(line("x under y from z"), crossed)
    assert isinstance(problem, Problem) and problem.code == "P001"
    assert match_line(line("x is one of a at 1 today"), StepSources([("p", [plain, other])])) == (
        other
    )


def test_start_matches_only_start_steps_and_names_the_keyword_as_written() -> None:
    task = step("open it")
    start = step("open it", "opener", keyword="Start")
    sources = StepSources([("local", [task, start])])
    assert match_line(line("open it", keyword="START", kind="start"), sources) == start
    assert match_line(line("open it"), sources) == task
    only_task = StepSources([("local", [task])])
    problem = match_line(line("open it", keyword="START", kind="start"), only_task)
    assert isinstance(problem, Problem) and problem.code == "P002"
    assert "THEN" in problem.message or "START" in problem.message
    ambiguous = StepSources([("local", [task, step("open it", "again")])])
    two = match_line(line("open it", keyword="AND", written_keyword="AND"), ambiguous)
    assert isinstance(two, Problem) and two.code == "P001" and two.message.startswith("AND ")
