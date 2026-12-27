"""The project archive in the worker: the job that makes it, and what a job checks before it runs
(docs/16 · Project code)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path

from skein.model.job import StepJob
from skein.model.result import Result
from skein.storage.project_archive import ARCHIVE_ID, send_archive
from skein.storage.store import RunStore

BUILT_FOR = "SKEIN_LOCK_HASH"  # in an image: the SHA-256 of the uv.lock it was built from


def is_archive(job: StepJob) -> bool:
    return job.step == ARCHIVE_ID


def archive(job: StepJob, project: Path, store: RunStore, mask: Callable[[str], str]) -> Result:
    remote = getattr(store, "shared", None)
    try:
        if remote is None:
            raise ValueError("a snapshot of the project needs a run store that is no folder")
        made = send_archive(remote, project, job.params["exclude"])
    except (OSError, ValueError) as error:
        return Result(1, reason="error", message=mask(str(error)), retryable=False)
    return Result(0, outputs={"key": made.key, "files": made.files, "size": made.size})


def refused(job: StepJob, environ: Mapping[str, str]) -> Result | None:
    """The answer to a job whose project needs other packages than this image has."""
    built_for = environ.get(BUILT_FOR)
    given = job.options.get("project")
    if not built_for or given is None or given.get("lock_hash") == built_for:
        return None
    wanted = given.get("lock_hash")
    what = (
        f"the uv.lock of the project is {wanted[:12]}" if wanted else "the project has no uv.lock"
    )
    return Result(
        1,
        reason="error",
        message=f"the image of this worker was built for the uv.lock {built_for[:12]}, but {what}: "
        "build the image again with skein image build",
        retryable=False,
    )
