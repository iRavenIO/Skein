"""The event bus, gates and async watchers."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from skein.model.context import RunContext
from skein.model.definitions import StepDef
from skein.model.events import RUN_RESUMED, RUN_STARTED, STEP_BEFORE
from skein.model.job import StepJob
from skein.model.plan import BoundLine
from skein.model.protocols import Executor, FrameView, Handle
from skein.model.result import Failure, Outcome
from skein.storage.journal import JournalError

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime

DEFAULT_ONLY = ("Then", "Wait")  # step keywords; a task keyword stands for GIVEN, WHEN and THEN
TASK_KEYWORDS = ("Given", "When", "Then")
OBSERVED = (*TASK_KEYWORDS, "Otherwise")  # what a task keyword stands for


@dataclass
class RootView:
    """A frame view for events that belong to no line, such as `run.started`."""

    ctx: RunContext
    frame_id: str = "root"
    activation: str = "root"
    scenario: str = ""


@dataclass
class Watcher:
    line: BoundLine
    step: StepDef

    @property
    def name(self) -> str:
        return self.line.ref_name or self.step.name


@dataclass
class Running:
    """An async watcher job that was submitted and not waited for yet."""

    watcher: str
    event: str
    executor: Executor
    handle: Handle
    job: StepJob


@dataclass
class Bus:
    rt: EngineRuntime
    watchers: list[Watcher] = field(default_factory=list)
    running: list[Running] = field(default_factory=list)
    event: dict[str, Any] | None = None  # the event a watcher job is built for
    veto: str = ""
    started: bool = False
    busy: bool = False

    def subscribe(self, watch_line: BoundLine) -> None:
        self.watchers.append(Watcher(watch_line, self.rt.definition(watch_line)))

    def emit(self, event: str, **data: Any) -> bool:
        """Run the watchers of one event. False when a gate said no."""
        line: BoundLine | None = data.pop("line", None)
        frame: FrameView | None = data.pop("at", None)
        if self.busy:  # watchers do not trigger watchers
            return True
        if event in (RUN_STARTED, RUN_RESUMED) and not self.started:
            self.started = True
            background = self.rt.plan.feature.background.watch_lines
            for bound in self.rt.plan.lines:
                if bound.line in background:
                    self.subscribe(bound)
        if frame is None:
            frame = (
                self.rt.line.current[1]
                if self.rt.line.current
                else RootView(RunContext(self.rt.layout.run_id))
            )
        self.veto = ""
        self.busy = True
        try:
            for watcher in self.watchers:
                if event not in watcher.step.events:
                    continue
                if line is not None and line.line.keyword.title() not in _only(watcher.step.only):
                    continue
                self.event = {"name": event, **data}
                outcome = self._execute(watcher, event, frame)
                if event == STEP_BEFORE and watcher.step.blocking and not outcome.is_ok:
                    failure = outcome.failure
                    message = failure.message if failure else ""
                    self.veto = f"{watcher.name}: {message}".rstrip(": ")
                    return False
            return True
        finally:
            self.event = None
            self.busy = False

    def _execute(self, watcher: Watcher, event: str, frame: FrameView) -> Outcome:
        """Run one watcher. An error while building or submitting its job is logged and
        journaled; a gate that fails this way gives no answer, so it vetoes."""
        try:
            return self.rt.kind(watcher.line).execute(watcher.line, frame, self.rt)
        except JournalError:
            raise
        except Exception as error:
            message = f"{type(error).__name__}: {error}"
            self.rt.log(
                f"watcher {watcher.name} on {event} could not run: {message}", logging.WARNING
            )
            self.rt.journal.append(
                "watcher.failed", watcher=watcher.name, event=event, reason="error", message=message
            )
            return Outcome.failed(Failure("error", message))

    def submit(self, job: StepJob) -> None:
        ready = self.rt.wait_for_services(job)
        if not isinstance(ready, StepJob):
            return  # recorded; an async watcher changes nothing
        job = ready
        executor, handle = self.rt.submit_job(job)
        watcher = self.rt.steps[job.step].name
        event = (self.event or {}).get("name", "")
        self.running.append(Running(watcher, event, executor, handle, job))

    def wait_async(self) -> None:
        """Wait for every async watcher up to its timeout. Results are logged only."""
        running, self.running = self.running, []
        for item in running:
            result = self.rt.wait_for(item.executor, item.handle)
            if result.reason == "timeout":
                self.rt.journal.sync()
                item.executor.cancel(item.handle)
                self.rt.log(
                    f"async watcher {item.watcher} on {item.event} was killed after "
                    f"{item.job.timeout_s:g} s",
                    logging.WARNING,
                )
            elif result.code != 0:
                self.rt.log(
                    f"async watcher {item.watcher} on {item.event} failed: "
                    f"{result.reason or 'failed'}: {result.message or ''}".rstrip(": "),
                    logging.WARNING,
                )
            else:
                self.rt.log(f"async watcher {item.watcher} on {item.event}: ok", logging.INFO)
            self.rt.finish_job(item.executor, item.handle, item.job, result)


def _only(only: tuple[str, ...]) -> frozenset[str]:
    """The keywords a watcher observes: a task keyword stands for all three, and for a step that
    runs under `OTHERWISE`."""
    found: set[str] = set()
    for keyword in only or DEFAULT_ONLY:
        found.update(OBSERVED if keyword in TASK_KEYWORDS else (keyword,))
    return frozenset(found)
