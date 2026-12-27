"""The records of `ONCE` (docs/09 · Once records): `once/<hash of the key>.json` in the root of
the run store, beside the run folders. Only a worker writes them, for the job of the line.

A record belongs to the job that started it. Every change first asks `may` about the record as it
is at that moment, and changes nothing when that says no. Without `may` it is a change by the
owner: of its own record, or of none."""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import shutil
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from skein.model.events import RUN_FINISHED
from skein.storage.paths import local_file
from skein.storage.store import RunStore, run_name

# The built-in step whose jobs write the record of a call of a scenario.
RECORD_ONCE_ID = "skein.builtin.rows:RecordOnce"
FOLDER = "once"
STARTED, DONE, LOST = "started", "done", "lost"


@dataclass(frozen=True)
class OnceRecord:
    """What is known of one key: a job started it, or it was done with these outputs."""

    key: tuple[str, ...]  # project, flow, name of the line or scenario, value
    state: str
    run: str
    attempt: int
    outputs: dict[str, Any] = field(default_factory=dict)
    at: str = ""
    # Two passes of one run have the same run and attempt: the id of the job tells them apart.
    job: str = ""
    named: bool = False  # the outputs of a scenario are named values, not one value
    # Of `started`: the job ended, and nobody knows whether the thing happened (a lost answer).
    lost: bool = False
    skipped: bool = False  # of `done`: the line counts as skipped, so it has no outputs
    hash: str = ""  # the name of its file; not in the JSON
    # Of `started` in a remote store: the call of `finish` that uploads. Readers may ignore it.
    writer: str = ""

    def is_of(self, other: OnceRecord) -> bool:
        """Whether both are of one job."""
        return (self.run, self.attempt, self.job) == (other.run, other.attempt, other.job)

    def to_json(self) -> dict[str, Any]:
        data = {
            "key": list(self.key),
            "state": self.state,
            "run": self.run,
            "attempt": self.attempt,
            "outputs": self.outputs,
            "at": self.at,
            "job": self.job,
        }
        marks = {"named": self.named, "lost": self.lost, "skipped": self.skipped}
        data |= {name: True for name, there in marks.items() if there}
        return data | ({"writer": self.writer} if self.writer else {})

    @property
    def shown_state(self) -> str:
        """The state for a reader: `done`, `started` or `lost`."""
        return LOST if self.lost else self.state


May = Callable[[OnceRecord | None], bool]


def own(record: OnceRecord) -> May:
    """What a job may change: its own record, or none, when a person removed it meanwhile. Its
    own record that is `done` with outputs stays. One that a person said is done has none, so the
    outputs of the job take its place."""
    return lambda now: (
        now is None or (now.is_of(record) and not (now.state == DONE and now.outputs))
    )


