"""`NEEDS`: what a call gives, and what the scenario may read (docs/20 · `NEEDS`)."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.model.plan import Problem
from tests.support.v021 import project

HEAD = "FLOW: F\n\n  WHEN work a\n    AS [root_line]\n"


def plan(root: Path, flow: str, **inputs: object) -> tuple[Problem, ...]:
    path = root / "flows/needs.skein"
    path.write_text(flow)
    return tuple(Skein(root).plan(path, inputs).problems)


def codes(root: Path, flow: str, **inputs: object) -> list[tuple[str, int]]:
    return [(p.code, p.location.line if p.location else 0) for p in plan(root, flow, **inputs)]


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return project(tmp_path)


ONE = "  SCENARIO: Hand over\n    NEEDS {item}\n    THEN work {item}\n"
TWO = (
    "  SCENARIO: Escalate\n    NEEDS {item} because {reason}\n    THEN triage {item} for {reason}\n"
)


@pytest.mark.parametrize(
    "call",
    [
        "RUN [Hand over] {root_line.value}",
        "RUN and hand it to a person [Hand over] {root_line.value} soon",
        'GO to [Hand over] with "some text"',
        "GO to [Hand over] {root_line.value} AT MOST 2 TIMES",
    ],
)
def test_one_input_and_free_words(root: Path, call: str) -> None:
    assert plan(root, f"{HEAD}  {call}\n\n{ONE}") == ()


@pytest.mark.parametrize(
    "call",
    [
        'RUN [Escalate] {root_line.value} because "the label was not clear"',
        "GO to [Escalate] with {root_line.value}  because  {root_line.value}",
    ],
)
def test_a_sentence(root: Path, call: str) -> None:
    assert plan(root, f"{HEAD}  {call}\n\n{TWO}") == ()


@pytest.mark.parametrize(
    ("call", "says"),
    [
        ("RUN [Escalate]", "gives no value, and it takes 2"),
        ("RUN [Escalate] {root_line.value}", "gives 1 value, and it takes 2"),
        ('RUN [Escalate] {root_line.value} because "a" and "b"', "gives 3 values"),
        ('RUN [Escalate] {root_line.value} since "a"', "does not read as its NEEDS line"),
        ('RUN [Escalate] {root_line.value} because "a" today', "does not read as its NEEDS line"),
    ],
)
def test_a_call_that_does_not_fit_prints_the_needs_line(root: Path, call: str, says: str) -> None:
    (problem,) = plan(root, f"{HEAD}  {call}\n\n{TWO}")
    assert problem.code == "P046" and says in problem.message
    assert problem.location is not None and problem.location.line == 5
    assert "NEEDS {item} because {reason}" in (problem.hint or "")


def test_one_input_takes_exactly_one_value(root: Path) -> None:
    assert codes(root, f'{HEAD}  RUN [Hand over] "a" "b"\n\n{ONE}') == [("P046", 5)]
    assert codes(root, f"{HEAD}  RUN [Hand over]\n\n{ONE}") == [("P046", 5)]


def test_a_value_for_a_scenario_without_needs(root: Path) -> None:
    plain = "  SCENARIO: Plain\n    THEN work a\n"
    (problem,) = plan(root, f"{HEAD}  RUN [Plain] {{root_line.value}}\n\n{plain}")
    assert problem.code == "S070" and "takes no value" in problem.message
    assert codes(root, f"{HEAD}  RUN {{root_line.value}} [Plain]\n\n{plain}")[0] == ("S070", 5)


def test_a_route_and_a_local_handler_give_values(root: Path) -> None:
    flow = f"""FLOW: F

  WHEN work a
    AS [first]
    ON the value [value = b]
      GO to [Escalate] {{first.value}} because "it is b"
    ON [failed]
      GO to [Escalate] "nothing" because {{run.failure.message}}

{TWO}"""
    assert plan(root, flow) == ()


def test_a_local_handler_cannot_give_what_the_failed_line_makes(root: Path) -> None:
    flow = f"""FLOW: F

  WHEN work a
    AS [first]
    ON [failed]
      GO to [Hand over] {{first.value}}

{ONE}"""
    assert codes(root, flow) == [("D001", 3)]


def test_the_global_handler_gives_values(root: Path) -> None:
    def flow(value: str) -> str:
        return f"""FLOW: F

  BACKGROUND:
    ON [failed]
      GO to [Hand over] {value}

  THEN work a
    AS [first]

