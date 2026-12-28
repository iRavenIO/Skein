"""`skein run --on <instance>`: the engine as a job (docs/16 · The engine as a job). This side
plans, puts what the run needs into the store, submits one job and may follow it."""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Mapping
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.api.engine_needs import CANNOT, Needs, elsewhere, needs_of, on_instance, usable
from skein.api.fetching import context_of, refresh
from skein.api.placing import placed
from skein.api.results import Run
from skein.api.starting import inputs_to_stage, listed_inputs, origin_of
from skein.builtin.engine import run as engine_step
from skein.engine import snapshot
from skein.engine.beside import Beside, built_in_job, next_folder
from skein.engine.runtime import access_of, store_options
from skein.engine.staging import Staging
from skein.env.masking import Masker
from skein.env.settings import Resolved
from skein.executors.base import BaseExecutor
from skein.model.controls import Stop
from skein.model.job import RunInfo
from skein.model.plan import Problem, every_line
from skein.model.protocols import Executor, Handle
from skein.model.result import Failure, Result
from skein.model.serialize import to_json
from skein.registry.settings import resolve_log_service
from skein.storage.layout import RunLayout
from skein.storage.logs import Console
from skein.storage.project_archive import lock_hash
from skein.storage.store import DirectoryStore

if TYPE_CHECKING:
    from skein.api.planning import Planning
    from skein.api.results import PlanResult

FOLDER = "engine"
TIMEOUT_S = 30 * 86400.0  # a run may wait for days
TURN_S = 1.0


class EngineJob:
    """One job that is an engine: what it needs in the store, its submission and its end."""

    def __init__(self, sk: Planning, on: str, store: DirectoryStore, console: Console | None):
        self.sk, self.on, self.store, self.console = sk, on, store, console
        self.executor: Executor = sk._executors(None, None)[on]
        self.run_id = store.root.name
        root = str(sk.registry.root)
        self.info = RunInfo(self.run_id, root, store.url, store_options(store))
        self.beside = Beside(store, self.info, sk.environment)
        self.handle: Handle | None = None

    def submit(self, command: dict[str, Any], needs: Needs) -> None:
        """Put the project into the store and start the job."""
        project = Path(self.sk.registry.root)
        mode = snapshot.mode_of(self.executor)
        key = None
        if mode == "snapshot":
            log = resolve_log_service(self.sk.registry, self.sk.environment)[0]
            key = snapshot.archive(self.beside, project, [self.sk.runs_dir()], log)["key"]
        folder = next_folder(self.store, FOLDER)
        number = int(folder.rpartition("/")[2])
        job = built_in_job(
            self.run_id, engine_step, folder, number, {"command": command}, TIMEOUT_S
        )
        config = self.executor.config if isinstance(self.executor, BaseExecutor) else None
        job.options.update(
            executor=self.on,
            store={"url": self.store.url, "access": access_of(self.executor)},
            project={"mode": mode, "snapshot": key, "lock_hash": lock_hash(project)},
            settings=dict(config.options) if config is not None else {},
        )
        job = dataclasses.replace(
            job, env={name: name for name in needs.names}, secret_names=list(needs.secrets)
        )
        if isinstance(self.executor, BaseExecutor):
            self.executor.run_store = self.store
        self.executor.prepare(self.info)
        self.handle = self.executor.submit(job)

    def stage(self, planned: PlanResult) -> None:
        """Put every local input into the store: the engine finds none of them."""
        assert planned.plan is not None
        registry, config = self.sk.registry, self.sk.config.config
        everywhere = {line.executor for line in every_line(planned.plan.lines) if line.executor}
        staging = Staging(self.store, registry.root, self.beside)
        paths = inputs_to_stage(planned.plan, registry, config, planned.inputs, everywhere)
        more = listed_inputs(planned.plan, registry, config, planned.inputs)
        staging.send([*paths, *more, *staging.local(planned.inputs)])

    def follow(self) -> Run:
        """Wait until the job ends. The run of its engine."""
        assert self.handle is not None
        shown = None
        while (found := self.executor.wait_any([self.handle], TURN_S)) is None:
            status = self._state().get("status")
            if status != shown and self.console is not None:
                self.console.engine(f"run {self.run_id}: {status}")
            shown = status
        if self.console is not None:
            logs = list(self.executor.logs(self.handle))
            self.console.step_lines(FOLDER, logs, root=Path(self.sk.registry.root))
        return self.ended(found[1])

    def _state(self) -> dict[str, Any]:
        """The newest `run.json`. A store that does not answer once is asked again later."""
        with suppress(OSError, ValueError, KeyError):
            assert self.store.shared is not None
            data = json.loads(self.store.shared.get(f"{self.run_id}/run.json"))
            return data if isinstance(data, dict) else {}
        return {}

    def ended(self, result: Result) -> Run:
        refresh(self.sk, self.run_id)
        data = json.loads((self.store.root / "run.json").read_text(encoding="utf-8"))
        status, exit_status = str(data["status"]), data.get("exit_status")
        if result.code != 0 or status in ("submitted", "running") or exit_status is None:
            what = result.message or f"it left the run {status}"
            message = f"the job of the engine on {self.on} ended: {what}"
            if status == "submitted":
                write_state(self.store, {**data, **failed(message)})
            return Run(self.run_id, self.store.root, "failed", 4, failure=Failure("error", message))
        failure = data.get("failure")
        return Run(
            self.run_id,
            self.store.root,
            status,
            exit_status,
            tuple(data.get("path", ())),
            failure=Failure(**failure) if failure else None,
            context=context_of(self.store.root),
            reason=data.get("reason"),
            stopped=data.get("stopped"),
            settled=data.get("settled", []),
        )


