"""`OTHERWISE`: what is done instead of a line that has failed for good (docs/03 · `OTHERWISE`).

It stands at three levels, and they are asked from the inside out: under the line itself, at the
end of the called scenario in which the line stands, and under the `RUN` line that called it.

The step has an execution number of its own, beside that of the line, so its folder and its jobs
are apart from those of the line. The journal has a record when it starts and one when it ends."""

from __future__ import annotations

import dataclasses
import logging
import traceback
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from skein.builtin.otherwise import DONE_AGAIN_ID
from skein.engine.frames import ReturnValue, Settle, Unwind
from skein.kinds.attempts import attempts, effective_retry, hooks, succeeded
from skein.kinds.scenario import finish_call, held
from skein.model.binding import Literal
from skein.model.events import STEP_AFTER, STEP_BEFORE, STEP_FAILED
from skein.model.feature import OnceMark, Run, SubLines
from skein.model.plan import UNNAMED, BoundLine
from skein.model.result import Failure, LineFailure, Outcome, Result
from skein.model.serialize import from_json, to_json
from skein.model.work import Work
from skein.storage import settled
from skein.storage.journal import JournalError
from skein.storage.once import RECORD_ONCE_ID
from skein.storage.settled import LINE, RUN_LINE, SCENARIO

if TYPE_CHECKING:
    from skein.engine.branches import Branch
    from skein.engine.frames import Decision, Frame
    from skein.engine.runtime import EngineRuntime

STARTED = "otherwise.started"
FINISHED = "otherwise.finished"


@dataclass(frozen=True)
class Saved:
    """What the journal says of a line that failed before the engine stopped."""

    failure: Failure  # of the line
    number: int | None = None  # the execution of the step, when it started
    status: str | None = None  # how it ended: passed, skipped or failed
    level: str = LINE
    line: int = 0  # of a level above the line: the line that failed, and its execution
    execution: int = 0

    @classmethod
    def of(cls, record: dict[str, Any], before: Saved | None) -> Saved:
        """From a record that has the failure of the line. `before` is what was known."""
        level = record.get("level", LINE)
        if before is not None and before.level != level:
            before = None  # that one did not help
        number = record.get("number", before.number if before is not None else None)
        failure = from_json(Failure, record["failure"])
        status = record.get("status")
        return cls(failure, number, status, level, record["line"], record["execution"])


def raised(error: Exception, line: BoundLine, rt: EngineRuntime) -> Outcome:
    rt.log(f"line {line.line.location.line} raised:\n{traceback.format_exc()}")
    return Outcome.failed(Failure("error", f"{type(error).__name__}: {error}"))


def work(first: Work[Outcome], line: BoundLine, frame: Frame, rt: EngineRuntime) -> Work[Outcome]:
    """The work of a line with an `OTHERWISE`: `first`, that of its kind, then the step when it
    failed."""
    state = rt.line
    saved, state.saved = state.saved, None
    if saved is None:
        resumed, before = state.resumed is not None, state.execution
        try:
            outcome = yield from first
        except JournalError:
            raise
        except Exception as error:
            outcome = raised(error, line, rt)
        if not outcome.is_failed:
            return outcome
        saved = Saved(_named(outcome.failure, line))
        if not resumed and state.execution == before:
            # A gate said no, so the line has no record yet. A resume must not run it.
            rt.begin_line(line, frame, saved.failure)
        state.replaying = False
    else:
        rt.begin_line(line, frame)
        if saved.number is None and saved.status is None:
            state.replaying = False  # its gate was not asked yet, or gave no answer
    result = None
    assert line.otherwise is not None
    if saved.status != "failed":
        result = yield from _instead(line, line.otherwise, frame, saved, rt)
    # Also after a resume, when the step had failed: its last job may not have run.
    yield from _keep_record(line, line.otherwise, frame, saved, result, rt)
    ok = result is not None
    rt.emit(STEP_AFTER, step=line.ref_name, ok=ok, line=line, at=frame)
    return Outcome.ok(result) if result is not None else Outcome.failed(saved.failure)


