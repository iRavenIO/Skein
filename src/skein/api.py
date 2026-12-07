"""The Skein class: the Python API."""

from __future__ import annotations

import json
import os
import traceback
from collections.abc import Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from skein.engine import controller
from skein.engine.frames import RunState
from skein.engine.runtime import EngineRuntime
from skein.env.config import load_config
from skein.executors.inline import InlineExecutor
from skein.model.context import RunContext
from skein.model.definitions import StepDef
from skein.model.feature import Location
from skein.model.plan import BoundLine, Plan, Problem
from skein.model.protocols import Executor
from skein.model.result import Failure
from skein.model.serialize import to_json
from skein.planner.lock import check_lock, entries_of, write_lock
from skein.planner.plan import plan as plan_feature
from skein.planner.plan import steps_of
from skein.planner.validation import check_step_imports
from skein.registry import Registry
from skein.sdk.driver import Driver
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout, new_run_id
from skein.storage.lock import RunLock
from skein.storage.logs import append_log
from skein.storage.store import open_store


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

    def outputs(self, ref: str) -> dict[str, Any]:
        """The committed outputs of one reference name."""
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
                    "outputs": None,
                }
            elif record["type"] in ("attempt.started", "attempt.finished"):
                _, execution, phase, attempt = record["job_id"].rsplit("/", 3)
                attempts = found[int(execution)]["attempts"]
                entry = next((a for a in attempts if a["job_id"] == record["job_id"]), None)
                if entry is None:
                    entry = {
                        "job_id": record["job_id"],
                        "phase": phase,
                        "attempt": int(attempt),
                        "result": None,
                    }
                    attempts.append(entry)
                if record["type"] == "attempt.finished":
                    entry["result"] = record["result"]
            elif record["type"] == "commit" and found:
                found[max(found)]["outputs"] = record["outputs"]
        return list(found.values())


@dataclass
class Skein:
    """A project: its configuration, its steps and drivers, and its features."""

    root: str | Path = "."
    # Read from T6.1 on, together with --env; until then values come from the shell.
    env_file: str | Path | None = None
    registry: Registry = field(init=False)

    def __post_init__(self) -> None:
        self.root = Path(self.root).resolve()
        self.config = load_config(self.root)
        self.registry = Registry(self.config, self.root)

    @property
    def problems(self) -> list[Problem]:
        """Problems of the project itself: its configuration and its step sources."""
        return list(self.registry.problems)

    @property
    def environment(self) -> dict[str, str]:
        return {**self.config.env_defaults, **os.environ}

    def plan(self, path: str | Path, inputs: Mapping[str, Any] | None = None) -> PlanResult:
        feature = Path(path)
        if not feature.is_absolute():
            feature = Path(self.root) / feature
        built, problems = plan_feature(
            feature,
            self.registry,
            self.input_values(inputs),
            self.environment,
            self.config,
            self.root,
        )
        return PlanResult(feature, built, tuple(self.problems + problems))

    def run(
        self,
        path: str | Path,
        inputs: Mapping[str, Any] | None = None,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
    ) -> Run:
        planned = self.plan(path, inputs)
        if planned.plan is None or planned.problems:
            return Run(None, None, "invalid", 2, problems=planned.problems)
        built = planned.plan
        run_id = new_run_id()
        url = self.config.store_url.removeprefix("file://")
        store = open_store(f"file://{Path(self.root) / url}", run_id)
        layout = RunLayout(run_id, store)
        chosen = self._executors(executor, driver_objects)
        root = RunContext(
            run_id,
            inputs=self.input_values(inputs),
            config=self.config.config,
            path=[built.entry],
        )
        state = RunState([], root)
        status, exit_status = "failed", 4
        with RunLock(layout):
            rt: EngineRuntime | None = None
            try:
                store.write_bytes(
                    layout.plan_json,
                    (json.dumps(to_json(built), ensure_ascii=False) + "\n").encode(),
                )
                rt = EngineRuntime(built, self.registry, layout, chosen)
                status = controller.run(built, state, rt)
                exit_status = controller.EXIT_STATUS[status]
            except Exception:
                # The engine itself failed: keep the run inspectable, report exit status 4.
                with suppress(Exception):
                    append_log(store, layout.core_log, traceback.format_exc())
                if rt is not None:
                    with suppress(Exception):
                        controller.write_run_json(rt, state, status, exit_status)
        return Run(
            run_id,
            store.root,
            status,
            exit_status,
            tuple(state.root.path),
            failure=state.failure,
            context=state.root,
        )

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

    def input_values(self, inputs: Mapping[str, Any] | None = None) -> dict[str, Any]:
        values = {
            name: self.environment[variable]
            for name, variable in self.config.inputs_env.items()
            if variable in self.environment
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
