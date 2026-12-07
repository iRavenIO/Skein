"""Entry point: python -m skein.worker <job-id> --project <dir> --store <url>."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path, PurePosixPath

from skein.env.masking import Masker
from skein.model.job import HOOK_PHASES, StepJob
from skein.model.serialize import from_json, to_json
from skein.storage.store import DirectoryStore, open_store
from skein.worker.execute import execute


def find_job(store: DirectoryStore, job_id: str) -> str:
    """The path of `job.json` for a job id `<run>/<execution>/<phase>/<attempt>`."""
    _, execution, phase, attempt = job_id.rsplit("/", 3)
    folder = phase if phase in HOOK_PHASES else f"attempt-{attempt}"
    prefix = f"steps/{int(execution):04d}-"
    for path in store.list("steps") if store.exists("steps") else []:
        parts = PurePosixPath(path).parts
        if (
            path.startswith(prefix)
            and parts[-1] == "job.json"
            and parts[-2] == folder
            and json.loads(store.read_bytes(path)).get("job_id") == job_id
        ):
            return path
    raise FileNotFoundError(f"no job.json for {job_id}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m skein.worker")
    parser.add_argument("job_id")
    parser.add_argument("--project", required=True)
    parser.add_argument("--store", required=True)
    args = parser.parse_args(argv)
    try:
        store = open_store(args.store, args.job_id.split("/", 1)[0])
        path = find_job(store, args.job_id)
        job = from_json(StepJob, json.loads(store.read_bytes(path)))
        store.fetch(job.inputs, store.root)
    except (OSError, ValueError) as error:
        print(f"skein worker: cannot read the job: {error}", file=sys.stderr)
        return 2
    masker = Masker(
        os.environ[job.env.get(name, name)]
        for name in job.secret_names
        if job.env.get(name, name) in os.environ
    )
    result = execute(job, Path(args.project), store, mask=masker.mask)
    store.write_bytes(
        str(PurePosixPath(path).parent / "result.json"),
        (json.dumps(to_json(result), ensure_ascii=False) + "\n").encode(),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
