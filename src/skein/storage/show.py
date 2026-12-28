"""`skein show`: what a run did, read from the run store only (docs/21 · `skein show`).

Reads `run.json`, `plan.json`, `journal.jsonl` and the step folders; takes no lock, so it
works while another process runs the run. One row per execution in order, under its branch
when the run has more than one; inside an outline, the rows of pass 1 only, and the `RUN`
row counts the passes.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skein.model.binding import binding_text
from skein.model.feature import Run as RunControl
from skein.model.plan import BoundLine, Plan, every_line, executes
from skein.model.result import ERROR_LINES
from skein.model.serialize import from_json
from skein.storage.branches import BranchTime, branch_span, inside, read_branches
from skein.storage.journal import MAIN, Journal, branch_of
from skein.storage.services import service_states
from skein.storage.settled import RUN_LINE, STATES
from skein.storage.store import DirectoryStore
from skein.storage.usage import Usage, call_records

TABLE_CUT = 60  # characters of an output value in the table
LINE_CUT = 64 * 1024  # bytes of an output value in the line view
LOG_HERE, LOG_AWAY = "log file", "log file is not here, get it from"
LOG_UNSURE = "log file is not here and the store did not answer, it may be at"
LOG_FIELDS = {LOG_HERE: "log", LOG_AWAY: "log_in_store", LOG_UNSURE: "log_maybe_in_store"}
_PASS = re.compile(r"^\d+\.(\d+)$")
ENDS = {  # how a step under OTHERWISE ended, in the line view
    "running": "has not ended",
    "passed": "passed",
    "skipped": "skipped the line",
    "failed": "failed too",
}


@dataclass
class Attempt:
    job_id: str
    phase: str
    number: int
    started: str | None = None
    finished: str | None = None
    result: dict[str, Any] | None = None
    skipped: str | None = None
    logdir: str | None = None

    @property
    def status(self) -> str:
        if self.skipped:
            return "skipped"
        if self.result is None:
            return "running"
        if self.result.get("cached"):
            return "cached"
        if self.result.get("once"):
            return "once"
        if self.result.get("is_fallback"):
            return "fallback"
        return "failed" if self.result.get("code") == 1 else "passed"

    def json(self) -> dict[str, Any]:
        result = self.result or {}
        return {
            "job_id": self.job_id,
            "phase": self.phase,
            "attempt": self.number,
            "status": self.status,
            "seconds": _seconds(self.started, self.finished),
            "code": result.get("code"),
            "reason": result.get("reason"),
            "message": result.get("message"),
        }


@dataclass
class Instead:
    """What ran under the `OTHERWISE` of a line that had failed."""

    step: str
    level: str  # what took the failure: line, scenario or run line
    failure: dict[str, Any]  # of the line
    execution: int | None = None  # None: a gate said no
    status: str = "running"  # then passed, skipped or failed
    why: str | None = None  # it was skipped, or failed too
    at: int | None = None  # the line of the flow with the OTHERWISE
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def reason(self) -> str:
        message = self.failure.get("message")
        return f"{self.failure['reason']}: {message}" if message else str(self.failure["reason"])

    def end(self, record: dict[str, Any]) -> None:
        self.status = record["status"]
        if (why := record.get("why")) is not None:
            self.why = f"{why['reason']}: {why['message']}" if why.get("message") else why["reason"]
        else:
            self.why = record.get("reason")

    def json(self) -> dict[str, Any]:
        return {
            "step": self.step,
            "level": self.level,
            "status": self.status,
            "reason": self.failure["reason"],
            "message": self.failure.get("message"),
            "why": self.why,
            "execution": self.execution,
            "attempts": [attempt.json() for attempt in self.attempts],
        }


@dataclass
class Execution:
    number: int
    frame: str
    line: int
    key: str | None
    step: str  # the step's name, or RUN
    started: str
    ended: str
    passes: tuple[int, ...]  # the pass number at each outline level; () outside outlines
    item: Any = None  # the item of the innermost pass
    attempts: list[Attempt] = field(default_factory=list)
    outputs: dict[str, Any] | None = None
    run_line: bool = False
    status: str = ""  # of a RUN line; step lines take the last attempt's
    usage: Usage = field(default_factory=Usage)  # of a RUN line: of everything it ran
    dropped: list[str] = field(default_factory=list)  # settings a provider did not accept
    kept_from: str | None = None  # a rerun: the old run this execution was copied from
    branch: str = MAIN  # the branch it ran on (docs/03 · Branches)
    # The line failed, and an OTHERWISE took it: its own, that of its scenario, or both in turn.
    insteads: list[Instead] = field(default_factory=list)

    @property
    def jobs(self) -> list[Attempt]:
        """The attempts of the line and those of each step that ran instead of it."""
        return [*self.attempts, *(a for instead in self.insteads for a in instead.attempts)]

    @property
    def instead(self) -> Instead | None:
        """The last one that ran: each runs only when the one before it did not help."""
        return self.insteads[-1] if self.insteads else None

    @property
    def state(self) -> str:
        """What the table shows: `kept` for an execution a rerun copied, else `result`."""
        return "kept" if self.kept_from else self.result

    @property
    def result(self) -> str:
        if self.instead is not None:
            return STATES.get(self.instead.status, self.instead.status)
        if self.run_line:
            return self.status or "running"
        if self.fallback is not None:
            return "fallback"
        tries = [a for a in self.attempts if a.phase not in ("on_failure", "cleanup")]
        return tries[-1].status if tries else "running"

    @property
    def fallback(self) -> str | None:
        """Why the line has a safe value instead of an answer, or None: the step gave it, or
        its `on_failure` did after the last try."""
        given = [a.result or {} for a in self.attempts if a.status == "fallback"]
        return str(given[-1].get("message") or "") if given else None

    @property
    def metrics(self) -> list[dict[str, float]]:
        """Those of each attempt."""
        return [(a.result or {}).get("metrics") or {} for a in self.jobs]

    @property
    def driver_errors(self) -> bool:
        """Whether the line passed although one of its driver calls failed."""
        return any(metrics.get(ERROR_LINES) for metrics in self.metrics)

    @property
    def cache_miss(self) -> str | None:
        """Why the first attempt did not use an earlier cached result, or None."""
        found = (a.result or {} for a in self.attempts)
        return next((r["cache_miss"] for r in found if r.get("cache_miss")), None)

    @property
    def shown_state(self) -> str:
        """The state as the table prints it, with the reason of a fallback, or with what was done
        instead of the line."""
        if self.instead is not None and self.state in ("otherwise", "skipped"):
            failure = self.instead.failure["reason"]
            return f"{self.state} ({self.instead.level}: {self.instead.step} after {failure})"
        if self.driver_errors and self.state != "fallback":
            return f"{self.state} (with driver errors)"
        if self.state != "fallback":
            return self.state
        return f"fallback ({_clip(self.fallback or '', TABLE_CUT)})"

    @property
    def tries(self) -> int | None:
        if self.run_line:
            return None
        return len([a for a in self.attempts if a.phase not in ("on_failure", "cleanup")])

    @property
    def seconds(self) -> float:
        return _seconds(self.started, self.ended)


@dataclass
class Shown:
    """What `Skein.show` answers: a run's header and rows, or one line in full."""

    run_id: str
    folder: Path
    data: dict[str, Any]  # run.json
    plan: Plan
    executions: list[Execution]
    line: int | None = None  # with a stop: the line shown in full
    pass_: int | None = None
    step_files: dict[str, str] = field(default_factory=dict)  # project module -> file
    branches: dict[str, BranchTime] = field(default_factory=dict)
    away: str = ""  # where the run is in a remote store
    # Whether that store has a file of the run; None when it does not answer.
    stored: Callable[[str], bool | None] = lambda _: None
    unreached: bool = False  # the store did not answer: this is what is here

    def step_text(self, step_id: str | None) -> str:
        """A project step as `<file>:<name>` (`steps/s.py:double`); any other id as it is."""
        if step_id is None:
            return "RUN"
        module, _, name = step_id.rpartition(":")
        return f"{self.step_files[module]}:{name}" if module in self.step_files else step_id

    @property
    def seconds(self) -> float:
        return _seconds(self.data.get("started"), self.data.get("finished"))

    @property
    def rows(self) -> list[Execution]:
        """One per execution of a step or RUN line in order, pass 1 only inside outlines."""
        found = [e for e in self.executions if all(p == 1 for p in e.passes)]
        order = list(self.branches)
        return sorted(found, key=lambda e: order.index(e.branch)) if order else found

    @property
    def shown(self) -> list[Execution]:
        """With a stop: every execution of that line, or those of pass `pass_`."""
        found = [e for e in self.executions if e.line == self.line]
        if self.pass_ is not None:
            found = [e for e in found if e.passes and e.passes[-1] == self.pass_]
        return found

    def header(self) -> list[str]:
        data = self.data
        exit_status = data.get("exit_status")
        status = f"{data.get('status')}" + (f" (exit {exit_status})" if exit_status else "")
        seconds = _seconds(data.get("started"), data.get("finished"))
        first = f"run {self.run_id} · {data.get('feature')} · {status} · {seconds:.1f} s"
        return [first, *self.facts()]

    def facts(self) -> list[str]:
        """What belongs to the run: inputs, where it began and stopped, what it returned."""
        data = self.data
        parts = ["inputs: " + (", ".join(sorted(self._inputs())) or "none")]
        rerun = data.get("rerun_of")
        if rerun:
            parts.append(f"rerun of {rerun['run']} from line {rerun['from']['line']}")
        stopped = data.get("stopped")
        if stopped:
            key = f" [{stopped['key']}]" if stopped.get("key") else ""
            branch = f" in branch {stopped['branch']}" if "branch" in stopped else ""
            parts.append(f"stopped after line {stopped['line']}{key}{branch}")
        lines = [" · ".join(parts), *returned_lines(data.get("returned"))]
        prefix = "driver_errors."
        failed = [
            f"{name.removeprefix(prefix)} {count:g}"
            for name, count in sorted(data.get("metrics", {}).items())
            if name.startswith(prefix)
        ]
        if failed:
            lines.append("driver errors: " + ", ".join(failed))
        for service in service_states(DirectoryStore(self.folder)):
            address, restarts = service.get("address"), service.get("restarts")
            at = f" · {address}" if address else ""
            again = f" · restarts: {restarts}" if restarts else ""
            lines.append(f"service {service['name']}: {service.get('state')}{at}{again}")
        return lines

    @property
    def totals(self) -> Usage:
        """The driver calls of the run, over all passes."""
        return Usage.of(metrics for e in self.executions for metrics in e.metrics)

    def ran_in(self, branch: str) -> list[Execution]:
        """The executions of a branch and of the branches it started."""
        return [e for e in self.executions if inside(e.branch, branch)]

    def branch_line(self, branch: BranchTime) -> str:
        """The heading of a branch in the table: when it ran, its status and its totals."""
        ran = self.ran_in(branch.id)
        parts = [f"branch {branch.id}"]
        if branch.scenario:
            number = f", pass {branch.number}" if branch.number is not None else ""
            parts.append(f"{branch.scenario}{number} (line {branch.line} of {branch.caller})")
        until = f"to {_clock(branch.ended)}" if branch.ended is not None else "on"
        parts.append(f"{_clock(branch.started)} {until}")
        parts.append(f"{branch.status} in {branch.seconds:.1f} s")
        parts.append(f"{len(ran)} lines")
        usage = Usage.of(metrics for e in ran for metrics in e.metrics)
        return " · ".join([*parts, *([usage.line()] if usage else [])])

    def _inputs(self) -> list[str]:
        records = Journal(self.folder / "journal.jsonl").read()
        first = next(records, {})
        return list(first.get("inputs", {}))

    def text(self, log_lines: int = 40) -> str:
        """The run as a table, or with a stop the line in full; `log_lines` of each
        attempt's `step.log` (0 for all of it)."""
        if self.line is not None:
            return self._line_text(log_lines)
        lines = [*self.header(), ""]
        totals = self.totals
        used = ["calls", "errors", "retries", "tokens"] if totals else []
        table = [["#", "line", "key", "step", "status", "tries", "time", *used, "outputs"]]
        for index, row in enumerate(self.rows, 1):
            table.append(
                [
                    str(index),
                    str(row.line),
                    row.key or "-",
                    row.step,
                    row.shown_state,
                    "-" if row.tries is None else str(row.tries),
                    f"{row.seconds:.1f} s",
                    *(row.usage.cells() if used else []),
                    outputs_cell(row),
                ]
            )
        widths = [max(len(r[i]) for r in table) for i in range(len(table[0]) - 1)]
        heading = ""
        for index, cells in enumerate(table):
            if index and len(self.branches) > 1 and self.rows[index - 1].branch != heading:
                heading = self.rows[index - 1].branch
                lines += ["", self.branch_line(self.branches[heading])]
            padded = [c.ljust(w) for c, w in zip(cells, widths, strict=False)]
            lines.append(("  " + "  ".join([*padded, cells[-1]])).rstrip())
            if index and (miss := self.rows[index - 1].cache_miss):
                lines.append(f"     cache miss: {miss}")
            if index and (dropped := self.rows[index - 1].dropped):
                lines.append(f"     settings not accepted: {', '.join(dropped)}")
            if index and (found := self.log_file(self.rows[index - 1])):
                lines.append(f"     {found[0]}: {found[1]}")
        if totals:
            lines += ["", f"driver calls: {totals.line()}"]
        return "\n".join(lines) + "\n"

    def _line_text(self, log_lines: int) -> str:
        lines = self.header()
        if not self.shown:
            lines.append(self.not_run)
        for execution in self.shown:
            state = (
                f"kept from run {execution.kept_from}" if execution.kept_from else execution.state
            )
            lines += ["", f"{self.where(execution)} · {state} · {execution.seconds:.1f} s"]
            lines += self.details(execution, log_lines)
        return "\n".join(lines) + "\n"

    @property
    def not_run(self) -> str:
        in_pass = f" in pass {self.pass_}" if self.pass_ is not None else ""
        return f"line {self.line} has no execution{in_pass}"

    def log_file(self, execution: Execution) -> tuple[str, str] | None:
        """Of a failed line: what is said of its `step.log`, and its path, or its address in the
        remote store when it is not here. None when there is none."""
        if execution.run_line or execution.result != "failed":
            return None
        tries = reversed(execution.jobs)
        logdir = next((a.logdir for a in tries if a.status == "failed" and a.logdir), None)
        if logdir is None:
            return None
        relative = f"{logdir}/step.log"
        if (self.folder / relative).is_file():
            return LOG_HERE, str(self.folder / relative)
        if not self.away or (found := self.stored(relative)) is False:
            return None  # a job that crashed wrote none
        return LOG_AWAY if found else LOG_UNSURE, f"{self.away}/{relative}"

    def _log_field(self, execution: Execution) -> dict[str, str]:
        if (found := self.log_file(execution)) is None:
            return {}
        return {LOG_FIELDS[found[0]]: found[1]}

    def where(self, execution: Execution) -> str:
        """The line of an execution, its pass and its branch."""
        where = f"line {execution.line}" + (f" [{execution.key}]" if execution.key else "")
        if execution.passes:
            where += f" · pass {execution.passes[-1]}, item {_short(execution.item, 60)}"
        return where + (f" · branch {execution.branch}" if execution.branch != MAIN else "")

    def details(self, execution: Execution, log_lines: int) -> list[str]:
        """All of an execution: its step and values, attempts, logs, outputs and files."""
        lines = []
        bound = _bound(self.plan, execution.line)
        if execution.cache_miss:
            lines.append(f"cache miss: {execution.cache_miss}")
        if bound is not None:
            lines.append(f"step: {self.step_text(bound.step_id)}")
            for name, value in bound.params.items():
                lines.append(f"  {name}: {binding_text(value)}")
        for attempt in execution.attempts:
            lines += self._attempt_lines(attempt, log_lines)
        if found := self.log_file(execution):
            lines.append(f"{found[0]}: {found[1]}")
        for instead in execution.insteads:
            lines.append(f"failure of the {instead.level}: {instead.reason}")
            how = f"ran instead of the {instead.level} and {ENDS[instead.status]}"
            why = f": {instead.why}" if instead.why else ""
            lines.append(f"otherwise: {instead.step} {how}{why}")
            step = _bound(self.plan, instead.at) or (bound.otherwise if bound else None)
            if step is not None:
                lines.append(f"step: {self.step_text(step.step_id)}")
                for name, value in step.params.items():
                    lines.append(f"  {name}: {binding_text(value)}")
            for attempt in instead.attempts:
                lines += self._attempt_lines(attempt, log_lines)
        if execution.outputs is not None:
            lines.append("outputs:")
            full = {k: _cut(v, LINE_CUT) for k, v in execution.outputs.items()}
            text = json.dumps(full, indent=2, ensure_ascii=False)
            lines += ["  " + line for line in text.split("\n")]
        return lines + _files(self.folder, execution)

    def _attempt_lines(self, attempt: Attempt, log_lines: int) -> list[str]:
        result = attempt.result or {}
        time = _seconds(attempt.started, attempt.finished)
        head = (
            f"attempt {attempt.phase} {attempt.number}: {attempt.status} in {time:.1f} s"
            f" · code {result.get('code', '-')}"
            + (f" · {result['reason']}" if result.get("reason") else "")
            + (f" · {result['message']}" if result.get("message") else "")
        )
        return [head, *_calls(self.folder, attempt), *_log(self.folder, attempt, log_lines)]

    def json(self) -> dict[str, Any]:
        """The same data as `text`, as JSON."""
        chosen = self.shown if self.line is not None else self.rows
        return {
            "run": self.run_id,
            "feature": self.data.get("feature"),
            "status": self.data.get("status"),
            "exit_status": self.data.get("exit_status"),
            "seconds": _seconds(self.data.get("started"), self.data.get("finished")),
            "inputs": sorted(self._inputs()),
            "rerun_of": self.data.get("rerun_of"),
            "stopped": self.data.get("stopped"),
            "metrics": self.data.get("metrics", {}),
            "settled": self.data.get("settled", []),
            "totals": self.totals.json(),
            "line": self.line,
            "branches": self._branches(),
            "executions": [
                {
                    "branch": e.branch,
                    "execution": e.number,
                    "line": e.line,
                    "key": e.key,
                    "step": e.step,
                    "step_id": getattr(_bound(self.plan, e.line), "step_id", None),
                    "status": e.result,
                    "fallback": e.fallback,
                    "cache_miss": e.cache_miss,
                    "kept_from": e.kept_from,
                    "tries": e.tries,
                    "seconds": e.seconds,
                    "passes": list(e.passes),
                    "outputs": e.outputs,
                    "usage": e.usage.json(),
                    "driver_errors": e.driver_errors,
                    "dropped": e.dropped,
                    "otherwise": e.instead.json() if e.instead is not None else None,
                    **({"otherwise_before": tried} if (tried := _before(e)) else {}),
                    "attempts": [a.json() for a in e.attempts],
                    **self._log_field(e),
                }
                for e in chosen
            ],
        }

    def _branches(self) -> list[dict[str, Any]]:
        """Every branch, also those of later passes; `caller` is the one that started it."""
        trace = self.data.get("trace_id")
        return [
            {
                "id": b.id,
                "caller": b.caller or None,
                "line": b.line or None,
                "scenario": b.scenario or None,
                "pass": b.number,
                "status": b.status,
                "started": _utc(b.started),
                "ended": _utc(b.ended),
                "seconds": round(b.seconds, 3),
                "lines": len(self.ran_in(b.id)),
                "usage": Usage.of(m for e in self.ran_in(b.id) for m in e.metrics).json(),
                "span_id": branch_span(trace, b.id) if trace else None,
                "parent_span_id": branch_span(trace, b.caller) if trace and b.caller else None,
            }
            for b in self.branches.values()
        ]