{ONE}"""

    assert plan(root, flow("{run.failure.message}")) == ()
    assert plan(root, flow("{first.value?}")) == ()
    assert codes(root, flow("{first.value}")) == [("D005", 3)]
    assert codes(root, flow("{input.who}")) == [("P012", 3)]
    result = Skein(root).plan(root / "flows/needs.skein", {"who": "me"})
    assert result.problems == () and result.required_inputs == ("who",)
    (problem,) = plan(root, flow(""))
    assert problem.code == "P046"


@pytest.mark.parametrize(
    "read",
    ["{root_line.value}", "{other.x.value}", "{unknown.value}", "{unknown}", "{outer}"],
)
def test_the_scenario_reads_nothing_else(root: Path, read: str) -> None:
    flow = f"""{HEAD}  RUN [Hand over] {{root_line.value}}
    AS [handed]
  RUN [Loop]

  SCENARIO: Hand over
    NEEDS {{item}}
    THEN work {read}

  SCENARIO: Other
    THEN work b
      AS [x]

  SCENARIO OUTLINE: Loop
    RUN [Hand over] {{outer}}
      AS [inner]
    PER [outer] IN {{input.list}}
"""
    found = plan(root, flow, list=["a"])
    assert len(found) == 1, found
    problem = found[0]
    assert problem.code == "D015"
    assert read in problem.message and "NEEDS {item}" in problem.message
    assert problem.location is not None and problem.location.line == 11


def test_what_the_scenario_reads(root: Path) -> None:
    (root / "skein.toml").write_text('[config]\nteam = "a"\n')
    flow = f"""{HEAD}  RUN [Hand over] {{root_line.value}}

  SCENARIO: Hand over
    NEEDS {{item}}
    THEN work {{item}}
      AS [own]
    THEN triage {{own.value}} for {{hand_over.own.value}}
    THEN triage {{input.x}} for {{config.team}}
      AS [b]
    THEN work {{run.id}}
      AS [c]
    THEN work {{item.a.b}}
      AS [d]
"""
    assert plan(root, flow, x=1) == ()


def test_an_outline_with_needs(root: Path) -> None:
    flow = f"""{HEAD}  RUN [Passes] {{input.list}} for {{root_line.value}}

  SCENARIO OUTLINE: Passes
    NEEDS {{things}} for {{who}}
    THEN triage {{thing}} for {{who}}
    PER [thing] IN {{things}}
"""
    assert plan(root, flow, list=["a"]) == ()
    wrong = flow.replace("IN {things}", "IN {root_line.value}")
    assert codes(root, wrong, list=["a"]) == [("D015", 10)]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ("    NEEDS {warning} {scenario}\n    THEN work a\n", "P011"),
        ("    NEEDS {own}\n    THEN work a\n      AS [own]\n", "P010"),
    ],
)
def test_names_of_inputs(root: Path, body: str, code: str) -> None:
    values = " ".join(['"a"'] * body.split("\n")[0].count("{"))
    flow = f"{HEAD}  RUN [S] {values}\n\n  SCENARIO: S\n{body}"
    assert codes(root, flow) == [(code, 8)]


def test_an_input_with_the_name_of_the_per_variable(root: Path) -> None:
    flow = f"""{HEAD}  RUN [Passes] {{input.list}}

  SCENARIO OUTLINE: Passes
    NEEDS {{thing}}
    THEN work {{thing}}
    PER [thing] IN {{input.list}}
"""
    assert codes(root, flow, list=["a"]) == [("P010", 8)]


def test_a_run_cannot_start_in_it(root: Path) -> None:
    assert codes(root, f"FLOW: F\n{ONE}") == [("P046", 3)]


def test_a_flow_without_needs_has_the_plan_it_had(root: Path) -> None:
    from skein.model.serialize import to_json

    path = root / "flows/needs.skein"
    path.write_text(f"{HEAD}  RUN [Plain]\n\n  SCENARIO: Plain\n    THEN work a\n")
    found = Skein(root).plan(path).plan
    assert found is not None and "given" not in str(to_json(found))


def test_the_scope_lists_the_inputs(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = root / "flows/needs.skein"
    path.write_text(f'{HEAD}  RUN [Escalate] {{root_line.value}} because "a"\n\n{TWO}')
    scope = Skein(root).scope_at(path, 9)
    assert scope.needs == ("item", "reason") and scope.names == ()
    assert Skein(root).scope_at(path, 5).needs == ()
    assert main(["scope", str(path), "9", "--root", str(root)]) == 0
    assert "{item}: input of the scenario" in capsys.readouterr().out
