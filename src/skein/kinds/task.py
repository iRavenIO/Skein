"""The task kind: GIVEN, WHEN and THEN lines."""

from skein.kinds.attempts import (
    attempts,
    effective_retry,
    hooks,
    succeeded,
)
from skein.kinds.base import BaseKind, failed
from skein.model.events import STEP_AFTER, STEP_BEFORE
from skein.model.plan import BoundLine
from skein.model.protocols import FrameView, Runtime
from skein.model.result import Failure, Outcome
from skein.model.work import Work


class TaskKind(BaseKind):
    name = "task"
    keywords = ("GIVEN", "WHEN", "THEN")

    def work(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Work[Outcome]:
        if not rt.emit(STEP_BEFORE, step=line.ref_name, line=line, at=frame):
            return Outcome.failed(Failure("vetoed", rt.veto_message))
        rt.begin_line(line, frame)
        step = rt.definition(line)
        skipped = rt.dry_capabilities(line)
        if skipped:
            result = rt.skip_dry(line, skipped)
            rt.commit(frame, line, result)
            rt.emit(STEP_AFTER, step=line.ref_name, ok=True, line=line, at=frame)
            return Outcome.ok(result)
        result, job = yield from attempts(
            line, rt.build_job(line, frame), effective_retry(line, step), rt
        )
        result = yield from hooks(line, job, result, rt)
        capped = rt.cap_failure(frame, line, result) if succeeded(result, step) else None
        if capped is None and succeeded(result, step):
            rt.commit(frame, line, result)
            rt.emit(STEP_AFTER, step=line.ref_name, ok=True, line=line, at=frame)
            return Outcome.ok(result)
        failure = capped or Failure.of(result, job.attempt)
        return failed(line, frame, failure, rt)
