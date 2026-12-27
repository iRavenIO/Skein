"""The records of `ONCE` in a remote store (docs/09 · Once records): `once/<hash>.json` and the
files of its outputs under `once/<hash>.files/`. The store has the only copy.

The only condition that a store knows is that an object is not there yet. So who changes a
record first makes a claim for the version it has read, `once/<hash>.claims/<version>.<n>`,
which one of several writers can win, and then reads the record again. The owner of a record,
the writer without a `may`, waits for a claim that another has. A writer with a `may` does not
wait, because the record it saw is then changing.

A claim is held for a few small requests only. Files can take longer than a claim lives, so a job
that has files to upload first makes the record its own, `started`, and gives the claim back.
After the upload it claims and reads again. Each writer uploads into its own folder below
`once/<hash>.files/`.

A store that is not `conditional` ignores the condition of a put, so every claim is won. There
all of this holds only for writers that come one after the other."""

from __future__ import annotations

import contextlib
import hashlib
import json
import tempfile
import time
import uuid
from collections.abc import Iterable, Iterator
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from skein.model.stores import RemoteRoot
from skein.storage import once
from skein.storage.once import DONE, FOLDER, STARTED, May, OnceRecord, own
from skein.storage.store import RunStore

STALE_S = 600.0  # a claim that is older is of a job that is gone
WAIT_FIRST_S = 0.05  # before the owner asks again for a claim; then twice as long each time
WAIT_S = 10.0  # after this long the owner gives up
FORGET_AGAIN = 5  # how often `forget` without a claim removes a record that is written again


