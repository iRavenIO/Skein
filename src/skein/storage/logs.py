"""Append to the core log of a run."""

from datetime import UTC, datetime

from skein.storage.store import RunStore


def append_log(store: RunStore, path: str, message: str) -> None:
    target = store.local_path(path)
    if target is None:
        raise OSError("V1 logs require a local run store")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as stream:
        stream.write(f"{datetime.now(UTC).isoformat()} {message.rstrip()}\n")
