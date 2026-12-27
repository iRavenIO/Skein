"""The watch kind: Watch lines."""

import dataclasses

from skein.kinds.attempts import effective_retry, reason_of, run_with_retries
from skein.kinds.base import BaseKind
from skein.model.definitions import StepDef
from skein.model.events import EVENTS
from skein.model.feature import Line
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import FrameView, PlanView, Runtime
from skein.model.result import Failure, Outcome, Result


class WatchKind(BaseKind):
    name = "watch"
    keywords = ("WATCH",)

    def check(self, line: Line, definition: StepDef | None, plan: PlanView) -> list[Problem]:
        problems = super().check(line, definition, plan)
        if line not in plan.feature.background.watch_lines:
            problems.append(
                Problem(
                    "K006",
                    "Watch lines belong in Background",
                    line.location,
                    "Move this line into Background.",
                )
            )
        if definition is not None:
            if not definition.events or any(event not in EVENTS for event in definition.events):
                problems.append(
                    Problem(
                        "K007",
                        "Watch must declare known lifecycle events",
                        line.location,
                        f"Use events from: {', '.join(EVENTS)}.",
                    )
                )
            if definition.blocking and set(definition.events) != {"step.before"}:
                problems.append(
                    Problem(
                        "K008",
                        "a blocking Watch may only observe step.before",
                        line.location,
                        "Set events=['step.before'] or blocking=False.",
                    )
                )
        return problems

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        """One watcher job for the event being emitted. A gate is waited for and retried
        as a safe step; any other watcher is submitted and collected before the run ends."""
        step = rt.definition(line)
        if rt.dry_capabilities(line):
            return Outcome.ok(Result(0))
        job = rt.build_job(line, frame)
        if not step.blocking:
            rt.submit_async(job)
            return Outcome.ok(Result(0))
        retry = effective_retry(dataclasses.replace(line, safe=True), step)
        result, job = run_with_retries(line, job, retry, rt)
        if result.code == 0 and not result.pending:
            return Outcome.ok(result)
        return Outcome.failed(
            Failure(reason_of(result), result.message or "", result.code, job.attempt)
        )
