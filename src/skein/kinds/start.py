"""The start kind: When lines."""

from skein.kinds.attempts import reason_of
from skein.kinds.base import BaseKind, capabilities
from skein.model.definitions import StepDef
from skein.model.feature import Line
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Failure, Outcome


class StartKind(BaseKind):
    name = "start"
    keywords = ("When",)

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        scenarios = plan.feature.scenarios
        if not scenarios or not scenarios[0].lines or line != scenarios[0].lines[0]:
            problems.append(
                Problem(
                    "K002",
                    "When must be the first line of the first scenario",
                    line.location,
                    "Move this When line to the feature entry.",
                )
            )
        for cap in capabilities(line, definition, plan):
            if not cap.read_only:
                problems.append(
                    Problem(
                        "K003",
                        f"When capability {cap.name} is not read-only",
                        line.location,
                        "Use only read-only capabilities in When.",
                    )
                )
        return problems

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        """One `run` job before the run starts. A skip is an ok outcome with a skipped result;
        the controller ends the run on it. Outputs of a match are committed."""
        rt.begin_line(line, frame)
        job = rt.build_job(line, frame)
        result = rt.run_job(job)
        if result.code != 0:
            return Outcome.failed(
                Failure(reason_of(result), result.message or "", result.code, job.attempt)
            )
        if not result.skipped:
            rt.commit(frame, line, result)
        return Outcome.ok(result)
