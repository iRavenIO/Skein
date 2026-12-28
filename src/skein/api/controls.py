"""The run controls of the Python API (docs/21): `rerun`, `show`, `last_run` and
`resolve_stop`. `Skein`'s methods of these names call the functions here."""

from __future__ import annotations

import json
from collections.abc import Mapping
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.api.fetching import refresh, run_ids, step_files
from skein.api.placing import placed
from skein.api.results import Run
from skein.api.starting import copied_start, refused, store_failed
from skein.api.stopping import cut_line as cut_line
from skein.api.stopping import open_lines
from skein.api.stopping import reached_after as reached_after
from skein.api.stopping import resolve_stop as resolve_stop
from skein.engine import controller
from skein.engine.frames import RunState
from skein.engine.rerun import (
    check_prefix,
    cut_index,
    first_execution,
    in_parallel,
    old_line_hashes,
)
from skein.engine.resume import resume_run
from skein.engine.runtime import EngineRuntime
from skein.env.settings import Resolved
from skein.model.controls import Stop
from skein.model.plan import Plan, Problem, step_shapes
from skein.model.protocols import Executor
from skein.model.serialize import to_json
from skein.model.stores import StoreError
from skein.planner.reach import reachable_lines
from skein.planner.stops import resolve_stop as resolve_plan_stop
from skein.registry import Registry
from skein.registry.remote import Remote
from skein.sdk.driver import Driver
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout, new_run_id
from skein.storage.lock import RunLock
from skein.storage.logs import Console
from skein.storage.mirror import MirroredStore
from skein.storage.segments import JournalError
from skein.storage.show import Shown, plan_of, read_run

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
    strict: bool
    inputs_resolved: dict[str, str]
    rerun_of: dict[str, Any]
    settings: dict[str, Resolved]
    remote: Remote | None = None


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
    unreached: list[Exception] = []
    try:
        folder = refresh(sk, run_id, unreached)
    except JournalError as error:  # to show a run, what is here will do
        folder = sk.runs_dir() / run_id
        if not (folder / "run.json").is_file():
            raise sk.store_error(error) from None
        if isinstance(error.__cause__, StoreError):
            unreached.append(error)
    if not (folder / "run.json").is_file():
        raise ValueError(f"no run {run_id!r} in {sk.runs_dir()}")
    line: int | None = None
    try:
        if stop is not None:
            resolved = resolve_plan_stop(plan_of(folder), stop)
            if isinstance(resolved, Problem):
                raise ValueError(f"{resolved.code} {resolved.message}")
            line = resolved[0]
        away = "" if sk.store_access() is None else f"{sk.store_url.rstrip('/')}/{run_id}"
        stored = partial(_stored, sk, run_id)
        shown = read_run(folder, line, pass_, step_files(sk, folder), away, stored)
        return replace(shown, unreached=bool(unreached))
    except (OSError, KeyError) as error:
        raise ValueError(f"run {run_id} cannot be read: {error}") from None


def _stored(sk: Skein, run_id: str, path: str) -> bool | None:
    """Whether the remote store has this file of the run; None when it does not answer."""
    try:
        store = sk.open_run(run_id)
        if not isinstance(store, MirroredStore):
            return False
        key = store.key(path)
        with sk.asking(run_id):
            return key in store.remote.list(key)
    except StoreError:
        return None