def read_run(
    folder: Path,
    line: int | None = None,
    pass_: int | None = None,
    step_files: dict[str, str] | None = None,
    store: str = "",
    stored: Callable[[str], bool | None] = lambda _: None,
) -> Shown:
    """Build `Shown` from a run folder. `step_files` names the files of project steps by
    their module; `store`, the run's address in a remote store. Raises
    `OSError` or `ValueError` when the run's files cannot be read."""
    data = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    plan = from_json(Plan, json.loads((folder / "plan.json").read_text(encoding="utf-8")))
    records = list(Journal(folder / "journal.jsonl").read())
    executions = _executions(plan, records)
    _mark_kept(executions, records, data.get("rerun_of"))
    shown = Shown(
        folder.name,
        folder,
        data,
        plan,
        executions,
        line,
        pass_,
        step_files or {},
        away=store,
        stored=stored,
    )
    shown.branches = read_branches(records)
    for execution in shown.shown if line is not None else shown.rows:
        calls = [r for a in execution.jobs for r in call_records(folder, a.logdir)]
        names = (name for record in calls for name in record.get("dropped", ()))
        execution.dropped = list(dict.fromkeys(names))
    return shown


def _mark_kept(executions: list[Execution], records: list[dict[str, Any]], rerun_of: Any) -> None:
    """In a rerun, the executions before the first start of the `--from` line were copied
    from the old run: they did not run again."""
    if not isinstance(rerun_of, dict):
        return
    line = rerun_of.get("from", {}).get("line")
    cut = next(
        (r["execution"] for r in records if r["type"] == "line.started" and r["line"] == line),
        None,
    )
    if cut is None:
        return
    for execution in executions:
        if execution.number < cut:
            execution.kept_from = str(rerun_of.get("run"))


