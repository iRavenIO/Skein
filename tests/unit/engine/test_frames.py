from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import pytest

from skein import Skein
from skein.engine import frames
from skein.engine.frames import (
    Call,
    CallOutline,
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

FEATURE = """FEATURE: Frames
  SCENARIO: Main
    THEN work 1
    RUN [Called]
    RUN [Pass]
      AS [passes]
    RUN [Keeper]
      AS [kept]
  SCENARIO: Called
    GO to [Other]
  SCENARIO: Other
    RUN [Inner]
      AS [inner_call]
  SCENARIO: Inner
    THEN work 3
      AS [inner_work]
  SCENARIO OUTLINE: Pass
    THEN work 4
      AS [in_pass]

    PER [item] IN {input.items}
      STOP ON FAILURE
  SCENARIO OUTLINE: Keeper
    THEN work 4
      AS [kept_work]

    PER [item] IN {input.items}
  SCENARIO: Report
    THEN work 5
      AS [report_work]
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
    rt.commit_outputs(inner, "inner.inner_work", {"value": 3}, {"tokens": 2})
    frames.apply(ReturnValue(3), state, rt)
    assert inner.next_line() is None

    decision = frames.end(state, rt)
    assert decision is not None
    finished, outcome, frame = decision
    assert finished == line(rt, "Other") and outcome.is_ok and frame.scenario == "Other"
    # A plain Run shares the context; a returned value is committed under the line's name.
    assert frame.ctx.outputs["inner.inner_work"] == {"value": 3}
    assert frame.ctx.outputs["other.inner_call"] == {"value": 3}
    frames.apply(Next(), state, rt)

    decision = frames.end(state, rt)
    assert decision is not None and decision[0] == run_line and decision[2] is state.stack[0]
    assert state.stack[0].ctx.outputs["inner.inner_work"] == {"value": 3}
    assert "other.inner_call" in state.stack[0].ctx.outputs
    assert state.path == ["Main", "Called", "Other", "Inner"]
    assert state.stack[0].ctx.path == state.path
    assert journal(rt) == ["call", "jump", "call", "commit", "return", "commit", "return"]


def test_each_runs_passes_on_branches_and_commits_once(rt: EngineRuntime) -> None:
    state = start(rt)
    each = line(rt, "Main", 2)
    frames.apply(CallOutline("Pass", each, ("a", "b"), "item"), state, rt)
    first = state.stack[-1]
    assert first.frame_id == "root/3.1" and first.ctx.each == {"item": "a"}
    rt.commit_outputs(first, "pass.in_pass", {"value": 4}, {"tokens": 3})
    frames.apply(ReturnValue("A"), state, rt)
    assert frames.end(state, rt) is None
    second = state.stack[-1]
    assert second.frame_id == "root/3.2" and "pass.in_pass" not in second.ctx.outputs
    frames.apply(ReturnValue("B"), state, rt)
    decision = frames.end(state, rt)
    assert decision is not None and decision[0] == each and decision[1].is_ok
    root = state.stack[0].ctx
    assert root.outputs["passes"] == {"results": ["A", "B"], "failed": 0, "rejected": None}
    assert "pass.in_pass" not in root.outputs
    assert root.metrics == {"tokens": 3}
    assert rt.metrics == {"tokens": 3}


def test_unwinding_a_pass_fails_the_run_line_or_keeps_going(
    rt: EngineRuntime, monkeypatch: pytest.MonkeyPatch
) -> None:
    written: list[list[dict[str, Any]]] = []
    file = {"$file": "steps/0009-kept/files/rejected.jsonl", "root": "run"}

    def fake(line: Any, frame: Any, runtime: Any, records: list[dict[str, Any]]) -> Any:
        written.append(records)
        return file

    monkeypatch.setattr(frames, "write_rejected", fake)
    state = start(rt)
    each = line(rt, "Main", 2)
    frames.apply(CallOutline("Pass", each, ("a", "b"), "item"), state, rt)
    decision = frames.apply(Unwind(Failure("failed", "no")), state, rt)
    assert decision is not None
    assert decision[0] == each and decision[1].failure == Failure(
        "failed", "pass 1, item index 0: no"
    )
    assert len(state.stack) == 1 and state.stack[0].pending is None

    kept = start(rt)
    frames.apply(CallOutline("Keeper", line(rt, "Main", 3), ("a", "b"), "item"), kept, rt)
    assert frames.apply(Unwind(Failure("failed", "no")), kept, rt) is None
    frames.apply(ReturnValue("B"), kept, rt)
    decision = frames.end(kept, rt)
    assert decision is not None and decision[1].is_ok
    outputs = kept.stack[0].ctx.outputs["kept"]
    assert outputs == {"results": [None, "B"], "failed": 1, "rejected": outputs["rejected"]}
    assert outputs["rejected"]["root"] == "run"
    assert outputs["rejected"]["$file"].endswith("/files/rejected.jsonl")
    # The record of the failed pass goes to a job that writes `rejected.jsonl`.
    assert outputs["rejected"] == file
    assert written == [[{"pass": 1, "item": 0, "reason": "failed", "message": "no", "step": None}]]


def test_nested_each_sees_both_items_and_empty_lists_commit_at_once(rt: EngineRuntime) -> None:
    state = start(rt)
    each = line(rt, "Main", 2)
    frames.apply(CallOutline("Pass", each, ("a",), "outer"), state, rt)
    frames.apply(CallOutline("Pass", each, ("x",), "inner"), state, rt)
    assert state.stack[-1].frame_id == "root/3.1/3.1"
    assert state.stack[-1].ctx.each == {"outer": "a", "inner": "x"}

    empty = start(rt)
    decision = frames.apply(CallOutline("Pass", each, (), "item"), empty, rt)
    assert decision is not None and decision[1].result == Result(
        0, outputs={"results": [], "failed": 0, "rejected": None}
    )


def test_handler_and_end(rt: EngineRuntime) -> None:
    state = start(rt)
    frames.apply(Call("Called", line(rt, "Main", 1)), state, rt)
    frames.apply(Handler("Report", Failure("error", "boom"), "work"), state, rt)
    assert [f.scenario for f in state.stack] == ["Report"] and state.failed and state.in_handler
    assert state.stack[0].ctx.failure == {"step": "work", "reason": "error", "message": "boom"}
    frames.apply(End(True, Failure("error", "boom")), state, rt)
    assert not state.stack and state.failure == Failure("error", "boom")