def last_run(sk: Skein) -> str | None:
    """The newest run in the run store, by id (`last`)."""
    found = run_ids(sk)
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
    runs the flow as it is now from that line (docs/21 · `skein rerun`). The old run
    is not changed. `run_id` may be `last`."""
    if run_id == "last":
        run_id = last_run(sk) or ""
    old_dir = sk.runs_dir() / run_id
    if run_id and not (old_dir / "journal.jsonl").is_file():
        try:
            refresh(sk, run_id)  # the store may have the run
        except ValueError as error:
            problem = Problem("R001", f"no run {run_id!r} here: {error}")
            return Run(run_id, None, "invalid", 2, problems=(problem,))
    with suppress(OSError, ValueError):  # `prepare_rerun` says what is wrong with it
        sk = sk.copy_of(json.loads((old_dir / "run.json").read_text(encoding="utf-8")))
    if not run_id or not (old_dir / "run.json").is_file():
        problem = Problem("R001", f"no run {run_id!r} in {sk.runs_dir()}")
        return Run(run_id or None, None, "invalid", 2, problems=(problem,))
    if problems := sk.store_problems():
        return Run(run_id, None, "invalid", 2, problems=tuple(problems))
    old_store = sk.open_run(run_id)
    old_lock = RunLock(RunLayout(run_id, old_store))
    secrets = sk.store_secrets()
    locked = f"run {run_id} is locked"
    if (answer := refused(old_lock, run_id, old_dir, console, secrets, locked)) is not None:
        return answer
    new_lock: RunLock | None = None
    try:
        chosen = sk._executors(executor, driver_objects)
        prepared = prepare_rerun(sk, run_id, old_dir, frm, driver_objects, chosen, stop)
        if isinstance(prepared, Run):
            return prepared
        built, registry = prepared.plan, prepared.registry
        new_id = new_run_id()
        store = sk.open_run(new_id)
        new_lock = RunLock(RunLayout(new_id, store))
        if (answer := refused(new_lock, new_id, store.root, console, secrets)) is not None:
            return answer
        # The folder has no run.json until the copy is done: `skein runs` ignores it.
        try:
            message = copied_start(old_store, store, prepared.records, prepared.cut)
        except BaseException:
            new_lock.release()
            raise
        if message:
            new_lock.release()
            return store_failed(new_id, store.root, message, console, secrets)
    finally:
        old_lock.release()

    def setup(rt: EngineRuntime) -> RunState:
        store.write_bytes(
            rt.layout.plan_json,
            (json.dumps(to_json(built), ensure_ascii=False) + "\n").encode(),
        )
        # The copied journal, with job ids in the new run's id.
        copied = list(Journal(rt.layout.journal, store).read())
        state = resume_run(built, copied, rt)
        rt.line.kept_from = run_id  # the line before the cut was decided in the old run
        controller.write_run_json(rt, state, "running", None)
        return state

    try:
        return sk._drive(
            built,
            registry,
            store,
            chosen,
            console,
            sk.wait or sk.config.wait,
            setup,
            prepared.settings,
            prepared.remote,
            prepared.dry_run,
            new_lock,
            cache=sk.config.cache if cache is None else cache,
            stop=stop,
            rerun_of=prepared.rerun_of,
            strict=prepared.strict,
            inputs_resolved=prepared.inputs_resolved,
        )
    finally:
        new_lock.release()


def prepare_rerun(
    sk: Skein,
    run_id: str,
    folder: Path,
    frm: str,
    driver_objects: Mapping[str, Driver] | None,
    chosen: Mapping[str, Executor],
    stop: Stop | None = None,
) -> _Rerun | Run:
    """Check the old run and the new plan; the records to copy, with the new plan hash."""

    def refused(code: str, message: str, hint: str | None = None) -> Run:
        problem = Problem(code, message, hint=hint)
        return Run(None, None, "invalid", 2, problems=(problem,))

    try:
        data = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        records = list(Journal(folder / "journal.jsonl").read())
        old_plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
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
    planned = sk._plan_again(records, data, registry, same=False, executors=chosen)
    if planned.plan is None or planned.problems:
        return Run(None, None, "invalid", 2, problems=planned.problems)
    built = planned.plan
    try:
        source: str | None = planned.path.read_text(encoding="utf-8")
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
    if in_parallel(records, cut):
        return refused(
            "R003",
            "rerun --from a line inside a parallel scenario is not supported yet; "
            "rerun from the RUN line",
        )
    changed = check_prefix(records[:cut], old, built, run_id)
    if changed is not None:
        return Run(None, None, "invalid", 2, problems=(changed,))
    copied = [dict(record) for record in records[:cut]]
    copied[0]["plan_hash"] = built.hash  # resume of the new run compares with its plan
    copied[0]["steps"] = step_shapes(built, sk.steps_of(built))
    # The new run's time starts now; the copied lines keep their own times.
    copied[0]["ts"] = datetime.now(UTC).isoformat()
    reached = reachable_lines(
        built, start_lines=open_lines(copied, line), stop=cut_line(stop, copied)
    )
    places = placed(sk, built, registry, chosen, reached)
    if places.problems:
        return Run(None, None, "invalid", 2, problems=tuple(places.problems))
    rerun_of = {"run": run_id, "from": {"line": line, "key": key}}
    return _Rerun(
        built,
        registry,
        copied,
        first_execution(records, cut),
        bool(data.get("dry_run")),
        bool(data.get("strict")),
        data.get("inputs_resolved") or {},
        rerun_of,
        places.resolved,
        planned.remote,
    )
