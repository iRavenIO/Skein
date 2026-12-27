"""Shared parts of the kinds."""

from skein.model.definitions import CapabilityDef, StepDef
from skein.model.events import STEP_AFTER, STEP_FAILED
from skein.model.feature import Line
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, Kind, PlanView, Runtime
from skein.model.result import Failure, Outcome
from skein.model.work import PauseUntil, RunJob, Sleep, T, Work


def drive(work: Work[T], rt: Runtime) -> T:
    """Do the work from start to end, each request at once: for a line that nothing runs
    beside, such as a watcher."""
    answer: object = None
    while True:
        try:
            request = work.send(answer)
        except StopIteration as done:
            result: T = done.value
            return result
        if isinstance(request, RunJob):
            answer = rt.run_job(request.job)
        elif isinstance(request, Sleep):
            answer = rt.sleep(request.seconds)  # type: ignore[func-returns-value]
        else:
            assert isinstance(request, PauseUntil), "the engine alone waits for branches"
            answer = rt.pause(request.until)


def work_of(kind: Kind, line: BoundLine, frame: FrameView, rt: Runtime) -> Work[Outcome]:
    """The line as a generator. A kind that has only its own `execute` runs from start to
    end: no other branch goes on meanwhile."""
    if getattr(type(kind), "execute", None) is BaseKind.execute:
        return (yield from kind.work(line, frame, rt))
    return kind.execute(line, frame, rt)


def failed(line: BoundLine, frame: FrameView, failure: Failure, rt: Runtime) -> Outcome:
    """The line has failed for good. With an `OTHERWISE` it has not ended yet: the engine says
    how it ended after that."""
    rt.emit(STEP_FAILED, step=line.ref_name, reason=failure.reason, line=line, at=frame)
    if line.otherwise is None:
        rt.emit(STEP_AFTER, step=line.ref_name, ok=False, line=line, at=frame)
    return Outcome.failed(failure)


class BaseKind:
    name = ""
    keywords: tuple[str, ...] = ()

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        if self.name != "watch" and line in plan.feature.background.watch_lines:
            return [
                Problem(
                    "K001",
                    "only WATCH lines may appear in Background",
                    line.location,
                    "Move this line into a scenario.",
                )
            ]
        return []

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        return drive(self.work(line, frame, rt), rt)

    def work(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Work[Outcome]:
        """The line as the engine runs it: a generator of requests (`skein.model.work`)."""
        raise NotImplementedError(f"the {self.name} kind cannot execute yet")


def capabilities(line: Line, definition: StepDef | None, plan: PlanView) -> list[CapabilityDef]:
    found = []
    if definition is not None:
        for driver, names in definition.drivers.items():
            binding = line.sublines.with_drivers.get(driver, driver)
            contract = plan.contracts.get(binding)
            if contract is not None:
                for name in names:
                    cap = contract.capability(name)
                    if cap is not None:
                        found.append(cap)
    return found
