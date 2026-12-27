"""The project archive of a run (docs/16 · Project code): made by a job on this machine before the
first line, when a line is placed where the project folder is not."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.builtin.project import ArchiveProject
from skein.engine.beside import Beside
from skein.model.plan import every_line
from skein.model.protocols import Executor
from skein.services.log import LogSettings
from skein.storage.project_archive import lock_hash

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime

FOLDER = "project-snapshot"


class SnapshotError(RuntimeError):
    """The project cannot be put into the run store."""


def mode_of(executor: Executor | None) -> str:
    """How the workers of an executor get the project."""
    return str(getattr(executor, "project", "mounted"))


def options_of(executor: Executor | None, rt: EngineRuntime) -> dict[str, Any]:
    """`job.options["project"]`."""
    mode = mode_of(executor)
    return {
        "mode": mode,
        "snapshot": rt.snapshot if mode == "snapshot" else None,
        "lock_hash": rt.lock_hash,
    }


def prepare(rt: EngineRuntime) -> None:
    """Put the project into the store when a line of the plan needs it there. It is not in the
    journal: a resume makes it again, and the same files are the same archive."""
    rt.lock_hash = lock_hash(Path(rt.registry.root))
    names = {line.executor for line in every_line(rt.plan.lines)}
    names |= {service.executor for service in rt.plan.services}
    if not any(mode_of(rt.executors.get(name or "")) == "snapshot" for name in names):
        return
    if rt.snapshot is not None:
        return  # the engine works in a project that it has from there
    root, runs = Path(rt.registry.root), rt.store.root.parent
    made = archive(rt.beside, root, [runs], rt.log_settings)
    rt.snapshot = str(made["key"])
    size = float(made["size"]) / 1e6
    rt.log(f"project: {rt.snapshot}, {made['files']} files, {size:.1f} MB", logging.INFO)


def archive(
    beside: Beside, project: Path, runs: list[Path], log: LogSettings | None
) -> dict[str, Any]:
    """Make the archive by a job: its `key`, `files` and `size`."""
    result = beside.run(ArchiveProject, FOLDER, {"exclude": _own_folders(project, runs, log)})
    if result.code != 0:
        raise SnapshotError(f"the project cannot be put into the run store: {result.message}")
    return result.outputs


def _own_folders(project: Path, runs: list[Path], log: LogSettings | None) -> list[str]:
    """The folders in the project that runs write to."""
    root = project.resolve()
    found = [folder.resolve() for folder in runs]
    if log is not None:
        found.append((root / log.dir).resolve())
    return [
        path.relative_to(root).as_posix()
        for path in found
        if path != root and path.is_relative_to(root)
    ]