def plan_of(folder: Path) -> Plan:
    """The plan a run was made from (its `plan.json`)."""
    return from_json(Plan, json.loads((folder / "plan.json").read_text(encoding="utf-8")))


def _once_title(plan: Plan, line: int) -> str | None:
    """Whether this is the `ONCE` line under a title (`start`), or that title (`end`)."""
    for scenario in plan.feature.scenarios:
        if scenario.once is not None:
            if scenario.once.location is not None and scenario.once.location.line == line:
                return "start"
            if scenario.location.line == line:
                return "end"
    return None


def _before(execution: Execution) -> list[dict[str, Any]]:
    """The steps that ran instead of a line before the last one, and did not help."""
    return [instead.json() for instead in execution.insteads[:-1]]


def _execution(
    plan: Plan, record: Mapping[str, Any], items: Mapping[str, Any], branch: str
) -> Execution:
    """The row of a line, from the first record that has its number."""
    bound = _bound(plan, record["line"])
    title = _once_title(plan, record["line"]) if bound is None else None
    run_line = bound is not None and isinstance(bound.line.control, RunControl)
    ts = record.get("ts", "")
    return Execution(
        record["execution"],
        record["frame"],
        record["line"],
        bound.key if bound else None,
        "ONCE" if title else "RUN" if run_line else _step_name(bound),
        ts,
        ts,
        _passes(record["frame"]),
        item=items.get(record["frame"]),
        run_line=run_line,
        branch=branch,
    )


