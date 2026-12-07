"""The task kind: Then lines."""

from skein.kinds.attempts import effective_retry, reason_of, run_with_retries, succeeded
from skein.kinds.base import BaseKind
from skein.model.plan import BoundLine
from skein.model.protocols import FrameView, Runtime
from skein.model.result import Failure, Outcome


class TaskKind(BaseKind):
    name = "task"
    keywords = ("Then",)

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
        rt.begin_line(line, frame)
        step = rt.definition(line)
        result, job = run_with_retries(
            line, rt.build_job(line, frame), effective_retry(line, step), rt
        )
        if succeeded(result, step):
            rt.commit(frame, line, result)
            return Outcome.ok(result)
        return Outcome.failed(
            Failure(reason_of(result), result.message or "", result.code, job.attempt)
        )