def takes(branch: Branch, decision: Decision) -> bool:
    """Whether a `RUN` line has failed and its `OTHERWISE` has not run yet. The line that starts a
    parallel scenario is asked on the branch of that scenario only."""
    line, outcome, frame = decision
    return (
        outcome.is_failed
        and line.otherwise is not None
        and isinstance(line.line.control, Run)
        and not branch.tried
        and not any(fork.line is line for fork in frame.forks)
    )


def start_run_line(branch: Branch, decision: Decision, rt: EngineRuntime) -> None:
    """Make the `OTHERWISE` of a failed `RUN` line the work of the branch."""
    line, outcome, frame = decision
    failure = _named(outcome.failure, line)
    saved = Saved(failure, level=RUN_LINE, execution=frame.run_execution)
    start_level(branch, line, frame, saved, rt)


def start_scenario(branch: Branch, action: Settle, rt: EngineRuntime) -> None:
    """Make the `OTHERWISE` of a scenario the work of the branch, once for a call. The failures of
    the parallel scenarios that the call started are part of what it takes."""
    frame = branch.stack[-1]
    if isinstance(action.line.line.control, Run):
        execution = frame.run_execution
    elif branch.line.begun:
        execution = branch.line.execution
    else:  # a gate refused the line, so it has no number of its own yet
        execution = rt.next_execution()
    saved = Saved(action.failure, level=SCENARIO, execution=execution)
    start_level(branch, action.line, frame, saved, rt)


def start_level(
    branch: Branch, line: BoundLine, frame: Frame, saved: Saved, rt: EngineRuntime
) -> None:
    """Also after a resume, with what the journal says of it."""
    branch.at, branch.level, branch.failure = (line, frame), saved.level, saved.failure
    if saved.level == SCENARIO:
        frame.tried = True
        for fork in frame.forks:
            fork.reported = True
    branch.work = _level_work(line, frame, saved, rt)


def _level_work(line: BoundLine, frame: Frame, saved: Saved, rt: EngineRuntime) -> Work[Outcome]:
    state = rt.line
    state.saved, state.resumed = None, None
    state.execution, state.current = saved.execution, (line, frame)
    if saved.number is None and saved.status is None:
        state.replaying = False
    instead = line.otherwise if saved.level == RUN_LINE else frame.otherwise
    assert instead is not None
    result = None
    if saved.status != "failed":
        result = yield from _instead(line, instead, frame, saved, rt)
    if result is None:
        return Outcome.failed(saved.failure)
    if saved.level == SCENARIO and frame.closing:
        yield from _keep_call(line, instead, frame, saved, result, rt)
    return Outcome.ok(result)


def _keep_call(
    line: BoundLine,
    instead: BoundLine,
    frame: Frame,
    saved: Saved,
    result: Result,
    rt: EngineRuntime,
) -> Work[None]:
    """A call with `ONCE` under its title is settled: its record is `done`, with what the step
    gave. A call that did not begin, because its record says that the answer was lost, has the
    key in the line that asked for it."""
    given = _returned(result, instead)
    outputs = given.value if given.named else {"value": given.value}
    outputs = {} if given.nothing else outputs
    if isinstance(line.line.control, OnceMark):
        if saved.failure.lost:
            hold = {"named": given.named, "skipped": False}
            yield from _record(line, frame, "settle", hold, outputs, rt)
        return
    try:
        yield from finish_call(frame.closing[0], frame, rt, outputs, given.named, fresh=True)
    except JournalError:
        raise
    except Exception as error:  # the call is settled: only its record is not written
        rt.log(f"the record of ONCE could not be written: {error}")


def _keep_record(
    line: BoundLine,
    instead: BoundLine,
    frame: Frame,
    saved: Saved,
    result: Result | None,
    rt: EngineRuntime,
) -> Work[None]:
    """What becomes of the record of a line with `ONCE` (docs/20 · A lost answer). The flow goes on
    with the outputs of the step, so the thing is done with these. A skip and a failure say
    something about the record only when the answer was lost: else the line removed it, or it is
    of another run. The worker leaves a record that is neither lost nor of this line."""
    lost = saved.failure.lost
    if line.once is None or rt.dry_run:
        return
    skipped = result is not None and result.skipped
    # Which jobs are of this line: it knows that they have ended.
    owner = f"{rt.layout.run_id}/{rt.line.execution}/"
    hold = {"named": False, "skipped": skipped, "line": owner}
    if result is not None and (lost or not result.skipped):
        yield from _record(line, frame, "settle", hold, result.outputs, rt)
    elif result is None and lost:
        action = "free" if instead.step_id == DONE_AGAIN_ID else "lose"
        yield from _record(line, frame, action, hold, {}, rt)


