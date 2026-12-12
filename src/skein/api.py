"""The Skein class: the Python API."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
import shutil
import tempfile
import traceback
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skein.engine import controller
from skein.engine.frames import RunState
from skein.engine.rerun import check_prefix, cut_index, old_line_hashes
from skein.engine.resume import ResumeError, resume_run
from skein.engine.runtime import EngineRuntime
from skein.env.config import DriverBinding, load_config
from skein.env.masking import Masker
from skein.env.resolve import ResolvedEnv, resolve_env
from skein.executors.base import BaseExecutor
from skein.executors.inline import InlineExecutor
from skein.model.binding import binding_text
from skein.model.context import RunContext
from skein.model.controls import Stop
from skein.model.definitions import StepDef
from skein.model.feature import Location
from skein.model.job import HOOK_PHASES
from skein.model.plan import BoundLine, Plan, Problem
from skein.model.protocols import Executor
from skein.model.result import Failure
from skein.model.serialize import from_json, to_json
from skein.model.settings import leaves
from skein.planner.dataflow import line_references
from skein.planner.lock import check_lock, entries_of, write_lock
from skein.planner.plan import plan as plan_feature
from skein.planner.plan import steps_of
from skein.planner.stops import resolve_stop
from skein.planner.validation import check_step_imports
from skein.registry import Registry
from skein.registry.catalog import step_markdown
from skein.registry.settings import (
    resolve_binding,
    resolve_bindings,
    resolve_log_service,
    used_bindings,
)
from skein.sdk.driver import Driver
from skein.sdk.loading import project_step_files
from skein.sdk.settings import settings_defs
from skein.services.log import ADDRESS as LOG_ADDRESS
from skein.services.log import LogSettings
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout, new_run_id
from skein.storage.lock import RunLock, RunLocked
from skein.storage.logs import Console, append_log, summary_lines
from skein.storage.prefix import copy_prefix
from skein.storage.show import Shown, plan_of, read_run
from skein.storage.store import DirectoryStore, open_store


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


@dataclass
class Skein:
    """A project: its configuration, its steps and drivers, and its features."""

    root: str | Path = "."
    # The file given with --env; relative to the current directory.
    env_file: str | Path | None = None
    # Where run folders go; replaces the [store] url when given.
    runs: str | Path | None = None
    # Driver name -> `use` value, from --driver; replaces the binding in skein.toml.
    drivers: Mapping[str, str] | None = None
    # --wait block | exit; the [skein] wait setting when not given.
    wait: str | None = None
    # Setting values given as if they were in YAML files: `drivers.<binding>.<field>`.
    settings: Mapping[str, Any] | None = None
    registry: Registry = field(init=False)

    def __post_init__(self) -> None:
        self.root = Path(self.root).resolve()
        self.config = load_config(self.root)
        if self.drivers:
            bindings = dict(self.config.drivers)
            for name, use in self.drivers.items():
                if name not in bindings:
                    raise ValueError(f"--driver names an unknown driver {name!r}")
                bindings[name] = dataclasses.replace(bindings[name], use=use)
            self.config = dataclasses.replace(self.config, drivers=bindings)
        self.registry = Registry(self.config, self.root)

    @property
    def problems(self) -> list[Problem]:
        """Problems of the project itself: its configuration and its step sources."""
        return list(self.registry.problems)

    @property
    def environment(self) -> ResolvedEnv:
        return resolve_env(os.environ, self.env_file, self.config.env_defaults)

    def plan(self, path: str | Path, inputs: Mapping[str, Any] | None = None) -> PlanResult:
        return self._plan(path, inputs, self.registry)

    def _plan(
        self,
        path: str | Path,
        inputs: Mapping[str, Any] | None,
        registry: Registry,
        dry_run: bool = False,
        sample: int | None = None,
    ) -> PlanResult:
        feature = Path(path)
        if not feature.is_absolute():
            feature = Path(self.root) / feature
        built, problems = plan_feature(
            feature,
            registry,
            self.input_values(inputs),
            self.environment,
            registry.config,
            self.root,
            dry_run,
            self.settings,
            sample,
        )
        return PlanResult(feature, built, tuple(self.problems + problems))

    def run(
        self,
        path: str | Path,
        inputs: Mapping[str, Any] | None = None,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
        console: Console | None = None,
        dry_run: bool = False,
        sample: int | None = None,
        cache: bool | None = None,
        stop: Stop | None = None,
    ) -> Run:
        """Run a feature. With a console, step logs, engine messages and a summary are printed.
        A dry run executes only the steps whose capabilities are all read-only (docs/03 §8).
        `sample` runs only that many items of every `PER` line that has no `SAMPLE` of its own
        (docs/20 · Sub-lines of `PER`). `cache` turns the result cache on or off for this run;
        None takes the `[skein] cache` setting of the project. `stop` pauses the run after a
        line (docs/21; resolve its text with `resolve_stop`)."""
        registry = self._registry_with(driver_objects)
        planned = self._plan(path, inputs, registry, dry_run, sample)
        if planned.plan is None or planned.problems:
            return Run(None, None, "invalid", 2, problems=planned.problems)
        built = planned.plan
        run_id = new_run_id()
        store = open_store(f"file://{self.runs_dir()}", run_id)
        root = RunContext(
            run_id,
            inputs=self.input_values(inputs),
            config=self.config.config,
            path=[built.entry],
        )

        def start(rt: EngineRuntime) -> RunState:
            store.write_bytes(
                rt.layout.plan_json,
                (json.dumps(to_json(built), ensure_ascii=False) + "\n").encode(),
            )
            return RunState([], root)

        return self._drive(
            built,
            registry,
            store,
            executor,
            driver_objects,
            console,
            self.wait or self.config.wait,
            start,
            dry_run,
            cache=self.config.cache if cache is None else cache,
            stop=stop,
        )

    def resume(
        self,
        run_id: str,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
        console: Console | None = None,
        force: bool = False,
        rerun_interrupted: bool = False,
        stop: Stop | None = None,
    ) -> Run:
        """Continue a paused or interrupted run (docs/03 §7). It keeps its id and folder.
        It waits in exit mode unless `wait` says otherwise, so a run whose wait is still
        not done pauses again. `rerun_interrupted` runs an interrupted attempt of a step
        that is not safe again instead of failing its line."""
        folder = self.runs_dir() / run_id
        if not (folder / "journal.jsonl").is_file() or not (folder / "run.json").is_file():
            return Run(
                run_id,
                None,
                "invalid",
                2,
                problems=(
                    Problem(
                        "R001",
                        f"no run {run_id!r} in {self.runs_dir()}",
                        hint="List the runs with skein runs.",
                    ),
                ),
            )
        store = open_store(f"file://{self.runs_dir()}", run_id)
        lock = RunLock(RunLayout(run_id, store))
        try:
            lock.acquire()
        except RunLocked as error:
            problem = Problem("R002", str(error), hint="Wait for the other engine to finish.")
            return Run(run_id, folder, "invalid", 2, problems=(problem,))
        try:
            # Read the run only while holding its lock: another engine may be writing it.
            try:
                data = json.loads((folder / "run.json").read_text())
            except (OSError, ValueError) as error:
                return self._broken(
                    run_id, folder, f"{folder / 'run.json'} cannot be read: {error}"
                )
            try:
                records = list(Journal(folder / "journal.jsonl").read())
            except (OSError, ValueError) as error:
                path = folder / "journal.jsonl"
                return self._broken(run_id, folder, f"{path} cannot be read: {error}")
            if records and records[-1].get("type") == "run.finished":
                completed = self._complete_run_json(run_id, folder, data, records[-1])
                if completed is not None:
                    return completed
            if not records or records[0].get("type") != "run.started":
                what = "is empty" if not records else "does not start with a run.started record"
                return self._broken(run_id, folder, f"{folder / 'journal.jsonl'} {what}")
            registry = self._registry_with(driver_objects)
            dry_run = bool(data.get("dry_run"))
            planned = self._plan(
                data["feature"], records[0].get("inputs", {}), registry, dry_run, data.get("sample")
            )
            if planned.plan is None or planned.problems:
                return Run(run_id, folder, "invalid", 2, problems=planned.problems)
            built = planned.plan
            return self._drive(
                built,
                registry,
                store,
                executor,
                driver_objects,
                console,
                self.wait or "exit",
                lambda rt: resume_run(built, records, rt, force, rerun_interrupted),
                dry_run,
                lock,
                stop=stop,
                rerun_of=data.get("rerun_of"),
            )
        finally:
            lock.release()

    @staticmethod
    def _complete_run_json(
        run_id: str, folder: Path, data: dict[str, Any], closing: dict[str, Any]
    ) -> Run | None:
        """The engine stopped between the journal's `run.finished` and the write of
        `run.json`: finish that write from the journal. None when `run.json` is final."""
        if data.get("status") == closing.get("status"):
            return None
        data.update(
            status=closing["status"],
            exit_status=closing["exit_status"],
            finished=closing["ts"],
            failure=closing.get("failure"),
            metrics=closing.get("metrics", {}),
            path=closing.get("path", data.get("path", [])),
        )
        if closing.get("reason") is not None:
            data["reason"] = closing["reason"]
        data.pop("waiting", None)
        data.pop("stopped", None)
        (folder / "run.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        failure = closing.get("failure")
        return Run(
            run_id,
            folder,
            closing["status"],
            closing["exit_status"],
            tuple(data["path"]),
            failure=from_json(Failure, failure) if failure else None,
        )

    @staticmethod
    def _broken(run_id: str, folder: Path, message: str) -> Run:
        problem = Problem(
            "R006",
            message,
            hint="The run cannot be resumed; start a new run with skein run.",
        )
        return Run(run_id, folder, "invalid", 2, problems=(problem,))

    def clear_cache(self) -> Path | None:
        """Remove `<runs>/.cache/` (`skein cache clear`). Returns the folder removed, or None
        when there was none."""
        folder = self.runs_dir() / ".cache"
        if not folder.is_dir():
            return None
        shutil.rmtree(folder)
        return folder

    def runs_dir(self) -> Path:
        runs = Path(self.runs or self.config.store_url.removeprefix("file://"))
        return runs if runs.is_absolute() else Path(self.root) / runs

    def list_runs(self, status: str | None = None) -> list[dict[str, Any]]:
        """Every run in the run store, oldest first: id, feature, status, started, waiting for."""
        found = []
        folder = self.runs_dir()
        for path in sorted(folder.glob("*/run.json")) if folder.is_dir() else []:
            try:
                data = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if status is not None and data.get("status") != status:
                continue
            waiting = data.get("waiting") or {}
            found.append(
                {
                    "id": data.get("id", path.parent.name),
                    "feature": data.get("feature"),
                    "status": data.get("status"),
                    "started": data.get("started"),
                    "waiting_for": waiting.get("text"),
                    "deadline": waiting.get("deadline"),
                }
            )
        return found

    def show(
        self, run_id: str = "last", stop: str | None = None, pass_: int | None = None
    ) -> Shown:
        """What a run did, or with a stop everything about one line of it (docs/21 ·
        `skein show`). Reads the run store only and takes no lock. The stop is resolved
        against the run's own `plan.json`. Raises `ValueError` for an unknown run or an
        empty run store, and for a stop that names no line of the run."""
        if run_id == "last":
            found = self.last_run()
            if found is None:
                raise ValueError(f"no runs in {self.runs_dir()}")
            run_id = found
        folder = self.runs_dir() / run_id
        if not (folder / "run.json").is_file():
            raise ValueError(f"no run {run_id!r} in {self.runs_dir()}")
        line: int | None = None
        try:
            if stop is not None:
                resolved = resolve_stop(plan_of(folder), stop)
                if isinstance(resolved, Problem):
                    raise ValueError(f"{resolved.code} {resolved.message}")
                line = resolved[0]
            return read_run(folder, line, pass_, self._step_files())
        except (OSError, KeyError) as error:
            raise ValueError(f"run {run_id} cannot be read: {error}") from None

    def _step_files(self) -> dict[str, str]:
        """The project's step files by the module name their steps' ids carry."""
        root = Path(self.root)
        found: dict[str, str] = {}
        for entry in self.config.step_sources:
            if entry.endswith("/") or (root / entry).is_dir():
                found.update(project_step_files(root / entry, root))
        return found

    def last_run(self) -> str | None:
        """The newest run in the run store, by id (`last`)."""
        folder = self.runs_dir()
        found = sorted(p.parent.name for p in folder.glob("*/run.json")) if folder.is_dir() else []
        return found[-1] if found else None

    def rerun(
        self,
        run_id: str,
        frm: str,
        *,
        stop: Stop | None = None,
        cache: bool | None = None,
        console: Console | None = None,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
    ) -> Run:
        """A new run that reuses `run_id` up to the first time the line `frm` started, and
        runs the feature as it is now from that line (docs/21 · `skein rerun`). The old run
        is not changed. `run_id` may be `last`."""
        if run_id == "last":
            run_id = self.last_run() or ""
        old_dir = self.runs_dir() / run_id
        if not run_id or not (old_dir / "run.json").is_file():
            problem = Problem("R001", f"no run {run_id!r} in {self.runs_dir()}")
            return Run(run_id or None, None, "invalid", 2, problems=(problem,))
        old_store = open_store(f"file://{self.runs_dir()}", run_id)
        old_lock = RunLock(RunLayout(run_id, old_store))
        try:
            old_lock.acquire()
        except RunLocked:
            problem = Problem("R002", f"run {run_id} is locked", hint="Wait for it to finish.")
            return Run(run_id, old_dir, "invalid", 2, problems=(problem,))
        new_lock: RunLock | None = None
        try:
            prepared = self._prepare_rerun(run_id, old_dir, frm, driver_objects)
            if isinstance(prepared, Run):
                return prepared
            built, registry = prepared.plan, prepared.registry
            new_id = new_run_id()
            store = open_store(f"file://{self.runs_dir()}", new_id)
            new_lock = RunLock(RunLayout(new_id, store))
            new_lock.acquire()
            # The folder has no run.json until the copy is done: `skein runs` ignores it.
            copy_prefix(old_store, store, prepared.records, prepared.cut)
        finally:
            old_lock.release()

        def setup(rt: EngineRuntime) -> RunState:
            store.write_bytes(
                rt.layout.plan_json,
                (json.dumps(to_json(built), ensure_ascii=False) + "\n").encode(),
            )
            # The copied journal, with job ids in the new run's id.
            copied = list(Journal(rt.layout.journal, store).read())
            rt.kept_from = run_id  # the line before the cut was decided in the old run
            state = resume_run(built, copied, rt)
            controller.write_run_json(rt, state, "running", None)
            return state

        try:
            return self._drive(
                built,
                registry,
                store,
                executor,
                driver_objects,
                console,
                self.wait or self.config.wait,
                setup,
                prepared.dry_run,
                new_lock,
                cache=self.config.cache if cache is None else cache,
                stop=stop,
                rerun_of=prepared.rerun_of,
            )
        finally:
            new_lock.release()

    def _prepare_rerun(
        self,
        run_id: str,
        folder: Path,
        frm: str,
        driver_objects: Mapping[str, Driver] | None,
    ) -> _Rerun | Run:
        """Check the old run and the new plan; the records to copy, with the new plan hash."""

        def refused(code: str, message: str, hint: str | None = None) -> Run:
            problem = Problem(code, message, hint=hint)
            return Run(None, None, "invalid", 2, problems=(problem,))

        try:
            data = json.loads((folder / "run.json").read_text())
            records = list(Journal(folder / "journal.jsonl").read())
            old_plan = json.loads((folder / "plan.json").read_text())
        except (OSError, ValueError) as error:
            return refused("R006", f"run {run_id} cannot be read: {error}")
        if data.get("status") not in ("passed", "failed", "skipped", "paused"):
            return refused("R003", f"run {run_id} is running", "Wait for it, or resume it.")
        old = old_line_hashes(old_plan)
        if old is None:
            return refused(
                "R003",
                f"run {run_id} was made by skein before 0.3.0; start a new run",
                "Its plan.json has no line hashes, so its lines cannot be compared.",
            )
        registry = self._registry_with(driver_objects)
        inputs = records[0].get("inputs", {}) if records else {}
        planned = self._plan(
            data["feature"], inputs, registry, bool(data.get("dry_run")), data.get("sample")
        )
        if planned.plan is None or planned.problems:
            return Run(None, None, "invalid", 2, problems=planned.problems)
        built = planned.plan
        try:
            source: str | None = planned.path.read_text()
        except (OSError, UnicodeError):
            source = None
        found = resolve_stop(built, frm, source)
        if isinstance(found, Problem):
            return Run(None, None, "invalid", 2, problems=(found,))
        line, key = found
        if built.start is not None and built.start.line.location.line == line:
            return refused("R003", f"line {line} is the START line; start a new run")
        cut = cut_index(records, line)
        if cut is None:
            return refused("R003", f"line {line} did not run in {run_id}")
        changed = check_prefix(records[:cut], old, built, run_id)
        if changed is not None:
            return Run(None, None, "invalid", 2, problems=(changed,))
        copied = [dict(record) for record in records[:cut]]
        copied[0]["plan_hash"] = built.hash  # resume of the new run compares with its plan
        # The new run's time starts now; the copied lines keep their own times.
        copied[0]["ts"] = datetime.now(UTC).isoformat()
        rerun_of = {"run": run_id, "from": {"line": line, "key": key}}
        return _Rerun(
            built,
            registry,
            copied,
            int(records[cut]["execution"]),
            bool(data.get("dry_run")),
            rerun_of,
        )

    def resolve_stop(
        self,
        text: str,
        feature: str | Path | None = None,
        run_id: str | None = None,
        inputs: Mapping[str, Any] | None = None,
    ) -> tuple[int, str | None] | Problem:
        """The line number and key a stop names (docs/21 · Stops), or the problem: against a
        feature file as it is now, or against the feature of a run with that run's inputs."""
        if run_id is not None:
            folder = self.runs_dir() / run_id
            try:
                data = json.loads((folder / "run.json").read_text())
                first = next(iter(Journal(folder / "journal.jsonl").read()), {})
            except (OSError, ValueError) as error:
                return Problem("R001", f"run {run_id} cannot be read: {error}")
            feature, inputs = data["feature"], first.get("inputs", {})
        if feature is None:
            raise ValueError("give a feature or a run id")
        planned = self.plan(feature, inputs)
        if planned.plan is None:
            return planned.problems[0] if planned.problems else Problem("P005", "no plan")
        try:
            source = planned.path.read_text()
        except (OSError, UnicodeError):
            source = None
        return resolve_stop(planned.plan, text, source)

    def _drive(
        self,
        built: Plan,
        registry: Registry,
        store: DirectoryStore,
        executor: Executor | str | None,
        driver_objects: Mapping[str, Driver] | None,
        console: Console | None,
        wait_mode: str,
        setup: Callable[[EngineRuntime], RunState],
        dry_run: bool = False,
        held: RunLock | None = None,
        cache: bool | None = None,
        stop: Stop | None = None,
        rerun_of: dict[str, Any] | None = None,
    ) -> Run:
        """Run the controller on a new or rebuilt state, under the run's lock (`held` when
        the caller has taken it already; the caller releases it)."""
        run_id = store.root.name
        layout = RunLayout(run_id, store)
        chosen = self._executors(executor, driver_objects)
        environment = self.environment
        for instance in chosen.values():
            if isinstance(instance, BaseExecutor):
                instance.environment = environment
        resolved = resolve_bindings(registry, used_bindings(built), environment, self.settings)
        log_settings, _ = resolve_log_service(registry, environment, self.settings)
        secrets = [
            *plan_secrets(built, registry),
            *(variable for found in resolved.values() for variable in found.secret_env.values()),
        ]
        masker = Masker(environment[name] for name in secrets if name in environment)
        if console is not None:
            console.mask = masker.mask
        state = RunState([], RunContext(run_id))
        status, exit_status = "failed", 4
        lock = held or RunLock(layout)
        if held is None:
            try:
                lock.acquire()
            except RunLocked as error:
                problem = Problem("R002", str(error), hint="Wait for the other engine to finish.")
                return Run(run_id, store.root, "invalid", 2, problems=(problem,))
        rt: EngineRuntime | None = None
        try:
            rt = EngineRuntime(
                built,
                registry,
                layout,
                chosen,
                console=console,
                mask=masker.mask,
                wait_mode=wait_mode,
                dry_run=dry_run,
                settings=resolved,
                log_settings=log_settings,
                cache=self.config.cache if cache is None else cache,
            )
            rt.stop, rt.rerun_of = stop, rerun_of
            state = setup(rt)
            status = controller.run(built, state, rt)
            exit_status = controller.EXIT_STATUS[status]
        except ResumeError as error:
            problem = Problem("R003", str(error), hint="Check the run with skein runs.")
            return Run(run_id, store.root, "invalid", 2, problems=(problem,))
        except KeyboardInterrupt:
            status, exit_status = "failed", 1
            state.failed = True
            state.failure = Failure("interrupted", "stopped by Ctrl-C")
            if rt is not None:
                with suppress(Exception):
                    rt.interrupt()
                # No run.finished record: the run stays resumable.
                with suppress(Exception):
                    controller.write_run_json(rt, state, status, exit_status)
        except Exception:
            # The engine itself failed: keep the run inspectable, report exit status 4.
            with suppress(Exception):
                append_log(store, layout.core_log, traceback.format_exc(), masker.mask)
            if rt is not None:
                with suppress(Exception):
                    controller.write_run_json(rt, state, status, exit_status)
        finally:
            if rt is not None:
                rt.close_log()
            if held is None:
                lock.release()
        run = Run(
            run_id,
            store.root,
            status,
            exit_status,
            tuple(state.root.path),
            failure=state.failure,
            context=state.root,
            reason=state.skip_reason,
            log_file=rt.log_file if rt is not None else None,
            stopped=rt.stopped if rt is not None and status == "paused" else None,
        )
        if console is not None:
            console.summary(
                summary_lines(
                    status,
                    exit_status,
                    run.path,
                    len(run.executions),
                    rt.retries if rt else 0,
                    rt.metrics if rt else {},
                    str(store.root),
                    rt.warnings if rt else (),
                    state.skip_reason,
                    rt.dry_skipped if rt and dry_run else None,
                )
            )
        return run

    def _executors(
        self, executor: Executor | str | None, driver_objects: Mapping[str, Driver] | None
    ) -> dict[str, Executor]:
        if executor is None and driver_objects is None:
            return dict(self.registry.executors)
        chosen: Executor
        if executor is None or executor == "inline":
            chosen = InlineExecutor(dict(driver_objects or {}))
        elif isinstance(executor, str):
            if driver_objects is not None:
                raise ValueError("driver objects need the inline executor")
            if executor not in self.registry.executor_types:
                raise ValueError(f"unknown executor type {executor!r}")
            chosen = self.registry.executor_types[executor]()
        else:
            chosen = executor
        # One chosen executor replaces every configured one for this run.
        return {name: chosen for name in self.registry.executors}

    def _registry_with(self, objects: Mapping[str, Driver] | None) -> Registry:
        """The registry with driver objects in place of their skein.toml bindings."""
        if not objects:
            return self.registry
        drivers = dict(self.config.drivers)
        contracts = dict(self.registry.contracts)
        for name, driver in objects.items():
            if not isinstance(driver, Driver):
                raise TypeError(f"driver object {name!r} must be a Driver")
            definition = type(driver).contract()
            contracts[name] = definition
            old = drivers.get(name)
            drivers[name] = DriverBinding(
                f"{type(driver).__module__}:{type(driver).__qualname__}",
                old.env_map if old else {},
                {},
                definition.name,
            )
        registry = copy.copy(self.registry)
        registry.config = dataclasses.replace(self.config, drivers=drivers)
        registry.contracts = contracts
        # An object that has its config keeps it; otherwise its class's schema applies.
        registry.settings = {
            **{n: d for n, d in self.registry.settings.items() if n not in objects},
            **{
                name: () if driver.config is not None else type(driver).settings()
                for name, driver in objects.items()
            },
        }
        return registry

    def input_values(self, inputs: Mapping[str, Any] | None = None) -> dict[str, Any]:
        environment = self.environment
        values = {
            name: environment[variable]
            for name, variable in self.config.inputs_env.items()
            if variable in environment
        }
        values.update(inputs or {})
        return values

    def features(self, folder: str | Path | None = None) -> list[Path]:
        where = Path(folder) if folder else Path(self.root) / self.config.features
        if not where.is_absolute():
            where = Path(self.root) / where
        if where.is_file():
            return [where]
        return sorted(where.rglob("*.feature"))

    def check(self, folder: str | Path | None = None, strict: bool = False) -> list[Problem]:
        problems = self.problems
        features = self.features(folder)
        if not features:
            where = Path(self.root) / (folder or self.config.features)
            problems.append(
                Problem(
                    "P005",
                    "no feature files found",
                    Location(str(where), 1),
                    "Give an existing feature file or folder.",
                )
            )
        for feature in features:
            result = self.plan(feature)
            # Checking a feature lists required run inputs but does not require run values.
            problems += [p for p in result.problems if p.code != "P012" and p not in self.problems]
            if result.plan is not None:
                try:
                    problems += check_lock(
                        self.root,
                        self.feature_key(feature),
                        result.lines,
                        self.steps_of(result.plan),
                    )
                except (OSError, ValueError) as error:
                    problems.append(
                        Problem(
                            "P023",
                            f"cannot read skein.lock: {error}",
                            Location(str(Path(self.root) / "skein.lock"), 1),
                            "Correct skein.lock or regenerate it.",
                        )
                    )
        if strict:
            problems += check_step_imports(self.source_files())
        return problems

    def source_files(self) -> Sequence[Path]:
        return sorted(
            {Path(step.source_file) for step in self.registry.sources.all() if step.source_file}
        )

    def catalog(self) -> list[dict[str, Any]]:
        return self.registry.catalog()

    def config_report(self, address: str | None = None) -> ConfigReport:
        """Every setting of a binding (`model` or `drivers.model`) or of the log service
        (`services.log`), with its value and where it came from. Without an address: all.
        Raises `ValueError` for a name the project does not have."""
        environment = self.environment
        known = [*self.config.drivers, LOG_ADDRESS]
        wanted = known
        if address is not None:
            name = address.removeprefix("drivers.")
            if name not in known:
                raise ValueError(
                    f"no driver binding or service named {address!r}; "
                    f"known: {', '.join(f'drivers.{n}' if n != LOG_ADDRESS else n for n in known)}"
                )
            wanted = [name]
        entries: list[ConfigEntry] = []
        problems: list[Problem] = []
        for name in wanted:
            if name == LOG_ADDRESS:
                defs = settings_defs(LogSettings)
                _, found = resolve_log_service(self.registry, environment, self.settings)
                where = LOG_ADDRESS
            else:
                defs = self.registry.settings.get(name, ())
                found = resolve_binding(self.registry, name, environment, self.settings)
                where = f"drivers.{name}"
            problems += found.problems
            entries += _config_entries(where, defs, found, environment)
        return ConfigReport(tuple(entries), tuple(problems))

    def describe(self, text: str) -> Description:
        """One step by its name or id, or the step a feature line matches and how each
        parameter of that line is bound."""
        entries = self.catalog()
        found = next((e for e in entries if text in (e["name"], e["id"])), None)
        if found is not None:
            return Description(found)
        with tempfile.TemporaryDirectory(prefix="skein-describe-") as folder:
            result = self.plan(_line_feature(text, Path(folder)))
            bound = result.lines[0] if result.lines else None
            if bound is None or bound.step_id is None:
                # The one-line feature is gone after this call; its location means nothing.
                problems = tuple(
                    dataclasses.replace(p, location=None)
                    for p in result.problems
                    if p not in self.problems
                )
                return Description(None, problems=problems or (_no_step(text),))
        entry = next(e for e in entries if e["id"] == bound.step_id)
        bindings = {name: binding_text(value) for name, value in bound.params.items()}
        return Description(entry, bindings)

    def step(
        self,
        text: str,
        inputs: Mapping[str, Any] | None = None,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
        console: Console | None = None,
    ) -> Run:
        """Run one feature line alone, wrapped in a one-line feature. It may read only
        `input` and `config`."""
        path = _line_feature(text, self.runs_dir() / ".steps")
        planned = self._plan(path, inputs, self._registry_with(driver_objects))
        problems = [
            Problem(
                "P029",
                f"skein step reads only input and config, not {binding_text(reference)}",
                bound.line.location,
                "Give the value as --input instead.",
            )
            for bound in planned.lines
            for reference in line_references(bound)
            if reference.namespace not in ("input", "config")
        ]
        if problems:
            return Run(None, None, "invalid", 2, problems=tuple(problems))
        return self.run(path, inputs, executor, driver_objects, console)

    def feature_key(self, path: Path) -> str:
        return str(path.relative_to(self.root)) if path.is_relative_to(self.root) else str(path)

    def lock(self, result: PlanResult) -> Path:
        if result.plan is None or result.problems:
            raise ValueError("cannot lock an invalid plan")
        return write_lock(
            self.root,
            self.feature_key(result.path),
            entries_of(result.lines, self.steps_of(result.plan)),
        )

    def steps_of(self, built: Plan) -> dict[str, StepDef]:
        return steps_of(built, self.registry)