def _executions(plan: Plan, records: list[dict[str, Any]]) -> list[Execution]:
    by_number: dict[int, Execution] = {}
    # By the number of the step under an OTHERWISE: the line, and what is known of the step.
    instead: dict[int, tuple[Execution, Instead]] = {}
    settling: dict[str, Execution] = {}  # by branch: the RUN line whose OTHERWISE runs now
    quiet: dict[int, Execution] = {}  # lines that are a row only when an OTHERWISE takes them
    items: dict[str, Any] = {}  # pass frame id -> item index
    open_by_branch: dict[str, list[Execution]] = {}
    last_steps: dict[str, Execution] = {}
    for record in records:
        branch = branch_of(record)
        open_runs = open_by_branch.setdefault(branch, [])
        last_step = last_steps.get(branch)
        kind = record["type"]
        ts = record.get("ts", "")
        if kind == "call" and "item" in record:
            items[record["frame"]] = record["item"]
        elif kind == "line.started":
            bound = _bound(plan, record["line"])
            title = _once_title(plan, record["line"]) if bound is None else None
            if title == "end":
                continue  # the end of a call with ONCE is not a row
            execution = _execution(plan, record, items, branch)
            run_line = execution.run_line
            if bound is not None and not executes(plan, bound):
                execution.step = bound.line.keyword
                quiet[execution.number] = execution
                continue  # GO, RETURN and FAIL lines are not rows
            by_number[execution.number] = execution
            if run_line:
                open_runs.append(execution)
            else:
                last_steps[branch] = execution
        elif kind in ("otherwise.started", "otherwise.finished"):
            number = record["execution"]
            if number in quiet:
                by_number[number] = quiet.pop(number)
            if number not in by_number:  # a gate refused the line, so it did not start
                by_number[number] = _execution(plan, record, items, branch)
            execution = by_number[number]
            found = execution.instead
            if found is None or found.level != record["level"]:
                at = record.get("otherwise")
                found = Instead(record["step"], record["level"], record["failure"], at=at)
                execution.insteads.append(found)
            if record["number"] is not None:
                found.execution = record["number"]
                instead[record["number"]] = execution, found
            settling.pop(branch, None)
            if kind == "otherwise.finished":
                found.end(record)
            elif found.level == RUN_LINE:
                settling[branch] = execution
            if execution in open_runs:  # the passes of its outline have ended
                open_runs.remove(execution)
            execution.ended = ts
        elif kind in ("attempt.started", "attempt.finished", "hook.finished"):
            _, number, phase, attempt = record["job_id"].rsplit("/", 3)
            own = by_number.get(int(number))
            owner, step = (own, None) if own is not None else instead.get(int(number), (None, None))
            if owner is None:
                continue  # a watcher job: its own execution, not a line
            tried = next((a for a in owner.jobs if a.job_id == record["job_id"]), None)
            if tried is None:
                tried = Attempt(record["job_id"], phase, int(attempt))
                (owner.attempts if step is None else step.attempts).append(tried)
            if kind == "attempt.started":
                tried.started = ts
                tried.logdir = record.get("job", {}).get("options", {}).get("logdir")
            else:
                tried.finished, tried.result = ts, record.get("result")
                tried.skipped = record.get("skipped")
                if tried.started is None:
                    tried.started = ts
            owner.ended = ts
        elif kind == "commit":
            ref = record.get("reference")
            if (settled := settling.get(branch)) is not None:
                settled.outputs, settled.ended = record["outputs"], ts
            elif open_runs and ref is not None and ref == open_runs[-1].key:
                done = open_runs[-1]
                done.outputs, done.ended = record["outputs"], ts
                if set(done.outputs) == {"rows"} and _is_outline(plan, done):
                    continue  # the rows of a list file: its passes begin now
                open_runs.pop()
                done.status = "passed"
            elif last_step is not None and ref == last_step.key:
                last_step.outputs, last_step.ended = record["outputs"], ts
        elif kind == "return" and open_runs:
            # The end of a plain call; an outline's RUN line ends with its commit.
            done = open_runs[-1]
            if done.passes == _passes(record["frame"]) and not _is_outline(plan, done):
                open_runs.pop()
                done.ended = ts
                done.status = "failed" if record.get("failed") else "passed"
                if record.get("returned"):
                    value = record["value"]
                    done.outputs = value if record.get("named") else {"value": value}
    finished = records[-1]["type"] in ("run.finished", "run.paused") if records else False
    for execution in (e for found in open_by_branch.values() for e in found):
        execution.status = "failed" if finished and _failed(records) else "running"
    executions = sorted(by_number.values(), key=lambda e: e.number)
    _add_usage(executions)
    return executions


