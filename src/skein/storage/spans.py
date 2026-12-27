"""The spans of a run, made from its journal and the `calls.jsonl` files (docs/17 · Tracing).

The work of a run is not told to a tracer while it happens: the records are there already, with
their ids. `SpanReader` takes the journal record by record and gives each span when it has ended,
so it can follow a run that goes on, and read one that is over."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from skein.model.feature import Run as RunControl
from skein.model.plan import BoundLine, Plan, every_line, executes
from skein.model.result import ERROR_LINES
from skein.model.serialize import from_json
from skein.model.spans import ERROR, OK, Span
from skein.storage.branches import BranchReader, BranchTime, branch_span
from skein.storage.journal import MAIN, Journal, branch_of
from skein.storage.settled import STATES
from skein.storage.store import DirectoryStore

CALLS = "calls.jsonl"
HOOKS = ("on_failure", "cleanup")
PREFIX = "skein."  # of the name of every attribute


def _id(trace_id: str, *parts: object) -> str:
    return hashlib.sha256("/".join([trace_id, *map(str, parts)]).encode()).hexdigest()[:16]


def line_span(trace_id: str, execution: int) -> str:
    """The span of an execution of a line, as `traceparent` in `job.json` has it."""
    return _id(trace_id, execution)


def _add(start: str, seconds: float) -> str:
    return (datetime.fromisoformat(start) + timedelta(seconds=seconds)).isoformat()


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat()


@dataclass(frozen=True)
class TracedRun:
    """What the spans need to know of a run beside its journal."""

    id: str
    trace_id: str
    started: str  # ISO 8601; the journal of a rerun has older records
    plan: Plan
    name: str = ""  # of the flow
    kept_until: int | None = None  # a rerun: the line whose first start ends the copied part

    @classmethod
    def of(cls, store: DirectoryStore) -> TracedRun:
        """From the files of a run that is over."""
        data = json.loads(store.read_bytes("run.json"))
        rerun = data.get("rerun_of") or {}
        return cls(
            store.root.name,
            data["trace_id"],
            data["started"],
            read_plan(store),
            Path(data.get("feature") or "").stem,
            rerun.get("from", {}).get("line"),
        )


def read_plan(store: DirectoryStore) -> Plan:
    return from_json(Plan, json.loads(store.read_bytes("plan.json")))


@dataclass
class _Attempt:
    started: str
    job: dict[str, Any]
    executor: str | None
    line: _Line | None


@dataclass
class _Line:
    """A line that runs."""

    execution: int
    frame: str
    line: int
    bound: BoundLine | None
    started: str
    ended: str
    run: bool  # a RUN line, which holds other lines
    outline: bool = False
    called: bool = False  # the scenario of a RUN line runs in the same branch now
    ok: bool | None = None  # of a RUN line, once it is known
    results: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # phase, result
    open: int = 0  # jobs that have not finished
    otherwise: str | None = None  # the last step that ran because this line failed
    failure: Mapping[str, Any] = field(default_factory=dict)  # then: why it failed
    insteads: list[_Line] = field(default_factory=list)  # each such step that started
    ended_as: str | None = None  # the state that an OTHERWISE gave
    over: bool = False  # it has no span of its own here: only what it holds is given

    @property
    def state(self) -> str:
        """The words of `skein show`."""
        if self.ended_as is not None:
            return self.ended_as
        if self.run:
            return "failed" if self.ok is False else "passed"
        if any(result.get("is_fallback") for _, result in self.results):
            return "fallback"
        tries = [result for phase, result in self.results if phase not in HOOKS]
        if not tries:
            return "not run"
        last = tries[-1]
        if last.get("code") == 1:
            return "failed"
        return next((name for name in ("cached", "once", "skipped") if last.get(name)), "passed")


class SpanReader:
    """Gives the spans that end with each record of the journal. The spans of the records up to
    the number `after` are not given: they were sent before. `read` gives the bytes of a file of
    the run."""

    def __init__(
        self,
        run: TracedRun,
        read: Callable[[str], bytes],
        mask: Callable[[str], str] | None = None,
        after: int = 0,
    ) -> None:
        self.run, self.read, self.mask, self.after = run, read, mask, after
        self.ended = False  # the journal has its last record
        self._bound = {line.line.location.line: line for line in every_line(run.plan.lines)}
        scenarios = run.plan.feature.scenarios
        self._outlines = {scenario.name for scenario in scenarios if scenario.outline}
        self._title_ends = {s.location.line for s in scenarios if s.once is not None}
        self._kept_until = run.kept_until
        self._branches = BranchReader()
        self._over: set[str] = set()  # the branches whose span was given
        self._lines: dict[str, list[_Line]] = {}  # by branch: the lines that run, outer first
        self._attempts: dict[str, _Attempt] = {}  # by job id
        self._found: list[Span] = []
        self._quiet = False

    def feed(self, record: Mapping[str, Any]) -> list[Span]:
        """The spans that end with this record, inner ones first."""
        self._found = []
        self._quiet = record["seq"] <= self.after or self._kept_until is not None
        kind, ts, branch = str(record["type"]), str(record["ts"]), branch_of(record)
        ended = self._branches.feed(record)
        self.ended = kind == "run.finished"
        if kind == "line.started":
            self._line(record, branch, ts)
        elif kind == "attempt.started":
            self._attempt(record, branch, ts)
        elif kind in ("attempt.finished", "hook.finished"):
            self._attempt_ended(record, branch, ts)
        elif kind in ("otherwise.started", "otherwise.finished"):
            self._otherwise(record, branch, ts)
        elif kind == "commit":
            self._committed(record, branch, ts)
        elif kind == "return":
            self._returned(record, branch, ts)
        elif kind == "call" and "caller" not in record:
            for line in self._lines.get(branch, [])[-1:]:
                line.called = line.run
        elif kind == "jump" and record.get("handler"):
            for line in self._lines.get(branch, ()):  # what was open did not end well
                line.ok = bool(line.ok) if line.run else line.ok
            self._close(branch, everything=True)
        elif kind == "run.paused":
            for name, lines in self._lines.items():
                if lines and not lines[-1].run and not lines[-1].open:
                    self._give_line(name, lines.pop())
        elif kind == "run.finished":
            self._run_ended(record, ts)
        if ended is not None and ended.id != MAIN:
            self._branch_ended(ended)
        return self._found

    def _span(
        self,
        kind: str,
        name: str,
        span_id: str,
        parent: str | None,
        times: tuple[str, str],
        ok: bool,
        **attributes: Any,
    ) -> None:
        if self._quiet:
            return
        start = max(times[0], self.run.started)
        given = {PREFIX + key: value for key, value in attributes.items() if value is not None}
        if self.mask is not None:
            name, given = self.mask(name), _masked(given, self.mask)
        status = OK if ok else ERROR
        end = max(start, times[1])
        self._found.append(
            Span(self.run.trace_id, span_id, parent, kind, name, start, end, status, given)
        )

    def _line(self, record: Mapping[str, Any], branch: str, ts: str) -> None:
        number, frame = int(record["line"]), str(record["frame"])
        self._close(branch)
        if number == self._kept_until:
            self._kept_until, self._quiet = None, record["seq"] <= self.after
        bound = self._bound.get(number)
        if bound is None and number in self._title_ends:
            return  # the end of a call with ONCE
        if bound is not None and not executes(self.run.plan, bound):
            return  # GO, RETURN and FAIL
        control = bound.line.control if bound is not None else None
        target = control.target if isinstance(control, RunControl) else None
        self._lines.setdefault(branch, []).append(
            _Line(
                int(record["execution"]),
                frame,
                number,
                bound,
                ts,
                ts,
                target is not None,
                target in self._outlines,
            )
        )

    def _otherwise(self, record: Mapping[str, Any], branch: str, ts: str) -> None:
        """A line has failed and its OTHERWISE starts, or that has ended."""
        number = int(record["execution"])
        lines = self._lines.setdefault(branch, [])
        line = next((x for x in lines if x.execution == number), None)
        if line is None:
            # A FAIL, GO or RETURN line, or the RUN line of a parallel scenario, whose branch has
            # ended: the step has no line that could hold it.
            at = int(record["line"])
            line = _Line(number, record["frame"], at, self._bound.get(at), ts, ts, False)
            line.over = True
            lines.append(line)
        line.otherwise, line.failure, line.ended = record["step"], record["failure"], ts
        step = next((x for x in line.insteads if x.execution == record["number"]), None)
        if step is None and record["number"] is not None:
            own = line.bound.otherwise if line.bound is not None else None
            bound = self._bound.get(record.get("otherwise", 0), own)
            at = bound.line.location.line if bound is not None else line.line
            step = _Line(int(record["number"]), line.frame, at, bound, ts, ts, False)
            line.insteads.append(step)
            if line.over:
                step.otherwise, step.failure = line.otherwise, line.failure
        if record["type"] == "otherwise.finished":
            line.ended_as = STATES[record["status"]]
            if step is not None:
                step.ended = ts
                if record["status"] == "failed":  # also with a code that is not 0
                    step.ended_as = "failed"

    def _close(self, branch: str, everything: bool = False) -> None:
        """End the line that the branch is done with; a RUN line stays open while the scenario it
        called runs, unless `everything` ends."""
        lines = self._lines.get(branch, [])
        while lines and (everything or not lines[-1].called):
            self._give_line(branch, lines.pop())

    def _give_line(self, branch: str, line: _Line, parent: str | None = None) -> None:
        """The span of a line. That of a step under its OTHERWISE is inside it."""
        inside = None if line.over else line_span(self.run.trace_id, line.execution)
        for tried in line.insteads:
            self._give_line(branch, tried, inside)
        if line.over:
            return
        bound = line.bound
        step = bound.step_id if bound is not None else None
        control = bound.line.control if bound is not None else None
        name = step.rsplit(":", 1)[-1] if step else "ONCE"
        if isinstance(control, RunControl):
            name = f"RUN {control.target}"
        last = line.failure or (line.results[-1][1] if line.results else {})
        failed = line.state == "failed"
        self._span(
            "line",
            name,
            line_span(self.run.trace_id, line.execution),
            parent or branch_span(self.run.trace_id, branch),
            (line.started, line.ended),
            not failed,
            line=line.line,
            text=f"{bound.line.written_keyword} {bound.line.text}" if bound is not None else None,
            key=bound.key if bound is not None else None,
            step_id=step,
            execution=line.execution,
            frame=line.frame,
            branch=branch,
            state=line.state,
            tries=len([phase for phase, _ in line.results if phase not in HOOKS]) or None,
            reason=last.get("reason") if failed else None,
            otherwise=line.otherwise,
            failure_reason=line.failure.get("reason"),
            failure_message=line.failure.get("message") or None,
        )

    def _attempt(self, record: Mapping[str, Any], branch: str, ts: str) -> None:
        known = self._attempts.get(record["job_id"])
        if known is not None:  # the second record has the locator
            known.job = record["job"]
            return
        line = self._line_of(record["job_id"], branch)
        if line is not None:
            line.open, line.ended = line.open + 1, ts
        self._attempts[record["job_id"]] = _Attempt(ts, record["job"], record["executor"], line)

    def _line_of(self, job_id: str, branch: str) -> _Line | None:
        """The line that a job belongs to. A job that the engine adds to a RUN line has a number
        of its own; one of a watcher belongs to its branch."""
        number = int(job_id.rsplit("/", 3)[1])
        lines = self._lines.get(branch, [])
        lines = [x for line in lines for x in (line, *line.insteads)]
        return next((line for line in reversed(lines) if line.execution == number), None)

    def _attempt_ended(self, record: Mapping[str, Any], branch: str, ts: str) -> None:
        job_id, result = str(record["job_id"]), record.get("result") or {}
        attempt = self._attempts.pop(job_id, None)
        if attempt is None:  # it never started, such as one whose service was not ready
            attempt = _Attempt(ts, {}, None, self._line_of(job_id, branch))
        phase, number = job_id.rsplit("/", 2)[1:]
        line, job = attempt.line, attempt.job
        if line is not None:
            line.open, line.ended = max(line.open - 1, 0), ts
            line.results.append((phase, result))
        if self._quiet:
            return
        trace = self.run.trace_id
        parent = (
            line_span(trace, line.execution) if line is not None else branch_span(trace, branch)
        )
        span_id = _id(trace, "attempt", job_id)
        for call in self._calls(job):
            self._call(call, span_id, job)
        metrics = {k: v for k, v in (result.get("metrics") or {}).items() if k != ERROR_LINES}
        self._span(
            "attempt",
            f"{phase} {number}",
            span_id,
            parent,
            (attempt.started, ts),
            result.get("code") != 1,
            job_id=job_id,
            phase=phase,
            attempt=int(number),
            executor=attempt.executor,
            step_id=job.get("step"),
            code=result.get("code"),
            reason=result.get("reason"),
            message=result.get("message"),
            metrics=metrics or None,
        )

    def _calls(self, job: Mapping[str, Any]) -> list[dict[str, Any]]:
        """The call records of a job; a line cut short by a crash is left out."""
        logdir = (job.get("options") or {}).get("logdir")
        if not logdir or not job.get("drivers"):
            return []
        try:
            text = self.read(f"{logdir}/{CALLS}").decode(errors="replace")
        except FileNotFoundError:
            return []
        found = []
        for line in text.splitlines():
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("span_id"):
                found.append(record)
        return found

    def _call(self, record: Mapping[str, Any], parent: str, job: Mapping[str, Any]) -> None:
        """The span of a driver call, after those of its retries."""
        span_id, started = str(record["span_id"]), str(record["started"]).replace("Z", "+00:00")
        started = datetime.fromisoformat(started).isoformat()
        binding = record["binding"]
        for number, tried in enumerate(record.get("tries") or (), 1):
            if number == 1:
                continue  # the call itself
            begin = datetime.fromisoformat(tried["started"].replace("Z", "+00:00")).isoformat()
            self._span(
                "retry",
                f"try {number}",
                _id(self.run.trace_id, span_id, "try", number),
                span_id,
                (begin, _add(begin, tried["duration_s"])),
                tried.get("kind") is None,
                binding=binding,
                capability=record["capability"],
                error_kind=tried.get("kind"),
                **{"try": number},
            )
        drivers = (job.get("drivers") or {}).values()
        driver: dict[str, Any] = next((d for d in drivers if d.get("binding") == binding), {})
        content = record.get("content")
        self._span(
            "call",
            f"{binding}.{record['capability']}",
            span_id,
            parent,
            (started, _add(started, record["duration_s"])),
            record["outcome"] == "ok",
            binding=binding,
            capability=record["capability"],
            driver=driver.get("use"),
            contract=driver.get("contract_name") or driver.get("contract"),  # a job of 0.9.0
            settings=driver.get("settings") or None,
            error_kind=record.get("kind"),
            error_data=record.get("error_data") or None,
            retries=record.get("retries"),
            dropped=record.get("dropped") or None,
            input_tokens=record.get("input_tokens"),
            output_tokens=record.get("output_tokens"),
            extra=record.get("extra") or None,
            result_bytes=record.get("result_bytes"),
            flags=record.get("flags"),
            once=record.get("once"),
            otherwise=record.get("otherwise"),
            failure_reason=(record.get("failure") or {}).get("reason"),
            failure_message=(record.get("failure") or {}).get("message") or None,
            content=content,
            **self._content(content),
        )

    def _content(self, path: str | None) -> dict[str, Any]:
        """What was asked and answered, for a call whose binding has `capture: full`."""
        if path is None or self._quiet:
            return {}
        try:
            found = json.loads(self.read(path))
        except (OSError, ValueError):
            return {}
        return {name: found.get(name) for name in ("request", "answer")}

    def _committed(self, record: Mapping[str, Any], branch: str, ts: str) -> None:
        """The outputs of a line are known: it has passed."""
        reference = record.get("reference")
        lines = self._lines.get(branch, [])
        for index in range(len(lines) - 1, -1, -1):
            line = lines[index]
            key = line.bound.key if line.bound is not None else None
            if reference is not None and key == reference:
                line.ended = ts
                line.ok = True
                return

    def _returned(self, record: Mapping[str, Any], branch: str, ts: str) -> None:
        """A called scenario ended, and with it its last line. The RUN line then knows how it
        went, but that of an outline may have more passes: it ends with its commit."""
        self._close(branch)
        lines = self._lines.get(branch, [])
        if lines and lines[-1].called:
            lines[-1].called, lines[-1].ended = False, ts
            if not lines[-1].outline:
                lines[-1].ok = not record.get("failed")

    def _branch_ended(self, branch: BranchTime) -> None:
        ok = branch.status != "failed"
        for line in self._lines.get(branch.id, ()):
            line.ok = ok if line.ok is None else line.ok
        self._close(branch.id, everything=True)
        self._lines.pop(branch.id, None)
        self._give_branch(branch, ok)

    def _give_branch(self, branch: BranchTime, ok: bool) -> None:
        if branch.id in self._over:
            return
        self._over.add(branch.id)
        trace = self.run.trace_id
        name = branch.scenario or branch.id
        if branch.number is not None:
            name = f"{name} {branch.number}"
        self._span(
            "branch",
            name,
            branch_span(trace, branch.id),
            branch_span(trace, branch.caller) if branch.caller else _id(trace, "run"),
            (_iso(branch.started), _iso(branch.ended or self._branches.last)),
            ok,
            branch=branch.id,
            scenario=branch.scenario or None,
            line=branch.line or None,
            **{"pass": branch.number},
        )

    def _run_ended(self, record: Mapping[str, Any], ts: str) -> None:
        """End all that is still open: the branches from the last one to the main one, then the
        run."""
        ok = record["status"] != "failed"
        for branch in reversed(list(self._branches.found.values())):
            if branch.id in self._over:
                continue
            for line in self._lines.get(branch.id, ()):
                line.ok = ok if line.ok is None else line.ok
                line.ended = ts if line.called else line.ended
            self._close(branch.id, everything=True)
            self._give_branch(branch, ok)
        failure = record.get("failure") or {}
        self._span(
            "run",
            self.run.name or self.run.id,
            _id(self.run.trace_id, "run"),
            None,
            (self.run.started, ts),
            ok,
            run_id=self.run.id,
            status=record["status"],
            exit_status=record.get("exit_status"),
            reason=failure.get("reason"),
            message=failure.get("message"),
            metrics=record.get("metrics") or None,
        )


def _masked(value: Any, mask: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, list):
        return [_masked(item, mask) for item in value]
    if isinstance(value, dict):
        return {mask(str(key)): _masked(item, mask) for key, item in value.items()}
    return value


def read_spans(store: DirectoryStore, mask: Callable[[str], str] | None = None) -> list[Span]:
    """All spans of a run that is over, in the order in which they ended."""
    reader = SpanReader(TracedRun.of(store), store.read_bytes, mask)
    records = Journal("journal.jsonl", store).read()
    return [span for record in records for span in reader.feed(record)]
