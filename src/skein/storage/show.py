"""`skein show`: what a run did, read from the run store only (docs/21 · `skein show`).

Reads `run.json`, `plan.json`, `journal.jsonl` and the step folders; takes no lock, so it
works while another process runs the run. One row per execution in order; inside an
outline, the rows of pass 1 only, and the `RUN` row counts the passes.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from skein.model.binding import binding_text
from skein.model.feature import Run as RunControl
from skein.model.plan import BoundLine, Plan, executes
from skein.model.serialize import from_json
from skein.storage.journal import Journal

TABLE_CUT = 60  # characters of an output value in the table
LINE_CUT = 64 * 1024  # bytes of an output value in the line view
_PASS = re.compile(r"^\d+\.(\d+)$")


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
        return "failed" if self.result.get("code") == 1 else "passed"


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
    kept_from: str | None = None  # a rerun: the old run this execution was copied from

    @property
    def state(self) -> str:
        """What the table shows: `kept` for an execution a rerun copied, else `result`."""
        return "kept" if self.kept_from else self.result

    @property
    def result(self) -> str:
        if self.run_line:
            return self.status or "running"
        tries = [a for a in self.attempts if a.phase not in ("on_failure", "cleanup")]
        return tries[-1].status if tries else "running"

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

    def step_text(self, step_id: str | None) -> str:
        """A project step as `<file>:<name>` (`steps/s.py:double`); any other id as it is."""
        if step_id is None:
            return "RUN"
        module, _, name = step_id.rpartition(":")
        return f"{self.step_files[module]}:{name}" if module in self.step_files else step_id

    @property
    def rows(self) -> list[Execution]:
        """One per execution of a step or RUN line in order, pass 1 only inside outlines."""
        return [e for e in self.executions if all(p == 1 for p in e.passes)]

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
        parts = ["inputs: " + (", ".join(sorted(self._inputs())) or "none")]
        rerun = data.get("rerun_of")
        if rerun:
            parts.append(f"rerun of {rerun['run']} from line {rerun['from']['line']}")
        stopped = data.get("stopped")
        if stopped:
            key = f" [{stopped['key']}]" if stopped.get("key") else ""
            parts.append(f"stopped after line {stopped['line']}{key}")
        return [first, " · ".join(parts)]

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
        table = [["#", "line", "key", "step", "status", "tries", "time", "outputs"]]
        for index, row in enumerate(self.rows, 1):
            table.append(
                [
                    str(index),
                    str(row.line),
                    row.key or "-",
                    row.step,
                    row.state,
                    "-" if row.tries is None else str(row.tries),
                    f"{row.seconds:.1f} s",
                    outputs_cell(row),
                ]
            )
        widths = [max(len(r[i]) for r in table) for i in range(len(table[0]) - 1)]
        for cells in table:
            padded = [c.ljust(w) for c, w in zip(cells, widths, strict=False)]
            lines.append(("  " + "  ".join([*padded, cells[-1]])).rstrip())
        return "\n".join(lines) + "\n"

    def _line_text(self, log_lines: int) -> str:
        lines = self.header()
        bound = _bound(self.plan, self.line)
        found = self.shown
        if not found:
            lines.append(
                f"line {self.line} has no execution"
                + (f" in pass {self.pass_}" if self.pass_ is not None else "")
            )
        for execution in found:
            lines.append("")
            where = f"line {execution.line}" + (f" [{execution.key}]" if execution.key else "")
            if execution.passes:
                where += f" · pass {execution.passes[-1]}, item {_short(execution.item, 60)}"
            state = (
                f"kept from run {execution.kept_from}" if execution.kept_from else execution.state
            )
            lines.append(f"{where} · {state} · {execution.seconds:.1f} s")
            if bound is not None:
                lines.append(f"step: {self.step_text(bound.step_id)}")
                for name, value in bound.params.items():
                    lines.append(f"  {name}: {binding_text(value)}")
            for attempt in execution.attempts:
                result = attempt.result or {}
                time = _seconds(attempt.started, attempt.finished)
                lines.append(
                    f"attempt {attempt.phase} {attempt.number}: {attempt.status} in {time:.1f} s"
                    f" · code {result.get('code', '-')}"
                    + (f" · {result['reason']}" if result.get("reason") else "")
                    + (f" · {result['message']}" if result.get("message") else "")
                )
                lines += _log(self.folder, attempt, log_lines)
            if execution.outputs is not None:
                lines.append("outputs:")
                full = {k: _cut(v, LINE_CUT) for k, v in execution.outputs.items()}
                lines += [
                    "  " + x for x in json.dumps(full, indent=2, ensure_ascii=False).split("\n")
                ]
            lines += _files(self.folder, execution)
        return "\n".join(lines) + "\n"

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
            "line": self.line,
            "executions": [
                {
                    "execution": e.number,
                    "line": e.line,
                    "key": e.key,
                    "step": e.step,
                    "step_id": getattr(_bound(self.plan, e.line), "step_id", None),
                    "status": e.result,
                    "kept_from": e.kept_from,
                    "tries": e.tries,
                    "seconds": e.seconds,
                    "passes": list(e.passes),
                    "outputs": e.outputs,
                    "attempts": [
                        {
                            "job_id": a.job_id,
                            "phase": a.phase,
                            "attempt": a.number,
                            "status": a.status,
                            "seconds": _seconds(a.started, a.finished),
                            "code": (a.result or {}).get("code"),
                            "reason": (a.result or {}).get("reason"),
                            "message": (a.result or {}).get("message"),
                        }
                        for a in e.attempts
                    ],
                }
                for e in chosen
            ],
        }


def read_run(
    folder: Path,
    line: int | None = None,
    pass_: int | None = None,
    step_files: dict[str, str] | None = None,
) -> Shown:
    """Build `Shown` from a run folder. `step_files` names the files of project steps by
    their module. Raises `OSError` or `ValueError` when the run's files cannot be read."""
    data = json.loads((folder / "run.json").read_text())
    plan = from_json(Plan, json.loads((folder / "plan.json").read_text()))
    records = list(Journal(folder / "journal.jsonl").read())
    executions = _executions(plan, records)
    _mark_kept(executions, records, data.get("rerun_of"))
    return Shown(folder.name, folder, data, plan, executions, line, pass_, step_files or {})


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
    return from_json(Plan, json.loads((folder / "plan.json").read_text()))


