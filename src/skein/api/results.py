"""What the Python API answers: `PlanResult`, `Run`, `ConfigReport`, `Description`."""

from __future__ import annotations

import json
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from skein.model.context import RunContext
from skein.model.job import HOOK_PHASES
from skein.model.plan import BoundLine, Plan, Problem
from skein.model.result import Failure
from skein.model.settings import leaves
from skein.registry.catalog import step_markdown
from skein.registry.remote import Remote
from skein.storage.journal import Journal
from skein.storage.settled import RUN_LINE


@dataclass(frozen=True)
class PlanResult:
    """What `Skein.plan` answers: the plan, and why it is or is not usable."""

    path: Path
    plan: Plan | None
    problems: tuple[Problem, ...] = ()
    warnings: tuple[Problem, ...] = ()  # they do not make the plan unusable
    inputs: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    # Input -> the `run://` address it was read from, with the id of the run (docs/09).
    inputs_resolved: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    remote: Remote | None = field(default=None, repr=False, compare=False)  # its URIs
    # The local inputs that go into the run store for lines elsewhere: path -> bytes.
    staged: dict[str, int] = field(default_factory=dict, repr=False, compare=False)

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def lines(self) -> tuple[BoundLine, ...]:
        return self.plan.lines if self.plan else ()

    @property
    def required_inputs(self) -> tuple[str, ...]:
        return self.plan.required_inputs if self.plan else ()


@dataclass(frozen=True)
class ConfigEntry:
    """One setting: its address, the value (`***` for a secret) and where it came from."""

    address: str
    type: str
    value: Any
    # file, env, default, missing or `from <binding>`; for a secret of an executor instance the
    # place that its workers get it from
    source: str
    secret: bool
    doc: str


@dataclass(frozen=True)
class ConfigReport:
    entries: tuple[ConfigEntry, ...]
    problems: tuple[Problem, ...]


def _config_entries(
    where: str, defs: tuple[Any, ...], found: Any, environment: Mapping[str, str]
) -> list[ConfigEntry]:
    entries: list[ConfigEntry] = []
    for path, item in leaves(defs):
        dotted = ".".join(path)
        value: Any = found.values
        for part in path:
            value = value.get(part) if isinstance(value, dict) else None
        source = found.sources.get(dotted, "missing")
        if item.secret:
            variable = found.secret_env.get(dotted)
            value = "***" if variable and environment.get(variable) else None
        entries.append(
            ConfigEntry(f"{where}.{dotted}", item.type, value, source, item.secret, item.doc)
        )
    return entries


def _execution(record: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "execution": record["execution"],
        "frame": record["frame"],
        "line": record["line"],
        "attempts": [],
        "hooks": [],
        "outputs": None,
        "otherwise": None,
        "started": record.get("ts"),
        "ended": record.get("ts"),
    }