def _record(
    line: BoundLine,
    frame: Frame,
    action: str,
    hold: dict[str, Any],
    outputs: dict[str, Any],
    rt: EngineRuntime,
) -> Work[None]:
    """One job on the record. The line has ended as it has, so a record that cannot be written
    fails nothing; it stays as it was."""
    found = rt.once_of(line, frame)
    if found is None:
        return
    key, inputs = found
    copy = dataclasses.replace(
        line,
        line=dataclasses.replace(line.line, sublines=SubLines()),
        step_id=RECORD_ONCE_ID,
        params={
            "action": Literal(action),
            "hold": Literal(hold),
            "outputs": Literal(outputs),
        },
        safe=True,
        drivers={},
        once=None,
    )
    try:
        base = rt.build_job(copy, frame, fresh=True)
        base = dataclasses.replace(
            base,
            options={**base.options, "once": key},
            inputs=list(dict.fromkeys([*base.inputs, *inputs])),
        )
        retry = effective_retry(copy, rt.definition(copy))
        result, _ = yield from attempts(copy, base, retry, rt)
    except JournalError:
        raise
    except Exception as error:
        result = Result(1, message=f"{type(error).__name__}: {error}")
    if result.code != 0:
        rt.log(f"the record of ONCE could not be written: {result.message}")
    elif result.message:
        rt.log(result.message, logging.WARNING)


def end_scenario(outcome: Outcome, frame: Frame, failure: Failure) -> ReturnValue | Unwind:
    """How the call ends after the `OTHERWISE` of its scenario."""
    assert frame.otherwise is not None
    if outcome.is_failed or outcome.result is None:
        return Unwind(failure)
    return _returned(outcome.result, frame.otherwise)


def _returned(result: Result, instead: BoundLine) -> ReturnValue:
    """The outputs in the place of what `RETURN` gives. A line that was skipped gives nothing."""
    names, outputs = instead.returns, result.outputs
    if result.skipped or not names:
        return ReturnValue(None, settled=True, nothing=True)
    if names == (UNNAMED,):
        return ReturnValue(next(iter(outputs.values()), None), settled=True)
    return ReturnValue({name: outputs.get(name) for name in names}, named=True, settled=True)


def _named(failure: Failure | None, line: BoundLine) -> Failure:
    failure = failure or Failure("error", "the line failed without a reason")
    return dataclasses.replace(failure, step=failure.step or _name(line))


def _name(line: BoundLine) -> str:
    return line.ref_name or line.line.text