def _executions(plan: Plan, records: list[dict[str, Any]]) -> list[Execution]:
    by_number: dict[int, Execution] = {}
    items: dict[str, Any] = {}  # pass frame id -> item index
    open_runs: list[Execution] = []
    last_step: Execution | None = None
    for record in records:
        kind = record["type"]
        ts = record.get("ts", "")
        if kind == "call" and "item" in record:
            items[record["frame"]] = record["item"]
        elif kind == "line.started":
            bound = _bound(plan, record["line"])
            if bound is not None and not executes(plan, bound):
                continue  # GO, RETURN and FAIL lines are not rows
            run_line = bound is not None and isinstance(bound.line.control, RunControl)
            passes = _passes(record["frame"])
            execution = Execution(
                record["execution"],
                record["frame"],
                record["line"],
                bound.key if bound else None,
                "RUN" if run_line else _step_name(bound),
                ts,
                ts,
                passes,
                item=items.get(record["frame"]),
                run_line=run_line,
            )
            by_number[execution.number] = execution
            if run_line:
                open_runs.append(execution)
            else:
                last_step = execution
        elif kind in ("attempt.started", "attempt.finished", "hook.finished"):
            _, number, phase, attempt = record["job_id"].rsplit("/", 3)
            owner = by_number.get(int(number))
            if owner is None:
                continue  # a watcher job: its own execution, not a line
            found = next((a for a in owner.attempts if a.job_id == record["job_id"]), None)
            if found is None:
                found = Attempt(record["job_id"], phase, int(attempt))
                owner.attempts.append(found)
            if kind == "attempt.started":
                found.started = ts
                found.logdir = record.get("job", {}).get("options", {}).get("logdir")
            else:
                found.finished, found.result = ts, record.get("result")
                found.skipped = record.get("skipped")
                if found.started is None:
                    found.started = ts
            owner.ended = ts
        elif kind == "commit":
            ref = record.get("reference")
            if open_runs and ref is not None and ref == open_runs[-1].key:
                done = open_runs.pop()
                done.outputs, done.ended, done.status = record["outputs"], ts, "passed"
            elif last_step is not None and ref == last_step.key:
                last_step.outputs, last_step.ended = record["outputs"], ts
        elif kind == "return" and open_runs:
            # The end of a plain call; an outline's RUN line ends with its commit.
            done = open_runs[-1]
            if done.passes == _passes(record["frame"]) and not _is_outline(plan, done):
                open_runs.pop()
                done.ended = ts
                done.status = "failed" if record.get("failed") else "passed"
    finished = records[-1]["type"] in ("run.finished", "run.paused") if records else False
    for execution in open_runs:
        execution.status = "failed" if finished and _failed(records) else "running"
    return sorted(by_number.values(), key=lambda e: e.number)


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
    return next((b for b in plan.lines if b.line.location.line == line), None)


