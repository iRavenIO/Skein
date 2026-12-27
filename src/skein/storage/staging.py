"""Input files in the run store, for workers that do not share the folders of the engine (docs/16 ·
Input files). An object is named by its content, so the same file is sent once."""

from __future__ import annotations

import os
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from skein.model.stores import RemoteRoot
from skein.storage.fingerprints import Fingerprints, fingerprint, stamp
from skein.storage.paths import INPUTS, folder_files, is_staged, staged_place

# The built-in step whose job sends the files.
STAGE_ID = "skein.builtin.staging:StageInputs"
TIME = 946_684_800  # of every file from the store: the first second of 2000


@dataclass(frozen=True)
class Staged:
    """One file or folder in the store. The files of a folder are under its key."""

    key: str
    name: str  # of the file as the user has it: its ending says what it holds
    size: int
    stamp: str  # of the original, to see whether it is still what was sent
    folder: bool = False

    def is_still(self, path: Path) -> bool:
        return stamp(path) == self.stamp

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def staged_in(value: Any) -> Iterator[tuple[str, str, bool]]:
    """Each staged input in the values of a job: its key, its place and whether it is a folder."""
    if isinstance(value, list):
        for item in value:
            yield from staged_in(item)
    elif isinstance(value, dict):
        if is_staged(value):
            name = next(k for k in ("$file", "$folder", "source") if k in value)
            yield str(value[name]), staged_place(value, name), name == "$folder"
        for item in value.values():
            yield from staged_in(item)


def size_of(path: Path) -> int:
    if path.is_dir():
        return sum((path / name).stat().st_size for name in folder_files(path))
    return path.stat().st_size


def send(remote: RemoteRoot, path: Path, known: Fingerprints) -> Staged:
    """Put a file, or the files of a folder, into the store. What is there is not sent again."""
    found = fingerprint(path, known)
    key = f"{INPUTS}/{found['sha256']}"
    folder = path.is_dir()
    size = size_of(path)
    files = {f"{key}/{name}": path / name for name in folder_files(path)} if folder else {key: path}
    there = set(remote.list(key))
    sent = []
    for name, file in files.items():
        if name not in there:
            remote.upload(file, name)
            sent.append(name)
    if stamp(path) != found["stamp"]:
        # The name must not promise a content that the object does not have.
        for name in sent:
            remote.delete(name)
        raise ValueError(f"{path} changed while it was sent to the run store")
    return Staged(key, path.name, size, found["stamp"], folder)


def bring(remote: RemoteRoot, key: str, target: Path, folder: bool) -> None:
    """Copy a staged input to `target`, which it leaves alone when it is there. Its files get the
    same time everywhere, so that equal inputs give equal results."""
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.part")
    try:
        if not folder:
            remote.download(key, temporary)
            os.utime(temporary, (TIME, TIME))
        else:
            temporary.mkdir(exist_ok=True)
            for name in remote.list(f"{key}/"):
                file = temporary / name[len(key) + 1 :]
                if not file.resolve().is_relative_to(temporary.resolve()):
                    raise ValueError(f"{name} is not a file of the folder")
                file.parent.mkdir(parents=True, exist_ok=True)
                remote.download(name, file)
                os.utime(file, (TIME, TIME))
    except KeyError:
        raise FileNotFoundError(f"the run store has no input {key}") from None
    temporary.replace(target)