def _instead(
    line: BoundLine, instead: BoundLine, frame: Frame, saved: Saved, rt: EngineRuntime
) -> Work[Result | None]:
    """Run the step. Under a line, its outputs are committed under the name of the line. None when
    it did not help."""
    state = rt.line
    own, failure = state.execution, saved.failure
    about: dict[str, Any] = {
        "frame": frame.frame_id,
        "line": line.line.location.line,
        "execution": own,
        "level": saved.level,  # what took the failure: a line, a scenario or a RUN line
        "otherwise": instead.line.location.line,
        "step": _name(instead),
        "failure": to_json(failure),
    }
    # A step that starts now has no number yet; one that a resume goes on with has.
    number = saved.number
    result: Result | None = None
    try:
        if not rt.emit(STEP_BEFORE, step=instead.ref_name, line=instead, at=frame):
            outcome = Outcome.failed(Failure("vetoed", rt.veto_message))
        else:
            if number is None:
                number = rt.next_execution()
                rt.journal.append(STARTED, **about, number=number)
                what = frame.scenario if saved.level == SCENARIO else _name(line)
                rt.progress.say(
                    f"{what}: failed, {_name(instead)} runs instead",
                    f"failed, so this is done instead: {instead.line.text}",
                )
            state.failure = failure.details()
            key = _key(line, frame, saved.level, rt)
            state.execution, state.current = number, (instead, frame)
            outcome = yield from _step(instead, frame, _fact(failure), key, rt)
            if outcome.is_ok:
                assert outcome.result is not None
                result = outcome.result
                state.execution, state.current = own, (line, frame)
                # The routes of a RUN line act on its failure only, so none can be used up.
                capped = rt.cap_failure(frame, line, result) if saved.level == LINE else None
                if capped is not None:
                    outcome, result = Outcome.failed(capped), None
                elif saved.level != SCENARIO:
                    rt.commit(frame, line, result)
                if result is not None and saved.level != SCENARIO:
                    rt.progress.settled(line, frame)
    except JournalError:
        raise
    except Exception as error:
        outcome, result = raised(error, instead, rt), None
    finally:
        state.execution, state.current = own, (line, frame)
        state.failure = None
    status = "failed" if result is None else "skipped" if result.skipped else "passed"
    if saved.status is None:
        about.update(number=number, status=status)
        if result is not None and result.skipped:
            about["reason"] = result.message
        if outcome.failure is not None:
            about["why"] = to_json(outcome.failure)
        if saved.level == SCENARIO and result is not None and result.metrics:
            about["metrics"] = result.metrics  # nothing is committed that could hold them
            rt.add_metrics(result.metrics)
            frame.count(result.metrics)
        rt.journal.append(FINISHED, **about)
        if rt.state is not None:
            settled.add(rt.state.settled, about, rt.plan.feature.location.file)
    if outcome.failure is not None:
        why = outcome.failure
        rt.log(
            f"line {instead.line.location.line}: the OTHERWISE of line {about['line']} failed too: "
            f"{why.reason}: {why.message}",
            logging.WARNING,
        )
        rt.emit(STEP_FAILED, step=instead.ref_name, reason=why.reason, line=instead, at=frame)
    rt.emit(STEP_AFTER, step=instead.ref_name, ok=result is not None, line=instead, at=frame)
    return result


def _fact(failure: Failure) -> dict[str, Any]:
    """`failure` of the job, which is `ctx.failure`."""
    return dataclasses.asdict(
        LineFailure(
            failure.step or "",
            failure.reason,
            failure.message,
            failure.lost,
            failure.attempt or 0,
        )
    )


def _key(
    line: BoundLine, frame: Frame, level: str, rt: EngineRuntime
) -> tuple[dict[str, Any], list[str]] | None:
    """The key by which the step may look the thing up: of the line, or of the call."""
    if level == LINE or isinstance(line.line.control, OnceMark):
        return rt.once_of(line, frame)
    hold = frame.ctx.outputs.get(held(frame)) if level == SCENARIO else None
    return ({"key": hold["key"], "hash": hold["hash"]}, []) if hold else None


def _step(
    instead: BoundLine,
    frame: Frame,
    failure: dict[str, Any],
    key: tuple[dict[str, Any], list[str]] | None,
    rt: EngineRuntime,
) -> Work[Outcome]:
    """Its attempts and its hooks, as those of any step. Only code 0 helps. `key` is that of a
    line with `ONCE`: the step may look the thing up by it."""
    skipped = rt.dry_capabilities(instead)
    if skipped:
        return Outcome.ok(rt.skip_dry(instead, skipped))
    step = rt.definition(instead)
    base = dataclasses.replace(rt.build_job(instead, frame), failure=failure)
    if key is not None:
        base = dataclasses.replace(
            base,
            options={**base.options, "once": {**key[0], "look": True}},
            inputs=list(dict.fromkeys([*base.inputs, *key[1]])),
        )
    result, job = yield from attempts(instead, base, effective_retry(instead, step), rt)
    result = yield from hooks(instead, job, result, rt)
    if result.code == 0:
        return Outcome.ok(result)
    message = result.message or ""
    if succeeded(result, step):
        message = f"it gave the code {result.code} ({step.codes[result.code]}), not 0"
    return Outcome.failed(Failure.of(result, job.attempt, message))
