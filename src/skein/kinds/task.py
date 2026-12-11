"""The task kind: GIVEN, WHEN and THEN lines."""

from skein.kinds.attempts import (
    effective_retry,
    reason_of,
    run_hooks,
    run_with_retries,
    succeeded,
)
from skein.kinds.base import BaseKind
from skein.model.events import STEP_AFTER, STEP_BEFORE, STEP_FAILED
from skein.model.plan import BoundLine
from skein.model.protocols import FrameView, Runtime
from skein.model.result import Failure, Outcome


class TaskKind(BaseKind):
    name = "task"
    keywords = ("GIVEN", "WHEN", "THEN")

    def execute(self, line: BoundLine, frame: FrameView, rt: Runtime) -> Outcome:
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
        result, job = run_with_retries(
            line, rt.build_job(line, frame), effective_retry(line, step), rt
        )
        run_hooks(line, job, result, rt)
        capped = rt.cap_failure(frame, line, result) if succeeded(result, step) else None
        if capped is None and succeeded(result, step):
            rt.commit(frame, line, result)
            rt.emit(STEP_AFTER, step=line.ref_name, ok=True, line=line, at=frame)
            return Outcome.ok(result)
        failure = capped or Failure(
            reason_of(result), result.message or "", result.code, job.attempt
        )
        rt.emit(STEP_FAILED, step=line.ref_name, reason=failure.reason, line=line, at=frame)
        rt.emit(STEP_AFTER, step=line.ref_name, ok=False, line=line, at=frame)
        return Outcome.failed(failure)