class RemoteOnce:
    """The functions of `storage/once.py` on the objects of a store."""

    def __init__(self, remote: RemoteRoot) -> None:
        self.remote = remote

    def _key(self, name: str) -> str:
        return f"{FOLDER}/{name}.json"

    def _files(self, name: str) -> str:
        return f"{FOLDER}/{name}.files/"

    def _put(self, record: OnceRecord, *, if_absent: bool) -> bool:
        text = json.dumps(record.to_json(), ensure_ascii=False, indent=2) + "\n"
        return self.remote.put(self._key(record.hash), text.encode(), if_absent=if_absent)

    def read(self, name: str) -> OnceRecord | None:
        try:
            text = self.remote.get(self._key(name))
        except KeyError:
            return None
        return once.parse_record(
            text.decode(errors="replace"), name, f"the object {self._key(name)}"
        )

    def list(self) -> list[OnceRecord]:
        """Every record that can be read, the oldest first."""
        found = []
        for key in self.remote.list(f"{FOLDER}/"):
            path = PurePosixPath(key)
            if len(path.parts) != 2 or path.suffix != ".json":
                continue
            try:
                record = self.read(path.stem)
            except ValueError:
                continue
            if record is not None:
                found.append(record)
        return sorted(found, key=lambda record: (record.at, record.hash))

    def start(self, record: OnceRecord) -> OnceRecord | None:
        """Write `started`, unless there is a record: then that one is returned and nothing is
        written. The condition of the put decides between two jobs."""
        while True:
            if not self.remote.conditional and (before := self.read(record.hash)) is not None:
                return before
            started = replace(record, state=STARTED, outputs={}, at=once.now())
            if self._put(started, if_absent=True):
                return None
            before = self.read(record.hash)
            if before is not None:  # else it was removed just now: try again
                return before

    def lose(self, record: OnceRecord, may: May | None = None) -> bool:
        """Say of a record that the answer was lost. False when `may` says no."""
        with self._change(record, may) as (allowed, now):
            if not allowed or (now is not None and now.state == DONE):
                return False
            return self._put(once.lost(record), if_absent=now is None)

    def finish(
        self,
        record: OnceRecord,
        outputs: dict[str, Any],
        store: RunStore | None = None,
        may: May | None = None,
        patient: bool = False,
    ) -> bool:
        """Write `done` with the outputs, after their files. Until then the record says
        `started`, so that no other job reads the files. False when `may` says no, or when after
        the upload the record is not the one that this call wrote (a person who said it is done
        does not count). `patient` waits for a claim as the owner does: for a job that gives a
        `may` for its own record."""
        with tempfile.TemporaryDirectory(prefix="skein-once-") as folder:
            files = Path(folder)
            writer = f"{uuid.uuid4().hex[:12]}/"
            kept = once.keep_files(outputs, store, files, writer)
            uploads = [path for path in sorted(files.rglob("*")) if path.is_file()]
            with self._change(record, may, patient) as (allowed, now):
                if not allowed:
                    return False
                if not (now is None or now.state == DONE or uploads):
                    # A record that only says `started` may be of a job that uploads: a person
                    # who says it is done takes none of its files.
                    busy = now.state == STARTED and not now.lost
                    keeps = may is not None and not outputs and busy
                    return self._write_done(once.finished(record, kept), keeps=keeps)
                started = replace(
                    record,
                    state=STARTED,
                    outputs={},
                    at=once.now(),
                    lost=False,
                    skipped=False,
                    writer=writer.rstrip("/"),
                )
                if not self._put(started, if_absent=now is None):
                    return False  # another job has started just now

            def mine(found: OnceRecord | None) -> bool:
                """The record as this call wrote it: a second copy of the job has its identity."""
                return found == started or once.said_done(started, found)

            # What was claimed is written over, so the last write needs a claim of its own.
            sent: list[str] = []
            try:
                for path in uploads:
                    sent.append(self._files(record.hash) + path.relative_to(files).as_posix())
                    self.remote.upload(path, sent[-1])
            except Exception:
                with contextlib.suppress(OSError):
                    self._delete(sent)
                    self._put_back(started, now)
                raise
            with self._change(started, mine, patient=True) as (allowed, _):
                if allowed:
                    return self._write_done(once.finished(record, kept), sent)
            self._delete(sent)  # no record names them
            return False

    def _write_done(self, done: OnceRecord, sent: Iterable[str] = (), keeps: bool = False) -> bool:
        """The last write, under the claim. Then the files that the record does not name go: they
        are listed before it, so that none is of a writer that comes after."""
        others = [] if keeps else self.remote.list(self._files(done.hash))
        written = self._put(done, if_absent=False)
        if written:
            self._delete(key for key in others if key not in set(sent))
        return written

    def _put_back(self, started: OnceRecord, before: OnceRecord | None) -> None:
        """After an upload that failed: a lost answer, or what a person said, is there again, so
        that a later run finds it."""
        if before is None or not (before.lost or (before.state == DONE and not before.outputs)):
            return
        with self._change(started, lambda now: now == started, patient=True) as (allowed, _):
            if allowed:
                self._put(before, if_absent=False)

    def ended(self, record: OnceRecord) -> bool:
        """Whether the run that wrote it is known to have ended: not here. Only a folder has the
        runs beside the records."""
        return False

    def _delete(self, keys: Iterable[str]) -> None:
        for key in keys:
            self.remote.delete(key)

    def remove(self, record: OnceRecord, may: May | None = None) -> bool:
        """Remove a record, then its files. False when there is none, when `may` says no, when
        it is a `done` without outputs, which a person or an `OTHERWISE` has said, or when the
        owner asks and another copy of the job uploads."""
        with self._change(record, may) as (allowed, now):
            if not allowed or now is None or once.said_skipped(now):
                return False
            if now.state == STARTED and now.writer and not now.lost:
                # Another call of `finish` uploads: its step has succeeded, so the owner that
                # failed is a second copy, and the record stays. A job writes no `writer`
                # before its own step has succeeded.
                if may is None:
                    return False
                # Its files are its own to remove.
                self.remote.delete(self._key(record.hash))
                return True
            return self._remove(record.hash)

    def forget(self, name: str) -> bool:
        """A person asks for it: remove a record of any state, also one that cannot be read.
        False when there is none."""
        claims: list[str] = []
        with contextlib.suppress(ValueError):  # one that cannot be read has no version to claim
            found = self.read(name)
            if found is not None:
                # So that no job writes it between these requests; after the wait it goes anyway.
                with self._change(found, lambda now: True, patient=True) as (claimed, _):
                    if claimed:
                        claims = self.remote.list(self._claims(name))
                        there = self._remove(name)
                if claimed:
                    self._delete(claims)
                    return there
        claims = self.remote.list(self._claims(name))  # none of a record that comes after
        there = self._remove(name)
        for _ in range(FORGET_AGAIN):  # a job that holds the claim may write it once more
            if not self._remove(name):
                break
        self._delete(claims)
        return there

    def _remove(self, name: str) -> bool:
        files = self.remote.list(self._files(name))  # not those that a later job writes
        there = self._key(name) in self.remote.list(self._key(name))
        self.remote.delete(self._key(name))
        for key in files:
            self.remote.delete(key)
        return there

    def _claims(self, name: str) -> str:
        return f"{FOLDER}/{name}.claims/"

    @contextlib.contextmanager
    def _change(
        self, record: OnceRecord, may: May | None, patient: bool = False
    ) -> Iterator[tuple[bool, OnceRecord | None]]:
        """Whether the record may be changed, and what it is now. Inside, the caller holds the
        claim of that version, when there is a record."""
        allowed = may or own(record)
        patient = patient or may is None
        until, pause = time.monotonic() + WAIT_S, WAIT_FIRST_S
        while True:
            now = self.read(record.hash)
            if not allowed(now):
                yield False, now
                return
            if now is None:
                yield True, now
                return
            claim = self._claim(now)
            if claim is not None:
                try:
                    again = self.read(record.hash)
                    if again == now or not patient:
                        yield again == now, again
                        return
                finally:
                    self._give_back(claim)
            if not patient or time.monotonic() >= until:
                yield False, now
                return
            time.sleep(pause)
            pause = min(pause * 2, 1.0)

    def _give_back(self, claim: str) -> None:
        """Remove a claim, after the older ones of its version that it has taken over."""
        version, number = claim.rsplit(".", 1)
        self._delete(f"{version}.{older}" for older in range(1, int(number) + 1))

    def _claim(self, record: OnceRecord) -> str | None:
        """The right to change this version of the record, or None when another job has it."""
        text = json.dumps(record.to_json(), sort_keys=True)
        version = self._claims(record.hash) + hashlib.sha256(text.encode()).hexdigest()[:16]
        number = 1
        while True:
            key = f"{version}.{number}"
            # `by` makes each claim another one, so that a put that is sent twice finds its own.
            data = json.dumps({"by": uuid.uuid4().hex, "at": once.now()}).encode()
            if self.remote.put(key, data, if_absent=True):
                return key
            try:
                at = datetime.fromisoformat(json.loads(self.remote.get(key))["at"])
            except KeyError:
                return None  # given back just now, so the record has changed
            if (datetime.now(UTC) - at).total_seconds() < STALE_S:
                return None
            number += 1

    def outputs_of(self, record: OnceRecord, workdir: Path, relative: str) -> dict[str, Any]:
        """The outputs of a `done` record, with their files fetched into the job's own folder."""
        start = self._files(record.hash)
        with tempfile.TemporaryDirectory(prefix="skein-once-") as folder:
            files = Path(folder)
            for name in once.named_files(record.outputs):
                named = start + name
                for key in self.remote.list(named):
                    if key == named or key.startswith(f"{named}/"):
                        target = files / key.removeprefix(start)
                        target.parent.mkdir(parents=True, exist_ok=True)
                        self.remote.download(key, target)
            return once.give_files(record.outputs, files, workdir, relative)


Records = once.LocalOnce | RemoteOnce


def records_of(store: RunStore) -> Records:
    """Where the records of the project of this run are."""
    remote = getattr(store, "shared", None)
    return RemoteOnce(remote) if remote is not None else once.LocalOnce(once.once_root(store))