def _add_usage(executions: list[Execution]) -> None:
    """The driver calls of each line; a RUN line has those of everything it ran, so of the
    executions after it in deeper frames. The first line of a branch that has the frame of
    its callee is the RUN line of a parallel scenario: all of the branch is its own."""
    first: dict[str, Execution] = {}
    for index, execution in enumerate(executions):
        whole = first.setdefault(execution.branch, execution) is execution
        whole = whole and execution.branch != MAIN and execution.run_line
        ran = [execution]
        if execution.run_line:
            deeper = execution.frame + "/"
            for later in executions[index + 1 :]:
                if not inside(later.branch, execution.branch):
                    continue
                own = later.frame.startswith(deeper) or (whole and later.frame == execution.frame)
                if own:
                    ran.append(later)
                elif later.branch == execution.branch:
                    break
        execution.usage = Usage.of(metrics for e in ran for metrics in e.metrics)


def _failed(records: list[dict[str, Any]]) -> bool:
    return any(r["type"] == "run.finished" and r.get("status") == "failed" for r in records)


def _is_outline(plan: Plan, execution: Execution) -> bool:
    bound = _bound(plan, execution.line)
    control = bound.line.control if bound else None
    target = getattr(control, "target", None)
    return any(s.name == target and s.outline for s in plan.feature.scenarios)


