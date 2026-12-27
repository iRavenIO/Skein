"""The start kind: START lines."""

from skein.kinds.attempts import reason_of
from skein.kinds.base import BaseKind, capabilities
from skein.model.definitions import StepDef
from skein.model.feature import Line
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Failure, Outcome
from skein.model.work import RunJob, Work


class StartKind(BaseKind):
    name = "start"
    keywords = ("START",)

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        feature = plan.feature
        entry = feature.root or (feature.scenarios[0] if feature.scenarios else None)
        if entry is None or not entry.lines or line != entry.lines[0]:
            where = "root line" if feature.root else "line of the first scenario"
            problems.append(
                Problem(
                    "K002",
                    f"START must be the first {where}",
                    line.location,
                    "Move this START line to the flow entry.",
                )
            )
        for cap in capabilities(line, definition, plan):
            if not cap.read_only:
                problems.append(
                    Problem(
                        "K003",
                        f"START capability {cap.name} is not read-only",
                        line.location,
                        "Use only read-only capabilities in START.",
                    )
                )
        return problems

    def work(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Work[Outcome]:
        """One `run` job before the run starts. A skip is an ok outcome with a skipped result;
        the controller ends the run on it. Outputs of a match are committed."""
        rt.begin_line(line, frame)
        job = rt.build_job(line, frame)
        result = yield RunJob(job)
        if result.code != 0:
            return Outcome.failed(
                Failure(reason_of(result), result.message or "", result.code, job.attempt)
            )
        if not result.skipped:
            rt.commit(frame, line, result)
        return Outcome.ok(result)