def write_state(store: DirectoryStore, data: dict[str, Any]) -> None:
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    store.write_bytes("run.json", text.encode())


def failed(message: str) -> dict[str, Any]:
    """The part of `run.json` of a run whose engine never began."""
    now = datetime.now(UTC).isoformat()
    failure = to_json(Failure("error", message))
    return {"status": "failed", "exit_status": 4, "finished": now, "failure": failure}


def run_on(
    sk: Planning,
    on: str,
    path: str | Path,
    inputs: Mapping[str, Any] | None,
    console: Console | None,
    follow: bool,
    stop: Stop | None,
    reached: Any,
    dry_run: bool = False,
    sample: int | None = None,
    **options: Any,
) -> Run:
    """Start a run whose engine is a job on the instance `on`."""
    wrong = usable(sk, on)
    if wrong is not None:
        return Run(None, None, "invalid", 2, problems=(wrong, *sk.problems))
    chosen = sk._executors(None, None)
    places = elsewhere(chosen)
    planned = sk._plan(path, inputs, sk.registry, dry_run, sample, executors=places, on=on)
    if planned.plan is None:
        return Run(None, None, "invalid", 2, problems=planned.problems)
    there = on_instance(sk, planned.plan, on)
    found = placed(sk, there, sk.registry, chosen, reached(planned.plan))
    problems = [*planned.problems, *found.problems, *sk.store_problems()]
    origin = origin_of(sk, planned.plan)
    if origin.flow is None:
        text = f"--on {on}: the flow {path} is not in the project, and the engine gets only that"
        problems.append(Problem(CANNOT, text, None, "Put the flow into the flows folder."))
    if problems:
        return Run(None, None, "invalid", 2, problems=tuple(problems))
    built = planned.plan
    run_id = sk.claim_run()
    store = sk.open_run(run_id)
    layout = RunLayout(run_id, store)
    needs = needs_of(sk, planned, found.resolved, on)
    mask = Masker(_values(sk, needs)).mask
    now = datetime.now(UTC).isoformat()
    state: dict[str, Any] = {
        "id": run_id,
        "feature": built.feature.location.file,
        "status": "submitted",
        "exit_status": None,
        "path": [],
        "started": now,
        "finished": now,
        "metrics": {},
        "dry_run": dry_run,
        "sample": sample,
        "failure": None,
        "on": on,
        "origin": origin.to_json(),
    }
    command = {
        **common(sk, on, stop, options),
        "action": "run",
        "feature": built.feature.location.file,
        "origin": origin.to_json(),
        "plan_hash": built.hash,
        "inputs": planned.inputs,
        "inputs_resolved": planned.inputs_resolved,
        "dry_run": dry_run,
        "sample": sample,
    }
    try:
        write_state(store, state)
        plan_text = json.dumps(to_json(built), ensure_ascii=False) + "\n"
        store.write_bytes(layout.plan_json, plan_text.encode())
        job = EngineJob(sk, on, store, console)
        job.stage(planned)
        job.submit(command, needs)
    except Exception as error:
        message = mask(f"the engine cannot be started on {on}: {error}")
        with suppress(Exception):
            write_state(store, {**state, **failed(message)})
        if console is not None:
            console.engine(message)
        return Run(run_id, store.root, "failed", 4, failure=Failure("error", message))
    return finish(job, console, follow)


def common(sk: Planning, on: str, stop: Stop | None, options: Mapping[str, Any]) -> dict[str, Any]:
    """What every engine job is told."""
    return {
        "on": on,
        "drivers": dict(sk.drivers or {}),
        "wait": sk.wait,
        "stop": None if stop is None else to_json(stop),
        "options": dict(options),
    }


def resume_on(
    sk: Planning,
    on: str,
    store: DirectoryStore,
    planned: PlanResult,
    resolved: Mapping[str, Resolved],
    console: Console | None,
    follow: bool,
    stop: Stop | None,
    options: Mapping[str, Any],
) -> Run:
    """Go on with a run by an engine that is a job on `on`. Its `run.json` stays as it is until
    that engine begins."""
    assert planned.plan is not None
    needs = needs_of(sk, planned, resolved, on)
    origin = origin_of(sk, planned.plan).to_json()
    command = {**common(sk, on, stop, options), "action": "resume", "origin": origin}
    try:
        job = EngineJob(sk, on, store, console)
        job.stage(planned)
        job.submit(command, needs)
    except Exception as error:
        mask = Masker(_values(sk, needs)).mask
        message = mask(f"the engine cannot be started on {on}: {error}")
        if console is not None:
            console.engine(message)
        failure = Failure("error", message)
        return Run(store.root.name, store.root, "failed", 4, failure=failure)
    return finish(job, console, follow)


def finish(job: EngineJob, console: Console | None, follow: bool) -> Run:
    """Say which run it is, and follow it when that was asked."""
    if console is not None:
        console.engine(f"run {job.run_id}: submitted to {job.on}")
    if not follow:
        return Run(job.run_id, job.store.root, "submitted", 0)
    try:
        return job.follow()
    except KeyboardInterrupt:
        if console is not None:
            console.engine(f"run {job.run_id} goes on; see it with: skein show {job.run_id}")
        return Run(job.run_id, job.store.root, "submitted", 1)


def _values(sk: Planning, needs: Needs) -> list[str]:
    environment = sk.environment
    named = [environment[name] for name in needs.secrets if name in environment]
    return [*named, *sk.store_secrets()]
