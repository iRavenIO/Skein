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
from skein.storage.journal import Journal


@dataclass(frozen=True)
class PlanResult:
    """What `Skein.plan` answers: the plan, and why it is or is not usable."""

    path: Path
    plan: Plan | None
    problems: tuple[Problem, ...] = ()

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
    source: str  # file, env, default or missing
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
        for record in Journal(self.dir / "journal.jsonl").read():
            if record["type"] == "line.started":
                found[record["execution"]] = {
                    "execution": record["execution"],
                    "frame": record["frame"],
                    "line": record["line"],
                    "attempts": [],
                    "hooks": [],
                    "outputs": None,
                    "started": record.get("ts"),
                    "ended": record.get("ts"),
                }
            elif record["type"] in ("attempt.started", "attempt.finished", "hook.finished"):
                _, execution, phase, attempt = record["job_id"].rsplit("/", 3)
                if int(execution) not in found:
                    continue  # a watcher job: its own execution, not a line
                group = "hooks" if phase in HOOK_PHASES else "attempts"
                attempts = found[int(execution)][group]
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
                    found[int(execution)]["ended"] = record.get("ts")
            elif record["type"] == "commit" and found:
                found[max(found)]["outputs"] = record["outputs"]
                found[max(found)]["ended"] = record.get("ts")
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
        failing = next(
            (
                execution
                for execution in reversed(self.executions)
                if execution["attempts"]
                and (execution["attempts"][-1]["result"] or {}).get("code", 1) == 1
            ),
            None,
        )
        if failing is not None and self.dir is not None:
            attempt = failing["attempts"][-1]
            for log in sorted(self.dir.glob(f"steps/{failing['execution']:04d}-*/*/step.log")):
                if log.parent.name == f"attempt-{attempt['attempt']}":
                    lines.append(f"log of {log.parent.parent.name}:")
                    lines += ["  " + text for text in log.read_text().splitlines()]
        return "\n".join(lines)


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
