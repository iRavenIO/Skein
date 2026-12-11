from skein.model.plan import Problem
from skein.planner.dataflow import (
    PlanInfo,
    definitely_produced,
    possibly_produced,
)
from skein.planner.dataflow import check_references as flow
from skein.planner.graph import CALL, HANDLER, JUMP, NEXT, RETURN, ROUTE, Graph
from skein.planner.scopes import loop_variables
from tests.unit.planner.helpers import Outputs, build, node_of


def check_references(graph: Graph, plan: PlanInfo) -> list[Problem]:
    """The problems of resolving the references, then those of the data flow."""
    return [*plan.resolution, *flow(graph, plan)]


def kinds(graph: Graph, ref_name: str) -> set[tuple[str, str]]:
    return {
        (edge.kind, graph.lines[edge.target].ref_name or graph.scenario_of[edge.target])
        for edge in graph.out_edges(node_of(graph, ref_name))
    }


def codes(graph: Graph, plan: PlanInfo) -> list[str]:
    return [problem.code for problem in check_references(graph, plan)]


ROUTED = """\
FEATURE: Routes
  BACKGROUND:
    ON [failed]
      GO to [Report]

  SCENARIO: Main
    THEN collect
      AS [collect]
      ON [high_risk]
        GO to [Approve]
      ON [failed]
        GO to [Recover]
    GO to [Assign]

  SCENARIO: Approve
    WAIT for approval
      AS [approval]
    GO to [Assign]

  SCENARIO: Recover
    THEN repair
      AS [repair]

  SCENARIO: Assign
    THEN assign
      AS [assign]

  SCENARIO: Report
    THEN notify {run.failure.step}
      AS [notify]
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
    jump = node_of(graph, "collect") + 1  # the GO line has no reference name
    assert {(e.kind, e.target) for e in graph.out_edges(jump)} == {(JUMP, node_of(graph, "assign"))}
    assert kinds(graph, "notify") == set()  # the handler never jumps to itself
    assert check_references(graph, plan) == []


CALLS = """\
FEATURE: Calls
  SCENARIO: Main
    THEN list
      AS [list]
    RUN [Shared]
      AS [called]
    THEN after {shared.inside.value}
      AS [after]
    RUN [Pass]
      AS [scores]
    THEN total {scores.results}
      AS [total]

  SCENARIO: Shared
    THEN inside
      AS [inside]

  SCENARIO OUTLINE: Pass
    THEN score {item}
      AS [score]
    RETURN {score.value}

    PER [item] IN {list.items}
      STOP ON FAILURE
"""

CALL_OUTPUTS: Outputs = {
    "list": {"items": "list[str]"},
    "inside": {"value": "str"},
    "score": {"value": "int"},
}


def test_a_call_shares_the_context_and_an_each_pass_does_not() -> None:
    graph, plan = build(CALLS, CALL_OUTPUTS)
    call = node_of(graph, "called")
    assert (CALL, node_of(graph, "inside")) in {(e.kind, e.target) for e in graph.out_edges(call)}
    assert (RETURN, call) in {(e.kind, e.target) for e in graph.out_edges(node_of(graph, "inside"))}
    assert "shared.inside" in definitely_produced(graph, node_of(graph, "after"))
    assert "scores" in definitely_produced(graph, node_of(graph, "total"))
    assert "pass.score" not in possibly_produced(graph, node_of(graph, "total"))
    assert check_references(graph, plan) == []


def test_an_outline_pass_hides_what_it_commits() -> None:
    # A line of another scenario is read with its scenario's name (docs/20 · Reading a value).
    graph, plan = build(
        CALLS.replace("THEN total {scores.results}", "THEN total {score.value}"), CALL_OUTPUTS
    )
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D012"]
    assert problems[0].hint == "Write {pass.score.value}."
    graph, plan = build(
        CALLS.replace("THEN total {scores.results}", "THEN total {pass.score.value}"),
        CALL_OUTPUTS,
    )
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D001"]
    assert "no path to this line produces pass.score" in problems[0].message


def test_loop_variables_are_visible_only_inside_a_pass() -> None:
    graph, plan = build(CALLS, CALL_OUTPUTS)
    variables = loop_variables(plan.feature, graph)
    assert variables[node_of(graph, "score")] == frozenset({"item"})
    assert variables.get(node_of(graph, "total"), frozenset()) == frozenset()
    graph, plan = build(
        CALLS.replace("THEN total {scores.results}", "THEN total {item}"), CALL_OUTPUTS
    )
    assert codes(graph, plan) == ["D006"]
    graph, plan = build(
        CALLS.replace("THEN total {scores.results}", "THEN total {each.item}"), CALL_OUTPUTS
    )
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D006"] and problems[0].hint == "Write {item}."
    graph, plan = build(
        CALLS.replace("THEN total {scores.results}", "THEN total {scores}"), CALL_OUTPUTS
    )
    assert codes(graph, plan) == ["D011"]


BRANCHED = """\
FEATURE: Branches
  SCENARIO: Main
    THEN start
      AS [start]
      ON [high_risk]
        GO to [Side]
    THEN middle
      AS [middle]
    GO to [Join]

  SCENARIO: Side
    THEN other
      AS [other]
    GO to [Join]

  SCENARIO: Join
    THEN use {middle.value} and {side.other.value}
      AS [use]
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
    assert possibly_produced(graph, use) == {"start", "middle", "side.other"}
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D002", "D002"]
    assert "middle is produced on only some paths" in problems[0].message
    hint = problems[0].hint
    assert hint is not None
    assert hint.endswith("{middle.value?}.")
    optional = BRANCHED.replace(
        "{middle.value} and {side.other.value}", "{middle.value?} and {side.other.value?}"
    )
    graph, plan = build(optional, BRANCH_OUTPUTS)
    assert check_references(graph, plan) == []


