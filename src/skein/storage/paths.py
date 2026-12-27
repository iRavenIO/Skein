"""Where a file value points (docs/09 · File values). A file is named with its root:

- `project`: a path relative to the project root;
- `run`: a path relative to the run folder;
- `abs`: the absolute path of a file outside both. Skein reads it and never writes there;
- `store`: `inputs/<hash>`, an input file that is in the run store, with its `name`.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from skein.storage.store import DirectoryStore, RunStore

INPUTS = "inputs"  # the input files in the root of a store, beside the runs
_STAGED = re.compile(rf"{INPUTS}/[0-9a-f]{{64}}")


def file_value(text: str, project: Path, key: str = "$file") -> dict[str, Any]:
    """The file value of a path given as text: a literal, an input or a config value. A
    relative path starts at the project root. The value of a folder has the key `$folder`."""
    path = Path(os.path.abspath(project / text))
    real, root = path.resolve(), project.resolve()
    if not real.is_relative_to(root):
        return {key: str(path), "root": "abs"}
    plain = not Path(text).is_absolute() and ".." not in Path(text).parts
    return {key: text if plain else str(real.relative_to(root)), "root": "project"}


def local_file(value: dict[str, Any], project: Path, store: RunStore, key: str = "$file") -> Path:
    """The local path of a file value, a folder value (`key="$folder"`) or a source
    (`key="source"`). It is not checked that it exists. Raises
    `ValueError` for a path that leaves its root."""
    name, root = value.get(key), value.get("root")
    if not isinstance(name, str) or not name:
        raise ValueError("a file value must name its file")
    if root == "abs":
        if not Path(name).is_absolute():
            raise ValueError(f"{name} is not an absolute path")
        return Path(name)
    if root == "project":
        return DirectoryStore(project).local_path(name)
    if root not in ("run", "store"):
        raise ValueError(
            f"{name} names no root (project, run, abs or store); URIs are read by drivers only"
        )
    if root == "store":
        run = store.local_path("")
        path = None if run is None else run.parent / staged_place(value, key)
    else:
        path = store.local_path(name)
    if path is None:
        raise ValueError(f"{name} is not a local file")
    return path


def is_staged(value: object) -> bool:
    """Whether a value of a job is an input in the root of the store."""
    return isinstance(value, Mapping) and value.get("root") == "store"


def staged_place(value: Mapping[str, Any], key: str) -> str:
    """Where an input from the store is, beside the folder of the run: `inputs/<hash>/<name>`."""
    where = str(value.get(key))
    name = str(value.get("name") or where.rpartition("/")[2])
    if not _STAGED.fullmatch(where) or name in (".", "..") or "/" in name or "\0" in name:
        raise ValueError(f"{where} is not an input in the run store")
    return f"{where}/{name}"


def folder_files(path: Path) -> tuple[str, ...]:
    """The files under a folder as sorted relative POSIX paths, without those whose name, or
    the name of a folder above them, starts with a dot. Links to folders are not followed."""
    if not path.is_dir():
        raise NotADirectoryError(f"{path} is not a folder")
    found = []
    for folder, folders, names in os.walk(path):
        folders[:] = [name for name in folders if not name.startswith(".")]
        for name in names:
            file = Path(folder, name)
            if not name.startswith(".") and file.is_file():
                found.append(file.relative_to(path).as_posix())
    return tuple(sorted(found))