@dataclass(frozen=True)
class _Rerun:
    """What `Skein.rerun` checked: the new plan, the records to copy and where to cut."""

    plan: Plan
    registry: Registry
    records: list[dict[str, Any]]
    cut: int  # the execution number of the cut line; earlier step folders are copied
    dry_run: bool
    rerun_of: dict[str, Any]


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


def _line_feature(text: str, folder: Path) -> Path:
    """A feature with one scenario of one line, in `folder`, named after the line."""
    folder.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(text.encode()).hexdigest()[:12]
    path = folder / f"step-{name}.feature"
    path.write_text(f"FEATURE: skein step\n  {text.strip()}\n")
    return path


def _no_step(text: str) -> Problem:
    return Problem(
        "P002",
        f"no step is named {text!r} and no step matches it as a line",
        hint="Give a step name from skein list steps, or a line with its keyword.",
    )


def plan_secrets(plan: Plan, registry: Registry) -> list[str]:
    """Every secret variable a line of the plan reads, after a binding's env map."""
    found: list[str] = []
    steps = {step.id: step for step in registry.sources.all()}
    for line in plan.lines:
        step = steps.get(line.step_id or "")
        if step is not None:
            found += [d.split(":")[0] for d in step.env if d.endswith(":secret")]
        for binding_name in line.drivers.values():
            contract = registry.contracts.get(binding_name)
            binding = registry.config.drivers.get(binding_name)
            for declared in contract.env if contract else ():
                if declared.endswith(":secret"):
                    name = declared.split(":")[0]
                    found.append(binding.env_map.get(name, name) if binding else name)
    return list(dict.fromkeys(found))
