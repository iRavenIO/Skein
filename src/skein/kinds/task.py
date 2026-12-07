"""The task kind: Then lines."""

from skein.kinds.base import BaseKind
from skein.model.plan import BoundLine
from skein.model.protocols import FrameView, Runtime
from skein.model.result import Failure, Outcome


class TaskKind(BaseKind):
    name = "task"
    keywords = ("Then",)

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        rt.begin_line(line, frame)
        job = rt.build_job(line, frame)
        result = rt.run_job(job)
        if result.code == 0 or result.code in rt.definition(line).codes:
            rt.commit(frame, line, result)
            return Outcome.ok(result)
        return Outcome.failed(
            Failure(
                result.reason or "failed",
                result.message or "",
                result.code,
                job.attempt,
            )
        )