def test_a_producer_that_runs_later_or_never_is_reported() -> None:
    later = """\
FEATURE: Order
  SCENARIO: Main
    THEN use {make.value}
      AS [use]
    THEN make
      AS [make]
"""
    graph, plan = build(later, {"make": {"value": "str"}})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D001"]
    assert "no path to this line produces make" in problems[0].message
    missing = later.replace("    THEN make\n      AS [make]\n", "")
    graph, plan = build(missing)
    assert [p.message for p in check_references(graph, plan)] == ["no line produces make"]


def test_a_capped_loop_reaches_a_fixed_point() -> None:
    looping = """\
FEATURE: Loop
  SCENARIO: Main
    THEN fix
      AS [fix]
    AND judge {fix.patch}
      AS [judge]
      ON [rejected]
        GO to [Main] AT MOST 3 TIMES
    THEN report {judge.reason}
      AS [report]
"""
    graph, plan = build(
        looping,
        {"fix": {"patch": "File"}, "judge": {"reason": "str"}},
    )
    assert definitely_produced(graph, node_of(graph, "report")) == {"fix", "judge"}
    assert check_references(graph, plan) == []


def test_the_global_handler_reads_only_run_input_config_or_optional() -> None:
    handled = """\
FEATURE: Handler
  BACKGROUND:
    ON [failed]
      GO to [Report]

  SCENARIO: Main
    THEN collect
      AS [collect]

  SCENARIO: Report
    THEN notify {collect.files} about {run.id} for {input.repo}
      AS [notify]
    AND retry {collect.files?}
      AS [retry]
"""
    graph, plan = build(handled, {"collect": {"files": "list[str]"}})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D005"]
    assert "the global handler cannot read {collect.files}" in problems[0].message


def test_unknown_outputs_types_and_run_facts() -> None:
    feature = """\
FEATURE: Outputs
  SCENARIO: Main
    THEN collect
      AS [collect]
    THEN count {collect.files}
      AS [count]
    THEN show {collect.missing}
      AS [show]
    THEN trace {run.failure}
      AS [trace]
"""
    graph, plan = build(feature, {"collect": {"files": "list[str]"}}, types={"count": "int"})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D004", "D003", "D007"]
    assert "{collect.files} is list[str], but p0 takes int" in problems[0].message
    assert problems[1].hint == "Outputs of that line: files"


def test_a_run_of_an_outline_offers_results_failed_and_rejected() -> None:
    feature = """\
FEATURE: Fanout
  SCENARIO: Main
    THEN list
      AS [list]
    RUN [One]
      AS [scores]
    THEN sum {scores.results} and {scores.wrong}
      AS [sum]

  SCENARIO OUTLINE: One
    THEN score {check}
      AS [score]

    PER [check] IN {list.checks}
      STOP ON FAILURE
"""
    graph, plan = build(feature, {"list": {"checks": "list[str]"}})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D003"]
    assert "scores has no output 'wrong'" in problems[0].message


def test_a_per_source_needs_a_list() -> None:
    feature = """\
FEATURE: Fanout
  SCENARIO: Main
    THEN list
      AS [list]
    RUN [One]
      AS [scores]

  SCENARIO OUTLINE: One
    THEN score {check}
      AS [score]

    PER [check] IN {list.count}
      STOP ON FAILURE
"""
    graph, plan = build(feature, {"list": {"count": "int"}})
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D004"]
    assert "the PER source takes list" in problems[0].message


def test_a_failed_line_commits_nothing_on_its_handler_path() -> None:
    feature = """\
FEATURE: Recovery
  SCENARIO: Main
    THEN collect
      AS [collect]
      ON [failed]
        GO to [Recover]
    THEN use {collect.files}
      AS [use]

  SCENARIO: Recover
    THEN repair {collect.files}
      AS [repair]
"""
    graph, plan = build(feature, {"collect": {"files": "list[str]"}})
    assert definitely_produced(graph, node_of(graph, "use")) == {"collect"}
    assert definitely_produced(graph, node_of(graph, "repair")) == set()
    problems = check_references(graph, plan)
    assert [p.code for p in problems] == ["D001"]
    location = problems[0].location
    assert location is not None
    assert location.line == 11  # 10 in 0.2.0: the handler route takes two lines now


def test_references_in_templates_and_returns_are_checked() -> None:
    feature = """\
FEATURE: Templates
  SCENARIO: Main
    THEN collect
      AS [collect]
    THEN note MR {collect.iid} is ready
      AS [note]
    RETURN {collect.missing}
"""
    graph, plan = build(feature, {"collect": {"iid": "int"}})
    assert [p.code for p in check_references(graph, plan)] == ["D003"]
