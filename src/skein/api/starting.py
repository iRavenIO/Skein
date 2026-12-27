"""What a run needs to know before its first line."""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.api.results import Run
from skein.engine.inputs import Inputs
from skein.engine.runtime import EngineRuntime, access_of
from skein.env.masking import Masker
from skein.env.settings import Resolved
from skein.model.context import RunContext
from skein.model.origin import Origin, inside
from skein.model.plan import Plan, Problem, every_line
from skein.model.protocols import Executor
from skein.model.result import Failure
from skein.model.stores import StoreError
from skein.planner.dataflow import PlanInfo
from skein.planner.inputs import cached_inputs, listed_files, staged_inputs
from skein.planner.plan import steps_of
from skein.registry import Registry
from skein.registry.secrets import plan_secrets, secrets_of
from skein.storage.fingerprints import NAME as FINGERPRINTS
from skein.storage.fingerprints import Fingerprints, fingerprint
from skein.storage.lock import RunLock, RunLocked
from skein.storage.logs import Console
from skein.storage.prefix import copy_prefix
from skein.storage.store import DirectoryStore

if TYPE_CHECKING:
    from skein.api.project import Project

NO_GUARANTEE = (
    "this store has no conditional writes: it cannot guarantee that only one engine works on a run"
)


def refused(
    lock: RunLock,
    run_id: str,
    folder: Path,
    console: Console | None = None,
    secrets: Iterable[str] = (),
    locked: str = "",
) -> Run | None:
    """Take the lock of a run. The answer to the user when this engine cannot have it;
    `locked` replaces the text of a lock that another engine holds. When the store fails, the
    reason is printed without the `secrets` of the store."""
    try:
        lock.acquire()
    except RunLocked as error:
        problem = Problem("R002", locked or str(error), hint="Wait for the other engine to finish.")
        return Run(run_id, folder, "invalid", 2, problems=(problem,))
    except StoreError as error:
        message = f"cannot take the lock of the run in the store: {error}"
        return store_failed(run_id, folder, message, console, secrets)
    return None


def store_failed(
    run_id: str, folder: Path, message: str, console: Console | None, secrets: Iterable[str]
) -> Run:
    """A run that ends before its first line because of the store, and says why."""
    message = Masker(secrets).mask(message)
    if console is not None:
        console.engine(message)
    return Run(run_id, folder, "failed", 4, failure=Failure("error", message))


def copied_start(
    old: DirectoryStore, new: DirectoryStore, records: list[dict[str, Any]], cut: int
) -> str | None:
    """Copy the start of a run into a new one, on both sides of the store. Why it failed, if it
    did."""
    try:
        old.bring(["steps", "context"])
        copy_prefix(old, new, records, cut)
        new.publish("steps")
    except StoreError as error:
        return f"the start of run {old.root.name} cannot be copied: {error}"
    return None


def secret_names(built: Plan, registry: Registry, resolved: Mapping[str, Resolved]) -> list[str]:
    """The variables whose values the run must not show."""
    found = [
        *plan_secrets(built, registry),
        *(
            name
            for line in every_line(built.lines)
            for name in secrets_of(line, registry.config.config)
        ),
    ]
    for settings in resolved.values():
        found += settings.secret_env.values()
        found += (name for name, secret in settings.variables.items() if secret)
    return found


def away_of(executors: Mapping[str, Executor]) -> set[str]:
    """The instances whose workers share no folder with the engine."""
    return {name for name, executor in executors.items() if access_of(executor) == "sync"}


def inputs_to_stage(
    built: Plan,
    registry: Registry,
    config: Mapping[str, Any],
    inputs: Mapping[str, Any],
    away: Collection[str],
    parts: bool = True,
) -> dict[Path, bool]:
    """The local inputs that go into the store for lines on the instances `away`, and whether
    each is a folder. Without `parts`, not a file that is read in parts: the run may get a clone
    of it."""
    info = PlanInfo(built.feature, steps_of(built, registry), config, inputs)
    return staged_inputs(built, info, registry.root, away, parts) if away else {}


def listed_inputs(
    built: Plan, registry: Registry, config: Mapping[str, Any], inputs: Mapping[str, Any]
) -> list[Path]:
    """The local files that passes get from a list of the inputs or the configuration."""
    info = PlanInfo(built.feature, steps_of(built, registry), config, inputs)
    return listed_files(built, info, registry.root)


def origin_of(project: Project, built: Plan) -> Origin:
    """Where the run starts, or did when it goes on in a copy of its project."""
    root = Path(project.root)
    flow = inside(root / built.feature.location.file, root)
    globs = project.registry.globs
    if project.origin is None:
        return Origin(str(root.resolve()), flow, globs)
    return Origin(project.origin.project, flow or project.origin.flow, globs)


def input_fingerprints(
    built: Plan, registry: Registry, root: RunContext, known: Fingerprints
) -> dict[str, dict[str, str]]:
    """The hash of every input file of a cached step, made once when the run starts (or goes
    on). A file that cannot be read is left to its step."""
    info = PlanInfo(built.feature, steps_of(built, registry), root.config, root.inputs)
    found = {}
    for path in cached_inputs(built, info, registry.root):
        with suppress(OSError):
            found[str(path)] = fingerprint(path, known)
    return found


def begin_inputs(
    rt: EngineRuntime,
    root: RunContext,
    built: Plan,
    away: Collection[str],
    rehash: bool,
    dry_run: bool,
) -> None:
    """Before the first line: put the inputs of lines elsewhere into the store, and remember
    what every input was."""
    registry, store, remote = rt.registry, rt.store, rt.remote
    if store.shared is not None:
        rt.staging.rehash = rehash
        rt.staging.send(
            inputs_to_stage(built, registry, root.config, root.inputs, away, parts=False)
        )
    if dry_run:
        return
    known = Fingerprints(store.root.parent / ".cache" / FINGERPRINTS, rehash)
    if rt.cache:
        rt.fingerprints = input_fingerprints(built, registry, root, known)
    if remote is not None:
        rt.inputs = Inputs(remote, known, store, registry.root, registry.origin)
        rt.inputs.begin()
