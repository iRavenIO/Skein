"""The engine as a job, in its worker: it opens the project that the worker has, with the store
of the job, and runs the flow (docs/16 · The engine as a job)."""

from __future__ import annotations

import contextlib
import dataclasses
import json
import shutil
import signal
import threading
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from skein.api.controls import cut_line
from skein.api.engine_job import failed, write_state
from skein.api.engine_needs import CANNOT
from skein.api.fetching import flow_of
from skein.api.placing import placed
from skein.api.results import Run
from skein.api.skein import Skein
from skein.api.stores import Inside
from skein.env.masking import Masker
from skein.model.controls import Stop
from skein.model.job import StepJob
from skein.model.origin import Origin
from skein.model.plan import Problem
from skein.model.result import Result
from skein.model.serialize import from_json
from skein.model.stores import StoreError
from skein.planner.reach import reachable_lines
from skein.registry.remote import UNREADABLE
from skein.registry.stores import StoreAccess
from skein.storage.logs import Console
from skein.storage.mirror import MirroredStore, StoreSettings

OTHERS = ("R002", "R003")  # another engine holds the run, or began it before
RUN_LOG = "run.jsonl"  # the run log, whose folder in the project goes with this worker


@contextlib.contextmanager
def _stops_in_order() -> Iterator[None]:
    """SIGTERM is Ctrl-C for this engine: it stops its jobs, and the run stays resumable."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def end(*_: object) -> None:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        raise KeyboardInterrupt

    before = signal.signal(signal.SIGTERM, end)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, before)


def work(
    job: StepJob, project: Path, folder: Path, logdir: Path, environ: Mapping[str, str]
) -> Result:
    """Run the engine of the job. `folder` is where it may keep its files, `logdir` the folder of
    the job, which goes to the store."""
    command = job.params["command"]
    given = StoreSettings.of(environ)
    url = job.options["store"]["url"]
    access = StoreAccess(url, given.values, given.secret_env, held=given.held)
    inside = Inside(command["on"], access, folder, job.options["project"].get("snapshot"))
    try:
        remote = access.open(environ)
    except StoreError as error:
        text = Masker(access.secrets(environ)).mask(str(error))
        raise StoreError(text) from None
    store = MirroredStore(folder / job.run_id, remote, access.url, given)
    try:
        sk = Skein(
            project,
            drivers=command["drivers"] or None,
            wait=command["wait"],
            origin=Origin.of(command),
            inside=inside,
        )
        with _stops_in_order():
            go = _resume if command["action"] == "resume" else _run
            run = go(sk, job.run_id, command)
    except (OSError, ValueError) as error:
        return _refused(store, f"{type(error).__name__}: {error}")
    if run.log_file is not None and run.log_file.is_file():
        logdir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run.log_file, logdir / RUN_LOG)
    if run.problems:
        message = "; ".join(f"{p.code} {p.message}" for p in run.problems)
        if any(p.code in OTHERS for p in run.problems):
            return Result(1, reason="error", message=message)
        return _refused(store, message)
    return Result(0, outputs={"status": run.status, "exit_status": run.exit_status})


def _refused(store: MirroredStore, message: str) -> Result:
    """The engine did not begin. The run says so, unless another engine has it."""
    with contextlib.suppress(OSError, ValueError, KeyError):
        data = json.loads(store.remote.get(store.key("run.json")))
        if data["status"] == "submitted":
            write_state(store, {**data, **failed(message)})
    return Result(1, reason="error", message=message)


def _stop(command: Mapping[str, Any]) -> Stop | None:
    return from_json(Stop, command["stop"]) if command["stop"] else None


def _resume(sk: Skein, run_id: str, command: Mapping[str, Any]) -> Run:
    return sk.resume(run_id, console=Console(), stop=_stop(command), **command["options"])


def _run(sk: Skein, run_id: str, command: Mapping[str, Any]) -> Run:
    """The run that was planned where it was submitted, planned again here."""
    registry, chosen = sk.registry, sk._executors(None, None)
    planned = sk._plan(
        flow_of(sk, dict(command)),
        command["inputs"],
        registry,
        command["dry_run"],
        command["sample"],
        recorded=command["feature"],
        executors=chosen,
    )
    # The files of the user are in the store, and were looked at before.
    problems = [p for p in planned.problems if p.code != UNREADABLE]
    if planned.plan is not None and not problems and planned.plan.hash != command["plan_hash"]:
        text = "the project here is not the one that the run was planned with"
        hint = "Build the image again: it has older flows or steps."
        problems = [Problem(CANNOT, text, None, hint)]
    if planned.plan is None or problems:
        return Run(run_id, None, "invalid", 2, problems=tuple(problems))
    stop = _stop(command)
    reached = reachable_lines(planned.plan, stop=cut_line(stop))
    found = placed(sk, planned.plan, registry, chosen, reached)
    if found.problems:
        return Run(run_id, None, "invalid", 2, problems=tuple(found.problems))
    return sk._begin(
        dataclasses.replace(planned, inputs_resolved=command["inputs_resolved"]),
        registry,
        chosen,
        found.resolved,
        run_id,
        Console(),
        command["dry_run"],
        stop=stop,
        **command["options"],
    )