def _passes(frame: str) -> tuple[int, ...]:
    found = []
    for part in frame.split("/")[1:]:
        match = _PASS.match(part)
        if match:
            found.append(int(match.group(1)))
    return tuple(found)


def _bound(plan: Plan, line: int | None) -> BoundLine | None:
    return next((b for b in every_line(plan.lines) if b.line.location.line == line), None)


def _step_name(bound: BoundLine | None) -> str:
    if bound is None or bound.step_id is None:
        return "-"
    return bound.step_id.rsplit(":", 1)[-1]


def outputs_cell(row: Execution) -> str:
    return ", ".join(f"{name}: {value}" if name else value for name, value in outputs_of(row))


def outputs_of(row: Execution, limit: int = TABLE_CUT) -> list[tuple[str, str]]:
    """What the line returned, by its names, each value of at most `limit` characters; a RUN line
    has its counts, without a name."""
    outputs = row.outputs or {}
    results = outputs.get("results")
    passes = results.get("count") if isinstance(results, dict) else results
    passes = len(passes) if isinstance(passes, list) else passes
    if row.run_line and "failed" in outputs and isinstance(passes, int):
        settled = f", {outputs['settled']} settled" if outputs.get("settled") else ""
        return [("", f"{passes} passes, {outputs['failed']} failed{settled}")]
    return [(name, _short(value, limit)) for name, value in outputs.items()]


