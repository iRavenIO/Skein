"""Scopes, keys, the resolution of references, outlines and entry (T13.7)."""

from pathlib import Path

import pytest

from skein import Skein

STEPS = '''from skein import Result, start, then


@start("go {text}", outputs={"value": str})
def go(ctx, text):
    """Start."""
    return Result(0, outputs={"value": text})


@then("work {text}", outputs={"value": str, "ok": bool})
def work(ctx, text):
    """Work."""
    return Result(0, outputs={"value": text, "ok": True})


@then("judge {text}", outputs={"level": str}, codes={2: "poor"})
def judge(ctx, text):
    """Judge."""
    return Result(0, outputs={"level": "good"})
'''


@pytest.fixture
def project(tmp_path: Path) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/steps.py").write_text(STEPS)
    return Skein(tmp_path)


def plan(project: Skein, body: str) -> tuple[list[tuple[str, int]], list[str]]:
    path = Path(project.root) / "t.feature"
    path.write_text("FEATURE: T\n" + body)
    found = project.plan(path, {"items": ["a"], "x": "1"})
    problems = [(p.code, p.location.line if p.location else 0) for p in found.problems]
    keys = [line.key or "" for line in found.plan.lines] if found.plan else []
    return problems, keys


def codes(project: Skein, body: str) -> list[str]:
    return [code for code, _ in plan(project, body)[0]]


def test_keys_are_names_in_the_root_scope_and_prefixed_elsewhere(project: Skein) -> None:
    problems, keys = plan(
        project,
        "  SCENARIO: Main\n    THEN work a\n      AS [first]\n    RUN [Other]\n"
        "  SCENARIO: Other\n    THEN work b\n      AS [second]\n",
    )
    assert problems == []
    assert keys == ["first", "other", "other.second"]
    problems, keys = plan(
        project,
        "  THEN work a\n    AS [first]\n  RUN [Other]\n  SCENARIO: Other\n    THEN work b\n"
        "      AS [second]\n",
    )
    assert problems == [] and keys == ["first", "other", "other.second"]


def test_reading_order_line_then_root_then_variable_then_scenario(project: Skein) -> None:
    body = (
        "  THEN work a\n    AS [root_line]\n"
        "  RUN [Per item]\n    AS [passes]\n"
        "  SCENARIO OUTLINE: Per item\n"
        "    THEN work {root_line.value}\n      AS [local]\n"  # (2) a line of the root scope
        "    THEN work {local.value}\n      AS [again]\n"  # (1) a line of this scenario
        "    THEN work {item}\n      AS [with_item]\n"  # (3) a loop variable
        "    THEN work {item.field}\n      AS [with_field]\n"
        "    RUN [Other]\n      AS [called]\n"
        "    THEN work {other.inside.value}\n      AS [outer]\n"  # (4) a scenario, then a line
        "\n    PER [item] IN {input.items}\n"
        "  SCENARIO: Other\n    THEN work b\n      AS [inside]\n"
    )
    problems, _ = plan(project, body)
    assert problems == []


def test_a_one_part_reference_that_is_not_a_loop_variable_is_d011(project: Skein) -> None:
    assert codes(project, "  THEN work {nothing}\n") == ["D011"]
    assert codes(project, "  THEN work a\n    AS [first]\n  THEN work {first}\n") == ["D011"]


def test_a_line_of_another_scenario_needs_its_scenario_d012(project: Skein) -> None:
    body = (
        "  RUN [A]\n    AS [called]\n  RUN [B]\n    AS [again]\n"
        "  SCENARIO: A\n    THEN work a\n      AS [answer]\n"
        "  SCENARIO: B\n    THEN work {answer.value}\n"
    )
    found = project.plan(_write(project, body), {})
    problems = [p for p in found.problems if p.code == "D012"]
    assert len(problems) == 1
    assert problems[0].hint == "Write {a.answer.value}."


def _write(project: Skein, body: str) -> Path:
    path = Path(project.root) / "t.feature"
    path.write_text("FEATURE: T\n" + body)
    return path


def test_a_name_may_be_used_in_two_scenarios_but_not_in_the_root_scope(project: Skein) -> None:
    body = (
        "  RUN [A]\n    AS [ra]\n  RUN [B]\n    AS [rb]\n"
        "  SCENARIO: A\n    THEN work a\n      AS [answer]\n"
        "  SCENARIO: B\n    THEN work b\n      AS [answer]\n"
    )
    problems, keys = plan(project, body)
    assert problems == [] and keys == ["ra", "rb", "a.answer", "b.answer"]
    clash = (
        "  THEN work x\n    AS [answer]\n  RUN [A]\n    AS [ra]\n"
        "  SCENARIO: A\n    THEN work a\n      AS [answer]\n"
    )
    found = project.plan(_write(project, clash), {})
    [problem] = [p for p in found.problems if p.code == "P010"]
    assert "answer" in problem.message and "root scope" in problem.message
    twice = "  SCENARIO: A\n    THEN work a\n      AS [x]\n    THEN work b\n      AS [x]\n"
    assert codes(project, twice) == ["P010"]


def test_a_run_line_may_have_the_name_of_its_own_target_only(project: Skein) -> None:
    ok = "  RUN [Triage]\n  SCENARIO: Triage\n    THEN work a\n"
    assert codes(project, ok) == []
    other = "  THEN work a\n    AS [triage]\n  SCENARIO: Triage\n    THEN work b\n"
    assert codes(project, other) == ["P010"]
    same = "  RUN [A]\n  RUN [A]\n  SCENARIO: A\n    THEN work a\n"
    assert codes(project, same) == ["P010"]


