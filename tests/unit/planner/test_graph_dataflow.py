import re

from skein.kinds.scenario import ScenarioKind
from skein.kinds.start import StartKind
from skein.kinds.task import TaskKind
from skein.kinds.wait import WaitKind
from skein.kinds.watch import WatchKind
from skein.language.parser import parse
from skein.model.definitions import StepDef
from skein.model.plan import BoundLine
from skein.planner.bind import bind_line
from skein.planner.dataflow import (
    PlanInfo,
    check_references,
    definitely_produced,
    each_variables,
    possibly_produced,
)
from skein.planner.graph import CALL, HANDLER, JUMP, NEXT, RETURN, ROUTE, Graph, build_graph
from skein.sdk.patterns import compile_pattern

TABLE = {
    keyword: kind.name
    for kind in (StartKind(), TaskKind(), WaitKind(), WatchKind(), ScenarioKind())
    for keyword in kind.keywords
}

Outputs = dict[str, dict[str, str]]


def _name(text: str, used: set[str]) -> str:
    bare = re.sub(r"\{[^}]*\}", " ", text)
    name = re.sub(r"\W+", "_", bare).strip("_").lower() or "step"
    while name in used:
        name += "_x"
    used.add(name)
    return name


def _pattern(text: str, type_name: str) -> str:
    counter = iter(range(99))
    return re.sub(r"\{[^}]*\}", lambda _: f"{{p{next(counter)}:{type_name}}}", text)


def build(
    text: str, outputs: Outputs | None = None, types: dict[str, str] | None = None
) -> tuple[Graph, PlanInfo]:
    """Parse a feature and bind every line to a step named after its words."""
    feature, problems = parse(text, TABLE)
    assert not problems and feature is not None, problems
    steps: dict[str, StepDef] = {}
    bound: list[BoundLine] = []
    used: set[str] = set()
    for scenario in feature.scenarios:
        for line in scenario.lines:
            if line.control is not None:
                result = bind_line(line, None)
            else:
                name = _name(line.text, used)
                pattern = _pattern(line.text, (types or {}).get(name, "str"))
                definition = StepDef(
                    id=f"steps:{name}",
                    keyword=line.keyword,
                    kind=TABLE[line.keyword],
                    pattern=pattern,
                    name=name,
                    params=compile_pattern(pattern).params,
                    outputs=(outputs or {}).get(name, {}),
                )
                steps[definition.id] = definition
                result = bind_line(line, definition)
            assert isinstance(result, BoundLine), result
            bound.append(result)
    return build_graph(feature, bound), PlanInfo(feature, steps)


def node_of(graph: Graph, ref_name: str) -> int:
    return next(node for node, line in enumerate(graph.lines) if line.ref_name == ref_name)


def kinds(graph: Graph, ref_name: str) -> set[tuple[str, str]]:
    return {
        (edge.kind, graph.lines[edge.target].ref_name or graph.scenario_of[edge.target])
        for edge in graph.out_edges(node_of(graph, ref_name))
    }


def codes(graph: Graph, plan: PlanInfo) -> list[str]:
    return [problem.code for problem in check_references(graph, plan)]


ROUTED = """\
Feature: Routes
  Background:
    On fail go to: Report

  Scenario: Main
    Then collect
      As: collect
      On high_risk go to: Approve
      On fail go to: Recover
    Go to: Assign

  Scenario: Approve
    Wait for approval
      As: approval
    Go to: Assign

  Scenario: Recover
    Then repair
      As: repair

  Scenario: Assign
    Then assign
      As: assign

  Scenario: Report
    Then notify {run.failure.step}
      As: notify
"""


def test_edges_of_jumps_routes_handlers_and_the_global_handler() -> None:
    graph, plan = build(ROUTED)
    assert graph.entry == node_of(graph, "collect")
    assert graph.handler == "Report"
    assert kinds(graph, "collect") == {
        (NEXT, "Main"),
        (ROUTE, "approval"),
        ("fail", "repair"),
        (HANDLER, "notify"),
    }
    jump = node_of(graph, "collect") + 1  # the Go to: line has no reference name
    assert {(e.kind, e.target) for e in graph.out_edges(jump)} == {(JUMP, node_of(graph, "assign"))}
    assert kinds(graph, "notify") == set()  # the handler never jumps to itself
    assert check_references(graph, plan) == []


CALLS = """\
Feature: Calls
  Scenario: Main
    Then list
      As: list
    Run "Shared"
      As: shared
    Then after {inside.value}
      As: after
    Each item in {list.items} run "Pass"
      As: scores
    Then total {scores.results}
      As: total

  Scenario: Shared
    Then inside
      As: inside

  Scenario: Pass
    Then score {each.item}
      As: score
    Return {score.value}
"""

CALL_OUTPUTS: Outputs = {
    "list": {"items": "list[str]"},
    "inside": {"value": "str"},
    "score": {"value": "int"},
}


def test_a_call_shares_the_context_and_an_each_pass_does_not() -> None:
    graph, plan = build(CALLS, CALL_OUTPUTS)
    call = node_of(graph, "shared")
    assert (CALL, node_of(graph, "inside")) in {(e.kind, e.target) for e in graph.out_edges(call)}
    assert (RETURN, call) in {(e.kind, e.target) for e in graph.out_edges(node_of(graph, "inside"))}
    assert "inside" in definitely_produced(graph, node_of(graph, "after"))
    assert "scores" in definitely_produced(graph, node_of(graph, "total"))
    assert "score" not in possibly_produced(graph, node_of(graph, "total"))
    assert check_references(graph, plan) == []


def test_an_each_pass_hides_what_it_commits() -> None:
    graph, plan = build(
        CALLS.replace("Then total {scores.results}", "Then total {score.value}"), CALL_OUTPUTS
    )
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D001"]
    assert "no path to this line produces score" in problems[0].message