def _short(value: Any, limit: int) -> str:
    """An output value in the table: a File or Folder as its path, Rows as its count, else JSON."""
    if isinstance(value, dict) and "$file" in value:
        text = str(value["$file"])
    elif isinstance(value, dict) and "$folder" in value:
        text = str(value["$folder"])
    elif isinstance(value, dict) and {"source", "count"} <= value.keys():
        text = f"{value['count']} rows"
    else:
        text = json.dumps(value, ensure_ascii=False)
    return _clip(text, limit)


def returned_lines(returned: dict[str, Any] | None) -> list[str]:
    """What the first scenario returned, one line per name, for people."""
    return [
        f"returned {name}: {_short(value, TABLE_CUT)}" for name, value in (returned or {}).items()
    ]


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _cut(value: Any, limit: int) -> Any:
    """A value of the line view, cut at `limit` bytes with a note."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    data = text.encode()
    if len(data) <= limit:
        return value
    kept = data[:limit].decode(errors="ignore")
    return f"{kept}… ({len(data) - len(kept.encode())} bytes more)"


def _calls(folder: Path, attempt: Attempt) -> list[str]:
    """One line per driver call of the attempt."""
    lines = []
    for call in call_records(folder, attempt.logdir):
        usage = Usage(1, {}, 0, call.get("input_tokens"), call.get("output_tokens"))
        parts = [f"{call['binding']}.{call['capability']}", f"{call['duration_s']:.2f} s"]
        parts.append(f"error {call['kind']}" if call["outcome"] == "error" else "ok")
        if call.get("retries"):
            parts.append(f"{call['retries']} retries")
        if usage.token_text:
            parts.append(f"tokens: {usage.token_text}")
        if call.get("dropped"):
            parts.append(f"not accepted: {', '.join(call['dropped'])}")
        lines.append("  call " + " · ".join(parts))
    return lines


def _log(folder: Path, attempt: Attempt, log_lines: int) -> list[str]:
    if not attempt.logdir:
        return []
    path = folder / attempt.logdir / "step.log"
    if not path.is_file():
        return []
    text = path.read_text(errors="replace", encoding="utf-8").splitlines()
    kept = text if log_lines <= 0 else text[-log_lines:]
    head = f"  step.log ({len(text)} lines" + (
        f", the last {len(kept)})" if len(kept) < len(text) else ")"
    )
    return [head, *("    " + line for line in kept)]


def _files(folder: Path, execution: Execution) -> list[str]:
    steps = folder / "steps"
    numbers = [execution.number, *(instead.execution for instead in execution.insteads)]
    prefixes = tuple(f"{number:04d}-" for number in numbers if number is not None)
    found = [
        path
        for step in (sorted(steps.iterdir()) if steps.is_dir() else [])
        if step.name.startswith(prefixes)
        for path in sorted((step / "files").rglob("*"))
        if path.is_file()
    ]
    if not found:
        return []
    return ["files:"] + [f"  {p.relative_to(folder)} ({p.stat().st_size} bytes)" for p in found]


def _clock(at: float) -> str:
    """The local time of day, to a tenth of a second."""
    return datetime.fromtimestamp(at).strftime("%H:%M:%S.%f")[:-5]


def _utc(at: float | None) -> str | None:
    return None if at is None else datetime.fromtimestamp(at, UTC).isoformat()


def _seconds(start: str | None, end: str | None) -> float:
    if not start or not end:
        return 0.0
    try:
        return max(
            0.0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
        )
    except ValueError:
        return 0.0