def key_hash(key: Sequence[str]) -> str:
    """The SHA-256 of the key as JSON: the name of its record, and `ctx.once_key`."""
    text = json.dumps(list(key), ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def is_plain(value: Any) -> bool:
    """Whether the value is all there: no file, row or other part that a worker must read."""
    if isinstance(value, dict):
        return not any(str(k).startswith("$") for k in value) and all(
            is_plain(item) for item in value.values()
        )
    return all(is_plain(item) for item in value) if isinstance(value, list) else True


def value_text(value: Any) -> str:
    """The value of a `ONCE` line as it stands in the key. Raises `ValueError` for an empty one:
    many different things would share its key."""
    if value is None or value in ("", [], {}):
        raise ValueError("the value of ONCE is empty, so it names nothing to do once")
    if isinstance(value, str):
        if not value.strip():
            raise ValueError("the value of ONCE is empty, so it names nothing to do once")
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def once_root(store: RunStore) -> Path:
    """`<runs>/once`: beside the runs, so that every run of a project sees it."""
    run = store.local_path("")
    if run is None:
        raise ValueError("ONCE needs a local run store")
    return run.parent / FOLDER


def _path(root: Path, name: str) -> Path:
    return root / f"{name}.json"


def _files(root: Path, name: str) -> Path:
    return root / f"{name}.files"


def read_record(root: Path, name: str) -> OnceRecord | None:
    """The record with this hash, or None. Raises `ValueError` when it cannot be read: it is
    not known whether the work was done."""
    path = _path(root, name)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise _unreadable(f"the record {path}", error) from error
    return parse_record(text, name, f"the record {path}")


def parse_record(text: str, name: str, what: str) -> OnceRecord:
    try:
        data = json.loads(text)
        return OnceRecord(
            tuple(str(part) for part in data["key"]),
            str(data["state"]),
            str(data["run"]),
            int(data["attempt"]),
            dict(data["outputs"]),
            str(data["at"]),
            str(data.get("job", "")),
            bool(data.get("named", False)),
            bool(data.get("lost", False)),
            bool(data.get("skipped", False)),
            name,
            str(data.get("writer", "")),
        )
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise _unreadable(what, error) from error


def _unreadable(what: str, error: Exception) -> ValueError:
    return ValueError(f"{what} cannot be read ({error}); remove it to do it again")


def list_records(root: Path) -> list[OnceRecord]:
    """Every record that can be read, the oldest first."""
    found = []
    for path in root.glob("*.json"):
        with contextlib.suppress(ValueError):
            record = read_record(root, path.stem)
            if record is not None:
                found.append(record)
    return sorted(found, key=lambda record: (record.at, record.hash))


def start(root: Path, record: OnceRecord) -> OnceRecord | None:
    """Write `started`, unless there is a record: then that one is returned and nothing is
    written. Of two jobs that start at the same time, one wins."""
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / f"tmp-{uuid.uuid4().hex}"
    _write(temporary, replace(record, state=STARTED, outputs={}, at=now()))
    try:
        while True:
            try:
                _place(temporary, _path(root, record.hash))
                return None
            except FileExistsError:
                before = read_record(root, record.hash)
                if before is not None:  # else it was removed just now: try again
                    return before
    finally:
        temporary.unlink(missing_ok=True)


def _place(temporary: Path, target: Path) -> None:
    """Give the file its name, whole, unless the name is taken (`FileExistsError`)."""
    try:
        os.link(temporary, target)
    except FileExistsError:
        raise
    except OSError:  # a file system without hard links
        with target.open("x", encoding="utf-8") as stream:
            stream.write(temporary.read_text(encoding="utf-8"))


@contextlib.contextmanager
def _alone(root: Path) -> Iterator[None]:
    """One change at a time, over all processes. A file system without locks goes without."""
    folder = os.open(root, os.O_RDONLY)
    try:
        with contextlib.suppress(OSError):
            fcntl.flock(folder, fcntl.LOCK_EX)
        yield
    finally:
        os.close(folder)  # this gives the lock back


def lose(root: Path, record: OnceRecord, may: May | None = None) -> bool:
    """Say of a record that the answer was lost. It stays `started`. False when `may` says no."""
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / f"tmp-{uuid.uuid4().hex}"
    try:
        _write(temporary, lost(record))
        with _alone(root):
            now = read_record(root, record.hash)
            if not (may or own(record))(now) or (now is not None and now.state == DONE):
                return False
            os.replace(temporary, _path(root, record.hash))
            return True
    finally:
        temporary.unlink(missing_ok=True)


def lost(record: OnceRecord) -> OnceRecord:
    return replace(record, state=STARTED, outputs={}, at=now(), lost=True)


def finished(record: OnceRecord, outputs: dict[str, Any]) -> OnceRecord:
    return replace(record, state=DONE, outputs=outputs, at=now(), lost=False)


def said_skipped(record: OnceRecord) -> bool:
    """Whether it is `done` and the line counts as skipped: no job that failed removes that."""
    return record.state == DONE and record.skipped


def said_done(before: OnceRecord | None, now: OnceRecord | None) -> bool:
    """Whether `now` is `before` of which a person has said that it is done."""
    return (
        before is not None
        and now is not None
        and now == replace(before, state=DONE, lost=False, skipped=True, at=now.at)
    )


def finish(
    root: Path,
    record: OnceRecord,
    outputs: dict[str, Any],
    store: RunStore | None = None,
    may: May | None = None,
) -> bool:
    """Write `done` with the outputs. Their files are copied beside the record, because the run
    that made them may be removed. Without outputs no store is needed. False when `may` says no,
    or when the record changed while the files were copied; a person who said it is done does not
    count."""
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / f"tmp-{uuid.uuid4().hex}"
    files = root / f"{temporary.name}.files"
    try:
        seen = read_record(root, record.hash)
        _write(temporary, finished(record, keep_files(outputs, store, files)))
        with _alone(root):
            now = read_record(root, record.hash)
            changed = files.exists() and now != seen and not said_done(seen, now)
            if changed or not (may or own(record))(now):
                return False
            shutil.rmtree(_files(root, record.hash), ignore_errors=True)
            if files.exists():
                os.replace(files, _files(root, record.hash))
            os.replace(temporary, _path(root, record.hash))
            return True
    finally:
        temporary.unlink(missing_ok=True)
        shutil.rmtree(files, ignore_errors=True)


def matching(records: Sequence[OnceRecord], text: str) -> list[OnceRecord]:
    """The records that a text names: the start of a hash (6 characters or more), one part of a
    key, or a whole key with ` / ` between its parts."""
    return [
        record
        for record in records
        if by_hash(record, text) or text in record.key or text == " / ".join(record.key)
    ]


def by_hash(record: OnceRecord, text: str) -> bool:
    """Whether the text names this one record, by the start of its hash."""
    return len(text) >= 6 and record.hash.startswith(text.lower())


def remove(root: Path, record: OnceRecord, may: May | None = None) -> bool:
    """Remove a record, then its files. False when there is none, when `may` says no, or when it
    is a `done` without outputs, which a person or an `OTHERWISE` has said."""
    if not root.is_dir():
        return False
    with _alone(root):
        now = read_record(root, record.hash)
        if now is None or said_skipped(now) or not (may or own(record))(now):
            return False
        return _remove(root, record.hash)


def forget(root: Path, name: str) -> bool:
    """A person asks for it: remove a record of any state, also one that cannot be read. False
    when there is none."""
    if not root.is_dir():
        return False
    with _alone(root):
        return _remove(root, name)


def _remove(root: Path, name: str) -> bool:
    path = _path(root, name)
    there = path.exists()
    path.unlink(missing_ok=True)
    shutil.rmtree(_files(root, name), ignore_errors=True)
    return there


def named_files(value: Any) -> Iterator[str]:
    """The files and folders that the outputs of a record name."""
    if isinstance(value, list):
        for item in value:
            yield from named_files(item)
    elif isinstance(value, dict):
        for item in value.values():
            yield from named_files(item)
        named = next((key for key in _NAMES if isinstance(value.get(key), str)), None)
        if named is not None and value.get("root") == FOLDER:
            yield value[named]


def outputs_of(root: Path, record: OnceRecord, workdir: Path, relative: str) -> dict[str, Any]:
    """The outputs of a `done` record, with their files copied into the job's own folder."""
    return give_files(record.outputs, _files(root, record.hash), workdir, relative)


def keep_files(
    outputs: dict[str, Any], store: RunStore | None, files: Path, folder: str = ""
) -> dict[str, Any]:
    """Outputs whose files are copied to `files`, as a record holds them. `folder` is a part of
    each name, `<name>/`, that keeps the files of one writer apart."""
    if not outputs or store is None:
        return {}
    found: dict[str, Any] = _keep(outputs, store, files, folder, [])
    return found


def give_files(
    outputs: dict[str, Any], files: Path, workdir: Path, relative: str
) -> dict[str, Any]:
    """Outputs of a record as a job returns them, with their files copied to `workdir`."""
    found: dict[str, Any] = _give(outputs, files, workdir, relative)
    return found


class LocalOnce:
    """The records in a folder beside the runs."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def read(self, name: str) -> OnceRecord | None:
        return read_record(self.root, name)

    def list(self) -> list[OnceRecord]:
        return list_records(self.root)

    def start(self, record: OnceRecord) -> OnceRecord | None:
        return start(self.root, record)

    def lose(self, record: OnceRecord, may: May | None = None) -> bool:
        return lose(self.root, record, may)

    def finish(
        self,
        record: OnceRecord,
        outputs: dict[str, Any],
        store: RunStore | None = None,
        may: May | None = None,
        patient: bool = False,  # the lock makes every caller wait
    ) -> bool:
        return finish(self.root, record, outputs, store, may)

    def remove(self, record: OnceRecord, may: May | None = None) -> bool:
        return remove(self.root, record, may)

    def forget(self, name: str) -> bool:
        return forget(self.root, name)

    def ended(self, record: OnceRecord) -> bool:
        """Whether the run that wrote it is over: then no job of it works any more, and nothing can
        go on with it. Its journal says so. `run.json` also says `failed` after Ctrl-C, and
        still says it while a `resume` works."""
        path = self.root.parent / run_name(record.run) / "journal.jsonl"
        with contextlib.suppress(OSError, ValueError, AttributeError, IndexError):
            last = path.read_bytes().splitlines()[-1]
            return bool(json.loads(last).get("type") == RUN_FINISHED)
        return False

    def outputs_of(self, record: OnceRecord, workdir: Path, relative: str) -> dict[str, Any]:
        return outputs_of(self.root, record, workdir, relative)


def now() -> str:
    return datetime.now(UTC).isoformat()


def _write(path: Path, record: OnceRecord) -> None:
    path.write_text(json.dumps(record.to_json(), ensure_ascii=False, indent=2) + "\n", "utf-8")


_NAMES = ("$file", "$folder", "source")  # what names a path in a File, a Folder and a Rows


def _keep(value: Any, store: RunStore, files: Path, folder: str, taken: list[str]) -> Any:
    if isinstance(value, list):
        return [_keep(item, store, files, folder, taken) for item in value]
    if not isinstance(value, dict):
        return value
    out = {key: _keep(item, store, files, folder, taken) for key, item in value.items()}
    named = next((key for key in _NAMES if isinstance(value.get(key), str)), None)
    if named is None or value.get("root") != "run":
        return out
    source = local_file(value, Path(), store, named)
    name = f"{folder}{len(taken)}-{source.name}"
    taken.append(name)
    _copy(source, files / name)
    return {**out, named: name, "root": FOLDER}


def _give(value: Any, files: Path, workdir: Path, relative: str) -> Any:
    if isinstance(value, list):
        return [_give(item, files, workdir, relative) for item in value]
    if not isinstance(value, dict):
        return value
    out = {key: _give(item, files, workdir, relative) for key, item in value.items()}
    named = next((key for key in _NAMES if isinstance(value.get(key), str)), None)
    if named is None or value.get("root") != FOLDER:
        return out
    name = value[named]
    own_name = PurePosixPath(name).name  # without the folder of the writer
    _copy(files / name, workdir / own_name)
    return {**out, named: f"{relative}/{own_name}", "root": "run"}


def _copy(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, target, dirs_exist_ok=True)
    else:
        shutil.copyfile(source, target)
