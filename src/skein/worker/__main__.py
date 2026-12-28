"""Entry point: python -m skein.worker --store <url> --access <direct|sync> --job <job dir>.

`--job` is the folder of the job in the store: `<run id>/steps/<NNNN>-<name>/attempt-<n>`. The
project is the folder in SKEIN_PROJECT_ROOT, else the current one. The form of 0.7,
`<job id> --project <dir> --store <url> [--job <path of job.json in the run>]`, works too."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import signal
import sys
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path, PurePosixPath

from skein.env.masking import Masker
from skein.look.parser import Parser
from skein.model.job import HOOK_PHASES, StepJob
from skein.model.result import Result
from skein.model.serialize import from_json, to_json
from skein.storage.store import DirectoryStore, open_store
from skein.worker import remote, snapshot
from skein.worker.execute import execute
from skein.worker.remote import say
from skein.worker.serve import is_service

# Why the worker ends without the job, and what to do now.
NO_JOB = (
    "The worker reads what to do from job.json in the run store.",
    "Check --store and --job, and that this machine reaches the store.",
)

# The seconds the output of a step may stand still at its end before the rest is dropped, and
# the seconds then given to the line that says so. A job that is cancelled is killed after
# `KILL_GRACE_S`, so both together stay well below that.
STALL_LIMIT = 3.0
NOTE_WAIT = 0.5
# The seconds the pipe has to end after the mark. Else another process still holds it.
END_GRACE = 0.5


def find_job(store: DirectoryStore, job_id: str) -> str:
    """The path of `job.json` for a job id `<run>/<execution>/<phase>/<attempt>`: a search of
    the whole run folder, for a worker started without `--job`."""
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
def _masked_output(
    masker: Masker,
    copy: Path | None = None,
    may_grow: bool = False,
    limit: float = STALL_LIMIT,
    grace: float = END_GRACE,
) -> Iterator[None]:
    """Route this process's stdout and stderr, and those of its children, through the masker,
    and with `copy` also into that file. `may_grow`: a driver may add a secret later, so also
    when there is none yet.

    At the end a mark goes into the pipe, and the relay is waited for until it has read it.
    All that was written before the mark comes out; a child that still holds the pipe does not
    keep the job. Only when the relay stands still for `limit` seconds is output dropped.
    When the pipe does not end within `grace` seconds after the mark, a last line without an
    end may be cut in the middle of a secret, and is masked as such."""
    if not (masker or may_grow) and copy is None:
        yield
        return
    sys.stdout.flush()
    sys.stderr.flush()
    sink = os.dup(1)
    saved_err = os.dup(2)
    read_end, write_end = os.pipe()
    os.dup2(write_end, 1)
    os.dup2(write_end, 2)
    # `write_end` stays open, for the mark: a step may close or replace 1 and 2. No program
    # that the step starts gets it.

    # Short enough that one write of it is never mixed with what a child writes.
    mark = f"skein-end-{secrets.token_hex(16)}\n".encode()
    closed = threading.Event()  # nothing more is written
    ended = threading.Event()  # the relay has read the mark, or has stopped
    writing = threading.Lock()
    steps = 0  # reads and writes of the relay that ended
    marked = False
    complete = False  # all that was written before the mark is out
    lost = False  # something was not written because the job stopped waiting
    last = ""  # the line without an end before the mark
    ending = threading.Lock()
    line_open = False  # what came out last has no end of line

    def emit(text: str) -> None:
        nonlocal steps, line_open, lost
        data = text.encode()
        if not data:
            return
        with writing:
            if closed.is_set():
                lost = True
                return
            if copy is not None:
                with copy.open("ab") as stream:
                    stream.write(data)
                line_open = not data.endswith(b"\n")
                steps += 1
        rest = memoryview(data)
        while rest:
            with writing:
                if closed.is_set():
                    lost = True
                    return
                written = os.write(sink, rest[:4096])
                if copy is None:  # else the note goes to the copy
                    line_open = not bytes(rest[:written]).endswith(b"\n")
                steps += 1
            rest = rest[written:]

    def finish(cut: bool) -> None:
        """Write the last line before the mark, once."""
        nonlocal complete
        with ending:
            if ended.is_set():
                return
            try:
                emit(masker.mask_cut(last) if cut else masker.mask(last))
                complete = True
            finally:
                ended.set()

    def relay() -> None:
        nonlocal steps, marked, last
        # Whole lines only, so a secret split across two reads is still found.
        line = bytearray()
        more = False  # something came after the mark: the last line may not be whole
        timer = threading.Timer(grace, finish, args=(True,))
        timer.daemon = True
        try:
            # Read on after the mark, so that a child is not stopped by a broken pipe.
            while chunk := os.read(read_end, 65536):
                steps += 1
                if marked:
                    more = True
                    continue
                start = max(0, len(line) - len(mark))
                line += chunk
                at = line.find(mark, start)
                if at >= 0:
                    more = len(line) > at + len(mark)
                    del line[at:]
                if at >= 0 or b"\n" in chunk:
                    *whole, rest = bytes(line).split(b"\n")
                    for part in whole:
                        emit(masker.mask(part.decode(errors="replace") + "\n"))
                    line = bytearray(rest)
                if at >= 0:
                    last = line.decode(errors="replace")
                    marked = True
                    timer.start()
            if marked:
                timer.cancel()
                finish(cut=more)  # no writer is left: the line is as it was written
            else:
                emit(masker.mask(line.decode(errors="replace")))
        finally:
            if not marked:
                ended.set()
            os.close(read_end)

    def put_mark() -> None:
        # A thread of its own: the pipe may be full for as long as the relay stands still.
        rest = memoryview(mark)
        with suppress(OSError):
            while rest:
                # The step or a child of it may have made the pipe non-blocking, and a write
                # would then fail or take only a part of the mark.
                _blocking(write_end)
                try:
                    written = os.write(write_end, rest)
                except BlockingIOError:
                    time.sleep(0.01)
                    continue
                # After a part the whole mark again: the part may have other text after it.
                rest = rest[written:] if written == len(rest) else memoryview(mark)
        os.close(write_end)

    threading.Thread(target=relay, daemon=True).start()
    try:
        yield
    finally:
        _blocking(write_end)  # a flush to a full non-blocking pipe would keep the text
        _flush()
        # A step may have closed 1 or 2, and what it printed is then still in the buffer. It
        # goes through the relay too: the first flush after the line below would show it bare.
        os.dup2(write_end, 1)
        os.dup2(write_end, 2)
        _flush()
        os.dup2(sink, 1)
        os.dup2(saved_err, 2)
        os.close(saved_err)
        threading.Thread(target=put_mark, daemon=True).start()
        seen, since = steps, time.monotonic()
        while not ended.wait(limit / 10):
            if steps != seen:
                seen, since = steps, time.monotonic()
            elif time.monotonic() - since >= limit:
                break
        closed.set()
        # A relay that is stuck on a full sink holds the lock; the job must end all the same,
        # and must not wait a second time.
        free = writing.acquire(blocking=False)
        if lost or not complete:
            _say_dropped(copy if copy is not None else sink, line_open, limit)
        if free:
            os.close(sink)
            writing.release()


def _flush() -> None:
    for stream in (sys.stdout, sys.stderr):
        with suppress(OSError, ValueError):  # the step may have closed it
            stream.flush()


def _blocking(descriptor: int) -> None:
    with suppress(OSError, AttributeError):  # Windows has it from Python 3.12 on
        os.set_blocking(descriptor, True)


def _say_dropped(where: Path | int, line_open: bool, limit: float) -> None:
    """One line in the log about lost output. The log itself may be what stands still, so the
    line is written aside and not waited for long."""
    line = (
        f"skein worker: output of this step was dropped: copying it stood still for {limit:g} s\n"
    )
    data = (("\n" if line_open else "") + line).encode()

    def write() -> None:
        with suppress(OSError):
            if isinstance(where, int):
                os.write(where, data)
            else:
                with where.open("ab") as stream:
                    stream.write(data)

    thread = threading.Thread(target=write, daemon=True)
    thread.start()
    thread.join(timeout=NOTE_WAIT)


@contextmanager
def _in_project(folder: Path | None) -> Iterator[None]:
    """Work in the project that was unpacked, as a worker beside the engine does."""
    if folder is None:
        yield
        return
    before, given = os.getcwd(), os.environ.get("SKEIN_PROJECT_ROOT")
    os.environ["SKEIN_PROJECT_ROOT"] = str(folder)
    os.chdir(folder)
    try:
        yield
    finally:
        os.chdir(before)
        os.environ.pop("SKEIN_PROJECT_ROOT")
        if given is not None:
            os.environ["SKEIN_PROJECT_ROOT"] = given


def _masker(job: StepJob, more: list[str]) -> Masker:
    names = [job.env.get(name, name) for name in job.secret_names]
    return Masker([*(os.environ[name] for name in names if name in os.environ), *more])


def _encoded(result: Result) -> bytes:
    return (json.dumps(to_json(result), ensure_ascii=False) + "\n").encode()


def _without_store_secrets(error: Exception) -> str:
    """The text of an error that may come from the store, before any job is known."""
    try:
        values = remote.store_values(os.environ)
    except ValueError:  # the settings of the store are not JSON: that is the error
        values = []
    return Masker(values).mask(str(error))


def _direct(args: argparse.Namespace, project: Path) -> int:
    """The worker sees the run store as a folder."""
    try:
        if args.job_id is None:
            run_id, _, folder = args.job.partition("/")
            store = open_store(args.store, run_id)
            path = f"{folder}/job.json"
        else:
            store = open_store(args.store, args.job_id.split("/", 1)[0])
            path = args.job or find_job(store, args.job_id)
        job = from_json(StepJob, json.loads(store.read_bytes(path)))
        if args.job_id not in (None, job.job_id):
            say(
                f"{path} holds the job {job.job_id}, not {args.job_id}",
                "The worker runs only the job it is asked for.",
                "Give the folder of this job in --job, or leave the job id out.",
            )
            return 4
        store.fetch(job.inputs, store.root)
        store.shared = remote.shared_of(job, os.environ)
    except (OSError, ValueError) as error:
        say(f"cannot read the job: {_without_store_secrets(error)}", *NO_JOB)
        return 2
    masker = _masker(job, remote.hide_settings(os.environ, job))
    with _masked_output(masker, may_grow=bool(job.drivers)):
        result = snapshot.refused(job, os.environ) or execute(
            job, project, store, mask=masker.mask, hide=masker.add, excerpt=masker.excerpt
        )
    store.write_bytes(str(PurePosixPath(path).parent / "result.json"), _encoded(result))
    return 0


def _sync(args: argparse.Namespace, project: Path) -> int:
    """The worker shares no folder with the engine: it works in a temporary one."""
    run_id, _, folder = args.job.partition("/")
    try:
        run = remote.SyncRun(args.store, run_id, f"{folder}/job.json", os.environ)
    except (OSError, ValueError) as error:
        say(f"cannot read the job: {_without_store_secrets(error)}", *NO_JOB)
        return 2
    try:
        engine = remote.is_engine(run.job)
        # An engine opens the store again, for its jobs too.
        hide = remote.store_values if engine else partial(remote.hide_settings, job=run.job)
        masker = _masker(run.job, hide(os.environ))
        store = DirectoryStore(run.store.root)
        store.shared = run.store.shared
        if is_service(run.job):
            store = run.store  # the engine reads its state while it runs
        with remote.ends_on_request(), _in_project(run.project or project):
            with _masked_output(masker, store.local_path(f"{run.logdir}/step.log")):
                where = run.project or project
                result = snapshot.refused(run.job, os.environ) or (
                    remote.run_engine(run, where, os.environ)
                    if engine
                    else execute(
                        run.job,
                        where,
                        store,
                        mask=masker.mask,
                        hide=masker.add,
                        excerpt=masker.excerpt,
                    )
                )
            run.push()
            run.store.write_bytes(f"{run.logdir}/result.json", _encoded(result))
        return 0
    except remote.Terminated:
        run.push_logs()
        return 128 + signal.SIGTERM
    except OSError as error:
        say(
            "the job ran, and what it made cannot be written to the store: "
            f"{masker.mask(str(error))}",
            "The engine reads the result of a job from the run store.",
            "Check the store and its settings on this machine, then resume the run.",
        )
        return 3
    finally:
        run.close()


def main(argv: list[str] | None = None) -> int:
    parser = Parser(prog="python -m skein.worker", description="Run one job of a run.")
    parser.add_argument("job_id", nargs="?", help="the form of 0.7: the id of the job")
    parser.add_argument(
        "--project", metavar="FOLDER", help="the project folder; else SKEIN_PROJECT_ROOT"
    )
    parser.add_argument("--store", required=True, metavar="URL", help="the URL of the run store")
    how = "direct: reach the store from here; sync: copy the job to this machine and back"
    parser.add_argument(
        "--access", choices=("direct", "sync"), default="direct", metavar="MODE", help=how
    )
    parser.add_argument(
        "--job", metavar="FOLDER", help="the folder of the job in the store: <run id>/steps/…"
    )
    args = parser.parse_args(argv)
    if args.job_id is None and "/" not in (args.job or ""):
        parser.error("--job needs the folder of a job: <run id>/steps/…")
    project = Path(args.project or os.environ.get("SKEIN_PROJECT_ROOT") or os.getcwd())
    if args.access == "sync":
        if args.job_id is not None:
            parser.error("--access sync needs --job, not the id of a job")
        return _sync(args, project)
    return _direct(args, project)


if __name__ == "__main__":
    sys.exit(main())