@dataclass(frozen=True)
class Run:
    """A finished, paused or refused run."""

    id: str | None
    dir: Path | None
    status: str
    exit_status: int
    path: tuple[str, ...] = ()
    problems: tuple[Problem, ...] = ()
    failure: Failure | None = None
    context: RunContext | None = field(default=None, repr=False)
    reason: str | None = None  # why the START step skipped the run
    log_file: Path | None = field(default=None, repr=False)  # the run log (docs/17)
    # docs/21: the line a stop paused the run after: `line`, `key`, `by` ("to" or "pause"),
    # and `passes` and `failed` after the RUN line of an outline. None otherwise.
    stopped: dict[str, Any] | None = None
    # The failed lines that their OTHERWISE settled: `flow`, `line`, `key`, `level`, `reason` and
    # `message` of the failure, `step`, `status` (`otherwise` or `skipped`) and `count`.
    settled: list[dict[str, Any]] = field(default_factory=list)

    @property
    def log(self) -> list[dict[str, Any]]:
        """The records of the run log, in order. Empty when the run wrote none."""
        if self.log_file is None or not self.log_file.is_file():
            return []
        records: list[dict[str, Any]] = []
        for line in self.log_file.read_text(encoding="utf-8").splitlines():
            with suppress(ValueError):
                records.append(json.loads(line))
        return records

    def outputs(self, ref: str) -> dict[str, Any]:
        """The committed outputs of one key: the name of a line of the root scope, or
        `<scenario>.<name>` for a line of any other scenario (docs/20 · Context keys)."""
        if self.context is None or ref not in self.context.outputs:
            raise KeyError(f"no outputs for {ref!r}")
        return dict(self.context.outputs[ref])

    @property
    def executions(self) -> list[dict[str, Any]]:
        """Every line execution, with its attempts and results, from the journal."""
        if self.dir is None or not (self.dir / "journal.jsonl").exists():
            return []
        found: dict[int, dict[str, Any]] = {}
        instead: dict[int, dict[str, Any]] = {}  # by the number of the step under OTHERWISE
        steps: dict[int, dict[str, Any]] = {}  # and what is known of that step
        settling: dict[str, Any] | None = None  # the line whose OTHERWISE runs now
        for record in Journal(self.dir / "journal.jsonl").read():
            if record["type"] == "line.started":
                found[record["execution"]] = _execution(record)
            elif record["type"] in ("otherwise.started", "otherwise.finished"):
                # A line that a gate refused did not start: its number stands here first.
                line = found.setdefault(record["execution"], _execution(record))
                known = line["otherwise"]
                if known is None or known["level"] != record["level"]:  # the one before failed
                    known = {"attempts": [], "hooks": [], "before": known}
                line["otherwise"] = {
                    **known,
                    "level": record["level"],
                    "execution": record["number"],
                    "step": record["step"],
                    "failure": record["failure"],
                    "status": record.get("status"),
                }
                line["ended"] = record.get("ts")
                if record["number"] is not None:
                    instead[record["number"]] = line
                    steps[record["number"]] = line["otherwise"]
                settling = line if record["type"] == "otherwise.started" else None
            elif record["type"] in ("attempt.started", "attempt.finished", "hook.finished"):
                _, execution, phase, attempt = record["job_id"].rsplit("/", 3)
                number = int(execution)
                owner = steps[number] if number in steps else found.get(number)
                if owner is None:
                    continue  # a watcher job: its own execution, not a line
                attempts = owner["hooks" if phase in HOOK_PHASES else "attempts"]
                entry = next((a for a in attempts if a["job_id"] == record["job_id"]), None)
                if entry is None:
                    entry = {
                        "job_id": record["job_id"],
                        "phase": phase,
                        "attempt": int(attempt),
                        "result": None,
                    }
                    attempts.append(entry)
                if record["type"] != "attempt.started":
                    entry["result"] = record["result"]
                    (instead.get(number) or found[number])["ended"] = record.get("ts")
            elif record["type"] == "commit" and found:
                line = settling or found[max(found)]
                line["outputs"], line["ended"] = record["outputs"], record.get("ts")
        return list(found.values())

    def explain(self) -> str:
        """A readable account of the run: where it went and the failing step's log."""
        lines = [f"run {self.id}: {self.status} (exit status {self.exit_status})"]
        lines += [f"  {problem.code} {problem.message}" for problem in self.problems]
        if self.dir is not None:
            lines.append(f"folder: {self.dir}")
        if self.path:
            lines.append("path: " + " > ".join(self.path))
        if self.failure is not None:
            lines.append(f"failure: {self.failure.reason}: {self.failure.message}")
        if self.reason is not None:
            lines.append(f"skipped: {self.reason}")
        if self.dir is not None:
            lines += _not_helped(self.dir)
        # What an OTHERWISE settled is not why a run is as it is.
        settled = self.status == "passed" and bool(self.settled)
        failing = next(
            (
                execution
                for execution in reversed([] if settled else self.executions)
                if execution["attempts"]
                and (execution["otherwise"] or {}).get("status") not in ("passed", "skipped")
                and (execution["attempts"][-1]["result"] or {}).get("code", 1) == 1
            ),
            None,
        )
        if failing is not None and self.dir is not None:
            attempt = failing["attempts"][-1]
            for log in sorted(self.dir.glob(f"steps/{failing['execution']:04d}-*/*/step.log")):
                if log.parent.name == f"attempt-{attempt['attempt']}":
                    lines.append(f"log of {log.parent.parent.name}:")
                    lines += ["  " + text for text in log.read_text(encoding="utf-8").splitlines()]
        return "\n".join(lines)


def _not_helped(folder: Path) -> list[str]:
    """Each step under an `OTHERWISE` that failed, at which level and why, in the order in which
    they ran. A step whose job ended before its first line, as when its worker crashed, shows
    nowhere else."""
    if not (folder / "journal.jsonl").exists():
        return []
    lines: list[str] = []
    for record in Journal(folder / "journal.jsonl").read():
        if record["type"] == "otherwise.finished" and record.get("why"):
            level = "RUN line" if record["level"] == RUN_LINE else record["level"]
            why = record["why"]
            said = f"{record['step']} failed: {why['reason']}: {why['message']}"
            lines.append(f"otherwise of the {level}, after line {record['line']}: {said}")
    return lines


@dataclass(frozen=True)
class ProjectUses:
    """What `Skein.uses` answers: the document (docs/11 · What a project uses), or the
    problems that keep a flow from being read, and then no document."""

    document: dict[str, Any] | None
    problems: tuple[Problem, ...] = ()


@dataclass(frozen=True)
class Description:
    """What `Skein.describe` answers: the step's catalog entry, and for a line how each
    parameter is bound."""

    step: dict[str, Any] | None
    bindings: dict[str, str] = field(default_factory=dict)
    problems: tuple[Problem, ...] = ()

    def markdown(self) -> str:
        if self.step is None:
            return ""
        lines = step_markdown(self.step)
        if self.bindings:
            lines += ["| Parameter | Bound to |", "|---|---|"]
            lines += [f"| {name} | {value} |" for name, value in self.bindings.items()]
            lines.append("")
        return "\n".join(lines).rstrip("\n") + "\n"
