"""The job that puts input files into the run store (docs/16 · Input files)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from skein.model.job import StepJob
from skein.model.result import Result
from skein.storage.fingerprints import NAME, Fingerprints
from skein.storage.staging import STAGE_ID, send
from skein.storage.store import RunStore


def is_stage(job: StepJob) -> bool:
    return job.step == STAGE_ID


def stage(job: StepJob, store: RunStore, mask: Callable[[str], str]) -> Result:
    remote, run = getattr(store, "shared", None), store.local_path("")
    try:
        if remote is None or run is None:
            raise ValueError("input files can only be put into a run store that is no folder")
        known = Fingerprints(run.parent / ".cache" / NAME, bool(job.params["rehash"]))
        sent = {path: send(remote, Path(path), known).to_json() for path in job.params["paths"]}
    except (OSError, ValueError) as error:
        return Result(1, reason="error", message=mask(str(error)), retryable=False)
    return Result(0, outputs={"staged": sent})
