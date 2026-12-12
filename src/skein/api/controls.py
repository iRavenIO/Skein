"""The run controls of the Python API (docs/21): `rerun`, `show`, `last_run` and
`resolve_stop`. `Skein`'s methods of these names call the functions here."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.api.results import Run
from skein.engine import controller
from skein.engine.frames import RunState
from skein.engine.rerun import check_prefix, cut_index, old_line_hashes
from skein.engine.resume import resume_run
from skein.engine.runtime import EngineRuntime
from skein.model.controls import Stop
from skein.model.plan import Plan, Problem
from skein.model.protocols import Executor
from skein.model.serialize import to_json
from skein.planner.stops import resolve_stop as resolve_plan_stop
from skein.registry import Registry
from skein.sdk.driver import Driver
from skein.sdk.loading import project_step_files
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout, new_run_id
from skein.storage.lock import RunLock, RunLocked
from skein.storage.logs import Console
from skein.storage.prefix import copy_prefix
from skein.storage.show import Shown, plan_of, read_run
from skein.storage.store import open_store

if TYPE_CHECKING:
    from skein.api import Skein


@dataclass(frozen=True)
class _Rerun:
    """What `Skein.rerun` checked: the new plan, the records to copy and where to cut."""

    plan: Plan
    registry: Registry
    records: list[dict[str, Any]]
    cut: int  # the execution number of the cut line; earlier step folders are copied
    dry_run: bool
    rerun_of: dict[str, Any]


def show(
    sk: Skein, run_id: str = "last", stop: str | None = None, pass_: int | None = None
) -> Shown:
    """What a run did, or with a stop everything about one line of it (docs/21 ·
    `skein show`). Reads the run store only and takes no lock. The stop is resolved
    against the run's own `plan.json`. Raises `ValueError` for an unknown run or an
    empty run store, and for a stop that names no line of the run."""
    if run_id == "last":
        found = last_run(sk)
        if found is None:
            raise ValueError(f"no runs in {sk.runs_dir()}")
        run_id = found
    folder = sk.runs_dir() / run_id
    if not (folder / "run.json").is_file():
        raise ValueError(f"no run {run_id!r} in {sk.runs_dir()}")
    line: int | None = None
    try:
        if stop is not None:
            resolved = resolve_plan_stop(plan_of(folder), stop)
            if isinstance(resolved, Problem):
                raise ValueError(f"{resolved.code} {resolved.message}")
            line = resolved[0]
        return read_run(folder, line, pass_, step_files(sk))
    except (OSError, KeyError) as error:
        raise ValueError(f"run {run_id} cannot be read: {error}") from None


def step_files(sk: Skein) -> dict[str, str]:
    """The project's step files by the module name their steps' ids carry."""
    root = Path(sk.root)
    found: dict[str, str] = {}
    for entry in sk.config.step_sources:
        if entry.endswith("/") or (root / entry).is_dir():
            found.update(project_step_files(root / entry, root))
    return found


def last_run(sk: Skein) -> str | None:
    """The newest run in the run store, by id (`last`)."""
    folder = sk.runs_dir()
    found = sorted(p.parent.name for p in folder.glob("*/run.json")) if folder.is_dir() else []
    return found[-1] if found else None


def rerun(
    sk: Skein,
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
        run_id = last_run(sk) or ""
    old_dir = sk.runs_dir() / run_id
    if not run_id or not (old_dir / "run.json").is_file():
        problem = Problem("R001", f"no run {run_id!r} in {sk.runs_dir()}")
        return Run(run_id or None, None, "invalid", 2, problems=(problem,))
    old_store = open_store(f"file://{sk.runs_dir()}", run_id)
    old_lock = RunLock(RunLayout(run_id, old_store))
    try:
        old_lock.acquire()
    except RunLocked:
        problem = Problem("R002", f"run {run_id} is locked", hint="Wait for it to finish.")
        return Run(run_id, old_dir, "invalid", 2, problems=(problem,))
    new_lock: RunLock | None = None
    try:
        prepared = prepare_rerun(sk, run_id, old_dir, frm, driver_objects)
        if isinstance(prepared, Run):
            return prepared
        built, registry = prepared.plan, prepared.registry
        new_id = new_run_id()
        store = open_store(f"file://{sk.runs_dir()}", new_id)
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
        return sk._drive(
            built,
            registry,
            store,
            executor,
            driver_objects,
            console,
            sk.wait or sk.config.wait,
            setup,
            prepared.dry_run,
            new_lock,
            cache=sk.config.cache if cache is None else cache,
            stop=stop,
            rerun_of=prepared.rerun_of,
        )
    finally:
        new_lock.release()


def prepare_rerun(
    sk: Skein,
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
    registry = sk._registry_with(driver_objects)
    inputs = records[0].get("inputs", {}) if records else {}
    planned = sk._plan(
        data["feature"], inputs, registry, bool(data.get("dry_run")), data.get("sample")
    )
    if planned.plan is None or planned.problems:
        return Run(None, None, "invalid", 2, problems=planned.problems)
    built = planned.plan
    try:
        source: str | None = planned.path.read_text()
    except (OSError, UnicodeError):
        source = None
    found = resolve_plan_stop(built, frm, source)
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
    sk: Skein,
    text: str,
    feature: str | Path | None = None,
    run_id: str | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> tuple[int, str | None] | Problem:
    """The line number and key a stop names (docs/21 · Stops), or the problem: against a
    feature file as it is now, or against the feature of a run with that run's inputs."""
    if run_id is not None:
        folder = sk.runs_dir() / run_id
        try:
            data = json.loads((folder / "run.json").read_text())
            first = next(iter(Journal(folder / "journal.jsonl").read()), {})
        except (OSError, ValueError) as error:
            return Problem("R001", f"run {run_id} cannot be read: {error}")
        feature, inputs = data["feature"], first.get("inputs", {})
    if feature is None:
        raise ValueError("give a feature or a run id")
    planned = sk.plan(feature, inputs)
    if planned.plan is None:
        return planned.problems[0] if planned.problems else Problem("P005", "no plan")
    try:
        source = planned.path.read_text()
    except (OSError, UnicodeError):
        source = None
    return resolve_plan_stop(planned.plan, text, source)
