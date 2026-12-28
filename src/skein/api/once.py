"""The records of `ONCE` of a project (docs/11 · `skein once`)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from typing import Any

from skein.storage import once
from skein.storage.once_remote import Records


def _shown(record: once.OnceRecord) -> dict[str, Any]:
    return {"hash": record.hash, **record.to_json()}


def records(place: Records, flow: str | None = None) -> list[dict[str, Any]]:
    return [_shown(record) for record in place.list() if flow is None or record.key[1] == flow]


def _named(place: Records, which: str, project: str) -> tuple[list[once.OnceRecord], int]:
    """The records that a text names, and how many of other projects it leaves. Projects can share
    a store, and one part of a key, such as the name of a line, may be in the keys of them all."""
    found = once.matching(place.list(), which)
    ours = [
        one
        for one in found
        if one.key[:1] == (project,) or once.by_hash(one, which) or which == " / ".join(one.key)
    ]
    return ours, len(found) - len(ours)


def of_others(place: Records, which: str, project: str) -> int:
    return _named(place, which, project)[1]


class Halted(Exception):
    """`forget` or `done` stopped after it had changed records; its cause says why."""

    def __init__(self, action: str, made: list[str], named: int) -> None:
        super().__init__(action)
        self.action, self.made, self.named = action, made, named


def forget(place: Records, which: str, project: str, dry_run: bool = False) -> list[dict[str, Any]]:
    found, _ = _named(place, which, project)
    if not dry_run:
        made: list[str] = []
        for record in found:
            try:
                place.forget(record.hash)
            except Exception as error:
                if not made:
                    raise
                raise Halted("forget", made, len(found)) from error
            made.append(record.hash)
    return [_shown(record) for record in found]


def done(
    place: Records,
    which: str,
    project: str,
    dry_run: bool = False,
    ended: Callable[[], set[str]] = set,
) -> list[dict[str, Any]]:
    """What was done and is now said to be done. Nobody has the outputs, so the line counts as
    skipped in a later run. A record that is `done` keeps its outputs. A record that only says
    `started` may be of a job that works now, unless its run is one of `ended()`; so a person must
    name it by its hash."""
    named = [one for one in _named(place, which, project)[0] if one.state != once.DONE]
    open_ = [one for one in named if not one.lost and not once.by_hash(one, which)]
    over = ended() if open_ else set()
    found = [replace(one, skipped=True) for one in named if one not in open_ or one.run in over]
    if not dry_run:
        named, found, made = found, [], []
        for one in named:
            try:
                if place.finish(one, {}, may=_still(one)):
                    found.append(once.finished(one, {}))
                    made.append(one.hash)
            except Exception as error:
                if not made:
                    raise
                raise Halted("done", made, len(named)) from error
    return [_shown(record) for record in found]


def _still(record: once.OnceRecord) -> once.May:
    """Whether the record is as the person saw it."""
    return lambda now: now is not None and replace(now, skipped=True) == record
