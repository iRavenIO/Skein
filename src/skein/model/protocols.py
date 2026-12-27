"""The Kind, Executor, Runtime and OutlineSource protocols."""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol

from skein.model.context import RunContext
from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import Feature, Line, Per
from skein.model.job import RunInfo, StepJob
from skein.model.plan import Binding, BoundLine, Problem
from skein.model.result import Failure, Outcome, Result, WaitState
from skein.model.work import Work


class FrameView(Protocol):
    """What a kind may see of the frame a line runs in."""

    @property
    def frame_id(self) -> str: ...

    @property
    def activation(self) -> str: ...

    @property
    def scenario(self) -> str: ...

    @property
    def ctx(self) -> RunContext: ...

    @ctx.setter
    def ctx(self, value: RunContext) -> None: ...


class PlanView(Protocol):
    """What a kind may see of the plan at plan time."""

    @property
    def feature(self) -> Feature: ...

    @property
    def contracts(self) -> Mapping[str, DriverDef]: ...  # driver name -> bound contract


class OutlineSource(Protocol):
    """What a `PER` line iterates over: a list, the slices of a `Rows` value or the chunks
    of a file (docs/19). It holds small values only and computes each pass's item."""

    kind: str  # list, rows or bytes

    def count(self) -> int: ...
    def item(self, k: int) -> Any: ...
    def index_of(self, k: int) -> int:
        """The index in the whole source of the item of pass `k` (they differ when sampled)."""
        ...

    def to_record(self) -> dict[str, Any]:
        """The fields of the line's first `call` record, from which resume rebuilds it."""
        ...


class Runtime(Protocol):
    """The engine as a kind sees it."""

    dry_run: bool

    @property
    def veto_message(self) -> str: ...

    def definition(self, line: BoundLine) -> StepDef: ...
    def begin_line(self, line: BoundLine, frame: FrameView) -> None: ...
    def build_job(
        self,
        line: BoundLine,
        frame: FrameView,
        phase: str = "run",
        attempt: int = 1,
        error: dict[str, Any] | None = None,
        fresh: bool = False,
    ) -> StepJob:
        """`fresh`: the job gets an execution number of its own (the built-in jobs of a `RUN`
        line, which has more than one)."""
        ...

    def run_job(self, job: StepJob) -> Result: ...
    def resolve(self, binding: Binding, frame: FrameView) -> object: ...
    def commit(self, frame: FrameView, line: BoundLine, result: Result) -> None: ...
    def commit_outputs(
        self,
        frame: FrameView,
        ref: str | None,
        outputs: dict[str, Any],
        metrics: dict[str, float],
        count: bool = True,
    ) -> None:
        """Commit `outputs` under the key `ref`; `count` is false when the totals hold the
        metrics already."""
        ...

    def cap_failure(self, frame: FrameView, line: BoundLine, result: Result) -> Failure | None:
        """`loop_cap` when the route this result takes is used up; checked before a commit."""
        ...

    def emit(self, event: str, **data: Any) -> bool: ...
    def submit_async(self, job: StepJob) -> None: ...
    def pause(self, until: datetime) -> bool: ...
    def now(self) -> datetime: ...
    def wait_checked(self, state: WaitState) -> None: ...
    def resumed_wait(self) -> WaitState | None: ...
    def sleep(self, seconds: float) -> None: ...
    def add_metrics(self, metrics: dict[str, float]) -> None: ...
    def log(self, message: str) -> None: ...
    def dry_capabilities(self, line: BoundLine) -> list[str]: ...
    def skip_dry(self, line: BoundLine, capabilities: list[str]) -> Result: ...
    def outline_source(
        self, line: BoundLine, frame: FrameView, value: Any, per: Per
    ) -> OutlineSource:
        """The source of a `PER` line from its resolved value (a list, an indexed `Rows` or
        a file to cut into chunks); ValueError when the value is not a source or a file
        cannot be read with `stat`."""
        ...

    def committed(self, frame: FrameView, key: str | None) -> dict[str, Any] | None:
        """What a line that goes on after a resume had already committed, or None."""
        ...

    def outline(self, scenario: str) -> Per | None:
        """The `PER` line of the scenario when it is an outline."""
        ...


class Kind(Protocol):
    """When and how a line runs."""

    name: str
    keywords: tuple[str, ...]

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        """Plan time. Called by the planner."""
        ...

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        """Run time. The line from start to end, with nothing beside it. Never raises."""
        ...

    def work(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Work[Outcome]:
        """Run time. The line as the engine runs it, so that other branches can go on while a
        job of this line runs."""
        ...


class Handle(Protocol):
    """A submitted job, as its executor tracks it."""

    @property
    def job_id(self) -> str: ...

    @property
    def locator(self) -> str | None: ...


class Executor(Protocol):
    """Where a step job runs."""

    name: str
    offers: set[str]
    max_jobs: int | None  # how many jobs it runs at the same time; None: no limit of its own

    def prepare(self, run: RunInfo) -> None: ...
    def submit(self, job: StepJob) -> Handle: ...
    def wait(self, handle: Handle) -> Result: ...
    def wait_any(
        self, handles: Sequence[Handle], timeout_s: float | None = None
    ) -> tuple[Handle, Result] | None: ...
    def logs(self, handle: Handle) -> Iterator[str]: ...
    def cancel(self, handle: Handle) -> None: ...
    def find(self, job_id: str) -> Handle | None: ...

    def check_secrets(self, names: Sequence[str]) -> list[str]:
        """Those of these variables that are not defined where the jobs run."""
        ...

    def address(self, handle: Handle, port: int) -> str | None:
        """Where other jobs reach this port of a job, as `host:port`; None when they cannot."""
        ...
