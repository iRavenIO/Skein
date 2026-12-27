"""The branches of a run, and the pool of its running jobs (docs/03 · Branches).

A branch is a frame stack with the line it is in. The engine is one thread: it goes on with a
branch until that branch waits for a job, a time or another branch, then takes the next."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from skein.model.job import StepJob
from skein.model.plan import BoundLine
from skein.model.protocols import Executor, FrameView, Handle
from skein.model.result import Failure, Outcome, Result, WaitState
from skein.model.work import Work
from skein.storage.journal import MAIN

if TYPE_CHECKING:
    from skein.engine.frames import Action, Decision, Fork, Frame
    from skein.engine.otherwise import Saved
    from skein.model.work import Request

ROOT = MAIN
Status = Literal["ready", "running", "waiting", "done", "failed"]
# What a waiting branch waits for: a free slot, a service that is ready, a time (`check` is the
# next check of a WAIT line), the branches it started, or a resume, because the run pauses or stops.
WaitsFor = Literal["", "slot", "service", "time", "check", "branches", "pause", "stop"]


@dataclass
class LineState:
    """What the engine keeps about the line a branch is in."""

    current: tuple[BoundLine, FrameView] | None = None
    execution: int = 0  # the execution number of the line
    begun: bool = True  # False until the line has begun: a gate may refuse it before
    wait: WaitState | None = None  # the last state of a WAIT line
    resumed_wait: WaitState | None = None  # set by resume for the WAIT line to go on
    # Resume runs the interrupted line again; its journaled jobs give their results.
    replaying: bool = False
    replay: dict[str, Result] = field(default_factory=dict)
    replay_pending: dict[str, Any] | None = None
    replay_commit: bool = False
    resumed: int | None = None  # the execution number to go on with
    rerun_interrupted: bool = False
    # `rerun --from`: the old run id, for the line before the cut that is decided, not run.
    kept_from: str | None = None
    unresolved: str = ""  # a binding without settings, of a line whose jobs only give old results
    # The first decision is the line a stopped run paused after (docs/21).
    stop_skip: bool = False
    # Set by resume when the line had failed: its OTHERWISE goes on, not the line.
    saved: Saved | None = None
    failure: dict[str, Any] | None = None  # `{failure.…}`, while the OTHERWISE runs


@dataclass
class Branch:
    id: str
    stack: list[Frame]
    status: Status = "ready"
    waits_for: WaitsFor = ""
    path: list[str] = field(default_factory=list)  # the scenarios this branch entered
    # A pass of an outline: the branch whose RUN line started it, and which pass it is.
    parent: Branch | None = None
    number: int = 0
    fork: Fork | None = None  # the run of a parallel scenario that this branch is
    line: LineState = field(default_factory=LineState)
    # The line that runs: its generator, where it stands, and the answer to its last request.
    work: Work[Outcome] | None = None
    at: tuple[BoundLine, Frame] | None = None
    answer: Any = None
    error: Exception | None = None  # what its last request raised, when an OTHERWISE takes it
    job: StepJob | None = None  # a job that waits for its services, then for a free slot
    since: float = 0.0  # when it began to wait for them
    running: Running | None = None
    wake: float = 0.0  # when a branch that waits for a time goes on (`time.monotonic`)
    # A line still to decide on before the next line runs.
    decision: Decision | None = None
    # What waits until the parallel scenarios of the frame ended: a request of the line, or
    # the action that ends the frame.
    asked: Request | None = None
    held: Action | None = None
    # While the OTHERWISE of a RUN line or of a scenario is its work: which of the two.
    level: str = ""
    failure: Failure | None = None  # and what it takes
    tried: bool = False  # the decision is that of a RUN line whose OTHERWISE has run

    def wait_for(self, what: WaitsFor) -> None:
        self.status, self.waits_for = "waiting", what

    def go_on(self, answer: Any = None) -> None:
        self.status, self.waits_for, self.answer = "ready", "", answer

    @property
    def live(self) -> bool:
        return self.status not in ("done", "failed")


@dataclass
class Running:
    """A submitted job, with the branch whose line started it."""

    executor: Executor
    handle: Handle
    job: StepJob
    branch: Branch
    result: Result | None = None


class Pool:
    """The jobs that run now, at most `limit` at the same time."""

    def __init__(self, limit: int = 1) -> None:
        self.limit = limit
        self.running: list[Running] = []

    def free(self, executor: Executor) -> bool:
        """Whether one more job may start on this executor."""
        if len(self.running) >= self.limit:
            return False
        most = getattr(executor, "max_jobs", None)
        return most is None or sum(r.executor is executor for r in self.running) < most

    def wait(self, timeout_s: float | None = None) -> Running | None:
        """The first job that finishes, with its result; None after the timeout."""
        if len(self.running) == 1 and timeout_s is None:
            return self._finished(self.running[0], None)
        executors = list({id(r.executor): r.executor for r in self.running}.values())
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        while True:
            for executor in executors:
                left = None if deadline is None else max(deadline - time.monotonic(), 0)
                if len(executors) > 1:  # look at each in turn
                    left = 0.05 if left is None else min(left, 0.05)
                handles = [r.handle for r in self.running if r.executor is executor]
                found = executor.wait_any(handles, left)
                if found is not None:
                    item = next(r for r in self.running if r.handle is found[0])
                    return self._finished(item, found[1])
            if deadline is not None and time.monotonic() >= deadline:
                return None

    def _finished(self, item: Running, result: Result | None) -> Running:
        item.result = result if result is not None else item.executor.wait(item.handle)
        self.running.remove(item)
        return item
