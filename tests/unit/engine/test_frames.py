from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest

from skein import Skein
from skein.engine import frames
from skein.engine.frames import (
    Call,
    CallEach,
    End,
    Handler,
    Jump,
    Next,
    ReturnValue,
    RunState,
    Unwind,
)
from skein.engine.runtime import EngineRuntime
from skein.model.context import RunContext
from skein.model.protocols import Executor
from skein.model.result import Failure, Result
from skein.storage.layout import RunLayout
from skein.storage.store import DirectoryStore

FEATURE = """Feature: Frames
  Scenario: Main
    Then work 1
    Run "Called"
    Each item in {input.items} run "Pass"
      As: passes
    Each item in {input.items} run "Pass"
      As: kept
      Keep going
  Scenario: Called
    Go to: Other
  Scenario: Other
    Run "Inner"
      As: inner_call
  Scenario: Inner
    Then work 3
      As: inner_work
  Scenario: Pass
    Then work 4
      As: in_pass
  Scenario: Report
    Then work 5
      As: report_work
"""


class Stub:
    name = "local"
    offers: set[str] = set()

    def prepare(self, run: Any) -> None:
        pass


@pytest.fixture
def rt(tmp_path: Path) -> EngineRuntime:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/work.py").write_text(
        "from skein import then\n"
        '@then("work {value:int}", outputs={"value":int})\n'
        'def work(ctx,value):\n    """Work."""\n'
    )
    (tmp_path / "test.feature").write_text(FEATURE)
    project = Skein(tmp_path)
    planned = project.plan(tmp_path / "test.feature", {"items": ["a", "b"]})
    assert not planned.problems, planned.problems
    store = DirectoryStore(tmp_path / "runs/run-1")
    assert planned.plan is not None
    executors = cast(Mapping[str, Executor], {"local": Stub()})
    return EngineRuntime(planned.plan, project.registry, RunLayout("run-1", store), executors)


def start(rt: EngineRuntime) -> RunState:
    ctx = RunContext("run-1", inputs={"items": ["a", "b"]}, path=["Main"])
    return RunState([frames.enter(rt.plan, "Main", ctx, "root")], ctx, path=["Main"])


def line(rt: EngineRuntime, scenario: str, index: int = 0) -> Any:
    return frames.scenario_lines(rt.plan)[scenario][index]


def journal(rt: EngineRuntime) -> list[str]:
    return [record["type"] for record in rt.journal.read()]


def test_a_jump_inside_a_called_frame_returns_to_the_caller(rt: EngineRuntime) -> None:
    state = start(rt)
    state.stack[0].index = 1
    run_line = line(rt, "Main", 1)
    assert frames.apply(Call("Called", run_line), state, rt) is None
    assert [f.scenario for f in state.stack] == ["Main", "Called"]
    frames.apply(Jump("Other"), state, rt)
    assert [f.scenario for f in state.stack] == ["Main", "Other"]
    assert state.stack[-1].frame_id == "root" and state.stack[-1].called

    frames.apply(Call("Inner", line(rt, "Other")), state, rt)
    inner = state.stack[-1]
    rt.commit_outputs(inner, "inner_work", {"value": 3}, {"tokens": 2})
    frames.apply(ReturnValue(3), state, rt)
    assert inner.next_line() is None

    decision = frames.end(state, rt)
    assert decision is not None
    finished, outcome, frame = decision
    assert finished == line(rt, "Other") and outcome.is_ok and frame.scenario == "Other"
    # A plain Run shares the context; a returned value is committed under the line's name.
    assert frame.ctx.outputs["inner_work"] == {"value": 3}
    assert frame.ctx.outputs["inner_call"] == {"value": 3}
    frames.apply(Next(), state, rt)

    decision = frames.end(state, rt)
    assert decision is not None and decision[0] == run_line and decision[2] is state.stack[0]
    assert state.stack[0].ctx.outputs["inner_work"] == {"value": 3}
    assert "inner_call" in state.stack[0].ctx.outputs
    assert state.path == ["Main", "Called", "Other", "Inner"]
    assert state.stack[0].ctx.path == state.path
    assert journal(rt) == ["call", "jump", "call", "commit", "return", "commit", "return"]


def test_each_runs_passes_on_branches_and_commits_once(rt: EngineRuntime) -> None:
    state = start(rt)
    each = line(rt, "Main", 2)
    frames.apply(CallEach("Pass", each, ("a", "b"), "item"), state, rt)
    first = state.stack[-1]
    assert first.frame_id == "root/3.1" and first.ctx.each == {"item": "a"}
    rt.commit_outputs(first, "in_pass", {"value": 4}, {"tokens": 3})
    frames.apply(ReturnValue("A"), state, rt)
    assert frames.end(state, rt) is None
    second = state.stack[-1]
    assert second.frame_id == "root/3.2" and "in_pass" not in second.ctx.outputs
    frames.apply(ReturnValue("B"), state, rt)
    decision = frames.end(state, rt)
    assert decision is not None and decision[0] == each and decision[1].is_ok
    root = state.stack[0].ctx
    assert root.outputs["passes"] == {"results": ["A", "B"], "failed": 0}
    assert "in_pass" not in root.outputs
    assert root.metrics == {"tokens": 3}
    assert rt.metrics == {"tokens": 3}


def test_unwinding_a_pass_fails_the_each_line_or_keeps_going(rt: EngineRuntime) -> None:
    state = start(rt)
    each = line(rt, "Main", 2)
    frames.apply(CallEach("Pass", each, ("a", "b"), "item"), state, rt)
    decision = frames.apply(Unwind(Failure("failed", "no")), state, rt)
    assert decision is not None
    assert decision[0] == each and decision[1].failure == Failure(
        "failed", "pass 1, item index 0: no"
    )
    assert len(state.stack) == 1 and state.stack[0].pending is None

    kept = start(rt)
    frames.apply(CallEach("Pass", line(rt, "Main", 3), ("a", "b"), "item"), kept, rt)
    assert frames.apply(Unwind(Failure("failed", "no")), kept, rt) is None
    frames.apply(ReturnValue("B"), kept, rt)
    decision = frames.end(kept, rt)
    assert decision is not None and decision[1].is_ok
    assert kept.stack[0].ctx.outputs["kept"] == {"results": [None, "B"], "failed": 1}


def test_nested_each_sees_both_items_and_empty_lists_commit_at_once(rt: EngineRuntime) -> None:
    state = start(rt)
    each = line(rt, "Main", 2)
    frames.apply(CallEach("Pass", each, ("a",), "outer"), state, rt)
    frames.apply(CallEach("Pass", each, ("x",), "inner"), state, rt)
    assert state.stack[-1].frame_id == "root/3.1/3.1"
    assert state.stack[-1].ctx.each == {"outer": "a", "inner": "x"}

    empty = start(rt)
    decision = frames.apply(CallEach("Pass", each, (), "item"), empty, rt)
    assert decision is not None and decision[1].result == Result(
        0, outputs={"results": [], "failed": 0}
    )


def test_handler_and_end(rt: EngineRuntime) -> None:
    state = start(rt)
    frames.apply(Call("Called", line(rt, "Main", 1)), state, rt)
    frames.apply(Handler("Report", Failure("error", "boom"), "work"), state, rt)
    assert [f.scenario for f in state.stack] == ["Report"] and state.failed and state.in_handler
    assert state.stack[0].ctx.failure == {"step": "work", "reason": "error", "message": "boom"}
    frames.apply(End(True, Failure("error", "boom")), state, rt)
    assert not state.stack and state.failure == Failure("error", "boom")