def _step_name(bound: BoundLine | None) -> str:
    if bound is None or bound.step_id is None:
        return "-"
    return bound.step_id.rsplit(":", 1)[-1]


def outputs_cell(row: Execution) -> str:
    outputs = row.outputs or {}
    if row.run_line and isinstance(outputs.get("results"), list):
        return f"{len(outputs['results'])} passes, {outputs.get('failed', 0)} failed"
    return ", ".join(f"{name}: {_short(value, TABLE_CUT)}" for name, value in outputs.items())


def _short(value: Any, limit: int) -> str:
    """An output value in the table: a File as its path, Rows as its count, else JSON."""
    if isinstance(value, dict) and "$file" in value:
        text = str(value["$file"])
    elif isinstance(value, dict) and {"source", "count"} <= value.keys():
        text = f"{value['count']} rows"
    else:
        text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _cut(value: Any, limit: int) -> Any:
    """A value of the line view, cut at `limit` bytes with a note."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    data = text.encode()
    if len(data) <= limit:
        return value
    kept = data[:limit].decode(errors="ignore")
    return f"{kept}… ({len(data) - len(kept.encode())} bytes more)"


def _log(folder: Path, attempt: Attempt, log_lines: int) -> list[str]:
    if not attempt.logdir:
        return []
    path = folder / attempt.logdir / "step.log"
    if not path.is_file():
        return []
    text = path.read_text(errors="replace").splitlines()
    kept = text if log_lines <= 0 else text[-log_lines:]
    head = f"  step.log ({len(text)} lines" + (
        f", the last {len(kept)})" if len(kept) < len(text) else ")"
    )
    return [head, *("    " + line for line in kept)]


def _files(folder: Path, execution: Execution) -> list[str]:
    steps = folder / "steps"
    prefix = f"{execution.number:04d}-"
    found = [
        path
        for step in (steps.iterdir() if steps.is_dir() else [])
        if step.name.startswith(prefix)
        for path in sorted((step / "files").rglob("*"))
        if path.is_file()
    ]
    if not found:
        return []
    return ["files:"] + [f"  {p.relative_to(folder)} ({p.stat().st_size} bytes)" for p in found]


def _seconds(start: str | None, end: str | None) -> float:
    if not start or not end:
        return 0.0
    try:
        return max(
            0.0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()
        )
    except ValueError:
        return 0.0