def test_each_variables_are_visible_only_inside_a_pass() -> None:
    graph, _ = build(CALLS, CALL_OUTPUTS)
    assert each_variables(graph)[node_of(graph, "score")] == frozenset({"item"})
    assert each_variables(graph)[node_of(graph, "total")] == frozenset()
    graph, plan = build(
        CALLS.replace("Then total {scores.results}", "Then total {each.item}"), CALL_OUTPUTS
    )
    assert codes(graph, plan) == ["D006"]


BRANCHED = """\
Feature: Branches
  Scenario: Main
    Then start
      As: start
      On high_risk go to: Side
    Then middle
      As: middle
    Go to: Join

  Scenario: Side
    Then other
      As: other
    Go to: Join

  Scenario: Join
    Then use {middle.value} and {other.value}
      As: use
"""

BRANCH_OUTPUTS: Outputs = {
    "start": {"risk": "str"},
    "middle": {"value": "str"},
    "other": {"value": "str"},
}


def test_a_producer_on_some_paths_needs_a_question_mark() -> None:
    graph, plan = build(BRANCHED, BRANCH_OUTPUTS)
    use = node_of(graph, "use")
    assert definitely_produced(graph, use) == {"start"}
    assert possibly_produced(graph, use) == {"start", "middle", "other"}
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D002", "D002"]
    assert "middle is produced on only some paths" in problems[0].message
    assert problems[0].hint.endswith("{middle.value?}.")
    optional = BRANCHED.replace(
        "{middle.value} and {other.value}", "{middle.value?} and {other.value?}"
    )
    graph, plan = build(optional, BRANCH_OUTPUTS)
    assert check_references(graph, plan) == []


def test_a_producer_that_runs_later_or_never_is_reported() -> None:
    later = """\
Feature: Order
  Scenario: Main
    Then use {make.value}
      As: use
    Then make
      As: make
"""
    graph, plan = build(later, {"make": {"value": "str"}})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D001"]
    assert "no path to this line produces make" in problems[0].message
    missing = later.replace("    Then make\n      As: make\n", "")
    graph, plan = build(missing)
    assert [p.message for p in check_references(graph, plan)] == ["no line produces make"]


def test_a_capped_loop_reaches_a_fixed_point() -> None:
    looping = """\
Feature: Loop
  Scenario: Main
    Then fix
      As: fix
    And judge {fix.patch}
      As: judge
      On rejected go to: Main, at most 3 times
    Then report {judge.reason}
      As: report
"""
    graph, plan = build(
        looping,
        {"fix": {"patch": "File"}, "judge": {"reason": "str"}},
    )
    assert definitely_produced(graph, node_of(graph, "report")) == {"fix", "judge"}
    assert check_references(graph, plan) == []


def test_the_global_handler_reads_only_run_input_config_or_optional() -> None:
    handled = """\
Feature: Handler
  Background:
    On fail go to: Report

  Scenario: Main
    Then collect
      As: collect

  Scenario: Report
    Then notify {collect.files} about {run.id} for {input.repo}
      As: notify
    And retry {collect.files?}
      As: retry
"""
    graph, plan = build(handled, {"collect": {"files": "list[str]"}})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D005"]
    assert "the global handler cannot read {collect.files}" in problems[0].message


def test_unknown_outputs_types_and_run_facts() -> None:
    feature = """\
Feature: Outputs
  Scenario: Main
    Then collect
      As: collect
    Then count {collect.files}
      As: count
    Then show {collect.missing}
      As: show
    Then trace {run.failure}
      As: trace
"""
    graph, plan = build(feature, {"collect": {"files": "list[str]"}}, types={"count": "int"})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D004", "D003", "D007"]
    assert "{collect.files} is list[str], but p0 takes int" in problems[0].message
    assert problems[1].hint == "Outputs of that line: files"


def test_an_each_line_offers_results_and_failed() -> None:
    feature = """\
Feature: Fanout
  Scenario: Main
    Then list
      As: list
    Each check in {list.checks} run "One"
      As: scores
    Then sum {scores.results} and {scores.wrong}
      As: sum

  Scenario: One
    Then score {each.check}
      As: score
"""
    graph, plan = build(feature, {"list": {"checks": "list[str]"}})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D003"]
    assert "scores has no output 'wrong'" in problems[0].message


def test_an_each_line_needs_a_list() -> None:
    feature = """\
Feature: Fanout
  Scenario: Main
    Then list
      As: list
    Each check in {list.count} run "One"
      As: scores

  Scenario: One
    Then score {each.check}
      As: score
"""
    graph, plan = build(feature, {"list": {"count": "int"}})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D004"]
    assert "the Each list takes list" in problems[0].message


def test_a_failed_line_commits_nothing_on_its_handler_path() -> None:
    feature = """\
Feature: Recovery
  Scenario: Main
    Then collect
      As: collect
      On fail go to: Recover
    Then use {collect.files}
      As: use

  Scenario: Recover
    Then repair {collect.files}
      As: repair
"""
    graph, plan = build(feature, {"collect": {"files": "list[str]"}})
    assert definitely_produced(graph, node_of(graph, "use")) == {"collect"}
    assert definitely_produced(graph, node_of(graph, "repair")) == set()
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D001"]
    assert problems[0].location.line == 10


def test_references_in_templates_and_returns_are_checked() -> None:
    feature = """\
Feature: Templates
  Scenario: Main
    Then collect
      As: collect
    Then note MR {collect.iid} is ready
      As: note
    Return {collect.missing}
"""
    graph, plan = build(feature, {"collect": {"iid": "int"}})
    assert [p.code for p in check_references(graph, plan)] == ["D003"]
