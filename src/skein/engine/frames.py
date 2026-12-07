"""The frame stack and its actions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

from skein.model.context import RunContext
from skein.model.plan import BoundLine, Plan
from skein.model.result import Failure


@dataclass
class Frame:
    """One activation of a scenario: its lines, its position and its context."""

    scenario: str
    index: int
    ctx: RunContext
    frame_id: str
    lines: tuple[BoundLine, ...] = ()

    def next_line(self) -> BoundLine | None:
        """The line at the current position. Applying an action moves the position."""
        return self.lines[self.index] if self.index < len(self.lines) else None


@dataclass
class RunState:
    stack: list[Frame]
    root: RunContext
    failed: bool = False
    counters: dict[str, int] = field(default_factory=dict)
    is_new: bool = True
    failure: Failure | None = None
    started: str = field(default_factory=lambda: datetime.now(UTC).isoformat())


@dataclass(frozen=True)
class Next:
    """Continue with the line after the current one."""


@dataclass(frozen=True)
class EndRun:
    """Drop every frame and end the run."""

    failure: Failure | None = None


Action = Next | EndRun


def scenario_lines(plan: Plan) -> dict[str, tuple[BoundLine, ...]]:
    # The planner binds the scenarios' lines in written order, then the Background lines.
    found: dict[str, tuple[BoundLine, ...]] = {}
    position = 0
    for scenario in plan.feature.scenarios:
        found[scenario.name] = plan.lines[position : position + len(scenario.lines)]
        position += len(scenario.lines)
    return found


def enter(plan: Plan, scenario: str, ctx: RunContext, frame_id: str) -> Frame:
    return Frame(scenario, 0, ctx, frame_id, scenario_lines(plan)[scenario])


def end(state: RunState) -> None:
    frame = state.stack.pop()
    if not state.stack:
        state.root = frame.ctx


def apply(action: Action, state: RunState) -> None:
    if isinstance(action, Next):
        state.stack[-1].index += 1
        return
    if action.failure is not None:
        state.failed = True
        state.failure = action.failure
    if state.stack:
        state.root = state.stack[0].ctx
    state.stack.clear()
