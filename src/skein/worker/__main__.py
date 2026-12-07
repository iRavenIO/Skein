"""Entry point: python -m skein.worker <job-id> --project <dir> --store <url>."""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from skein.env.masking import Masker
from skein.model.job import HOOK_PHASES, StepJob
from skein.model.serialize import from_json, to_json
from skein.storage.store import DirectoryStore, open_store
from skein.worker.execute import execute


def find_job(store: DirectoryStore, job_id: str) -> str:
    """The path of `job.json` for a job id `<run>/<execution>/<phase>/<attempt>`."""
    _, execution, phase, attempt = job_id.rsplit("/", 3)
    if phase in HOOK_PHASES:
        folder = phase
    elif phase in ("begin", "check"):
        folder = f"{phase}-{attempt}"
    else:
        folder = f"attempt-{attempt}"
    prefix = f"steps/{int(execution):04d}-"
    found: list[tuple[int, str]] = []
    for path in store.list("steps") if store.exists("steps") else []:
        parts = PurePosixPath(path).parts
        if not path.startswith(prefix) or parts[-1] != "job.json":
            continue
        # A resumed run runs an attempt again in `<folder>-r<n>`; the newest one is the job.
        name, _, rerun = parts[-2].partition("-r") if parts[-2] != folder else (folder, "", "0")
        if name != folder or not rerun.isdigit():
            continue
        if json.loads(store.read_bytes(path)).get("job_id") == job_id:
            found.append((int(rerun), path))
    if not found:
        raise FileNotFoundError(f"no job.json for {job_id}")
    return max(found)[1]


@contextmanager
def _masked_output(masker: Masker) -> Iterator[None]:
    """Route this process's stdout and stderr, and those of its children, through the masker."""
    if not masker:
        yield
        return
    sys.stdout.flush()
    sys.stderr.flush()
    sink = os.dup(1)
    saved_err = os.dup(2)
    read_end, write_end = os.pipe()
    os.dup2(write_end, 1)
    os.dup2(write_end, 2)
    os.close(write_end)

    def relay() -> None:
        with os.fdopen(read_end, "rb") as source:
            # Whole lines only, so a secret split across two reads is still found.
            for line in source:
                os.write(sink, masker.mask(line.decode(errors="replace")).encode())

    thread = threading.Thread(target=relay, daemon=True)
    thread.start()
    try:
        yield
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
        os.dup2(sink, 1)
        os.dup2(saved_err, 2)
        # A child that still holds the pipe keeps it open; do not wait for it forever.
        thread.join(timeout=2)
        os.close(saved_err)
        os.close(sink)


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
    with _masked_output(masker):
        result = execute(job, Path(args.project), store, mask=masker.mask)
    store.write_bytes(
        str(PurePosixPath(path).parent / "result.json"),
        (json.dumps(to_json(result), ensure_ascii=False) + "\n").encode(),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