def test_reserved_names_are_p011(project: Skein) -> None:
    assert codes(project, "  THEN work a\n    AS [then]\n") == ["P011"]
    assert codes(project, "  THEN work a\n    AS [Run]\n") == ["P011"]
    assert codes(project, "  THEN work a\n    AS [input]\n") == ["P011"]
    assert codes(project, "  RUN [Go]\n  SCENARIO: Go\n    THEN work a\n") == ["P011"]
    outline = (
        "  RUN [T]\n  SCENARIO OUTLINE: T\n    THEN work {per}\n\n    PER [per] IN {input.items}\n"
    )
    assert codes(project, outline) == ["P011"]


def test_an_outline_is_not_an_entry_or_a_jump_target_k009_k010(project: Skein) -> None:
    first = "  SCENARIO OUTLINE: T\n    THEN work {x}\n\n    PER [x] IN {input.items}\n"
    assert codes(project, first) == ["K009"]
    go = (
        "  SCENARIO: Main\n    GO to [T]\n"
        "  SCENARIO OUTLINE: T\n    THEN work {x}\n\n    PER [x] IN {input.items}\n"
    )
    assert codes(project, go) == ["K010"]
    route = (
        "  SCENARIO: Main\n    THEN judge a\n      ON [poor]\n        GO to [T]\n"
        "  SCENARIO OUTLINE: T\n    THEN work {x}\n\n    PER [x] IN {input.items}\n"
    )
    assert codes(project, route) == ["K010"]
    handler = (
        "  BACKGROUND:\n    ON [failed]\n      GO to [T]\n  SCENARIO: Main\n    THEN work a\n"
        "  SCENARIO OUTLINE: T\n    THEN work b\n      AS [tb]\n\n    PER [x] IN {input.items}\n"
    )
    assert codes(project, handler) == ["K010"]
    local = (
        "  SCENARIO: Main\n    THEN work a\n      ON [failed]\n        GO to [T]\n"
        "  SCENARIO OUTLINE: T\n    THEN work b\n      AS [tb]\n\n    PER [x] IN {input.items}\n"
    )
    assert codes(project, local) == ["K010"]
    run = (
        "  SCENARIO: Main\n    RUN [T]\n"
        "  SCENARIO OUTLINE: T\n    THEN work {x}\n\n    PER [x] IN {input.items}\n"
    )
    assert codes(project, run) == []


def test_a_loop_variable_is_visible_through_run_go_and_routes_not_in_the_global_handler(
    project: Skein,
) -> None:
    body = (
        "  BACKGROUND:\n    ON [failed]\n      GO to [Report]\n"
        "  SCENARIO: Main\n    RUN [T]\n      AS [passes]\n"
        "  SCENARIO OUTLINE: T\n    THEN judge {x}\n      AS [j]\n"
        "      ON [poor]\n        GO to [Routed]\n    RUN [Called]\n      AS [c]\n"
        "    GO to [Jumped]\n\n    PER [x] IN {input.items}\n"
        "  SCENARIO: Routed\n    THEN work {x}\n      AS [r]\n"
        "  SCENARIO: Called\n    THEN work {x}\n      AS [w]\n"
        "  SCENARIO: Jumped\n    THEN work {x}\n      AS [m]\n"
        "  SCENARIO: Report\n    THEN work {x}\n      AS [rep]\n"
    )
    found = project.plan(_write(project, body), {"items": ["a"]})
    [problem] = found.problems
    assert problem.code == "D006" and "global handler" in problem.message


def test_an_old_loop_reference_is_d006_with_the_new_form_as_hint(project: Skein) -> None:
    body = (
        "  RUN [T]\n  SCENARIO OUTLINE: T\n    THEN work {each.x}\n\n    PER [x] IN {input.items}\n"
    )
    found = project.plan(_write(project, body), {"items": ["a"]})
    [problem] = found.problems
    assert (problem.code, problem.hint) == ("D006", "Write {x}.")


def test_the_entry_is_the_root_or_the_first_scenario(project: Skein) -> None:
    rooted = project.plan(_write(project, "  THEN work a\n  SCENARIO: S\n    THEN work b\n"), {})
    assert rooted.plan is not None and rooted.plan.entry == "(root)"
    plain = project.plan(_write(project, "  SCENARIO: S\n    THEN work b\n"), {})
    assert plain.plan is not None and plain.plan.entry == "S"
    assert rooted.plan.hash != plain.plan.hash


def test_the_source_is_read_where_each_run_line_runs_the_outline(project: Skein) -> None:
    body = (
        "  THEN work a\n    AS [first]\n  RUN [T]\n    AS [one]\n  RUN [A]\n"
        "  SCENARIO: A\n    THEN work b\n      AS [made]\n    RUN [T]\n      AS [two]\n"
        "  SCENARIO OUTLINE: T\n    THEN work {x}\n      AS [done]\n\n"
        "    PER [x] IN {made.value}\n"
    )
    found = project.plan(_write(project, body), {})
    # `made` is a line of A: the first RUN line (root scope) cannot read it (D012), the
    # second (inside A) can.
    assert [p.code for p in found.problems] == ["D012"]


def test_a_run_line_with_the_default_name_hides_its_scenario_d003(project: Skein) -> None:
    # docs/20 · Reading a value: (1) and (2) come before (4).
    hidden = (
        "  RUN [Triage]\n  THEN work {triage.made.value}\n    AS [after]\n"
        "  SCENARIO: Triage\n    THEN work a\n      AS [made]\n    RETURN {made.value}\n"
    )
    assert codes(project, hidden) == ["D003"]
    named = hidden.replace("  RUN [Triage]\n", "  RUN [Triage]\n    AS [called]\n")
    assert codes(project, named) == []
