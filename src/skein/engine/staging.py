"""The input files of a run in its store (docs/16 · Input files): a line whose worker shares no
folder with the engine gets each local file from there."""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path
from typing import Any

from skein.builtin.staging import StageInputs
from skein.engine.beside import Beside
from skein.model.origin import Origin
from skein.model.serialize import from_json
from skein.sdk.values import is_value
from skein.storage.paths import file_value, is_staged, local_file, staged_place
from skein.storage.staging import Staged, bring, staged_in
from skein.storage.store import DirectoryStore

NAME = "staged.json"
KEYS = ("$file", "$folder", "source")


class StagingError(ValueError):
    """An input file cannot be put into the run store."""


class Staging:
    """What the run has in the store: the path of an input, as a file value has it, to the
    object. It is kept in `staged.json`, so a resume reads the same bytes, also where the
    original is not."""

    def __init__(
        self,
        store: DirectoryStore,
        root: str | Path,
        beside: Beside,
        log: Callable[[str, int], None] | None = None,
        origin: Origin | None = None,
    ) -> None:
        self.store, self.root, self.beside, self.log = store, Path(root), beside, log
        self.origin = origin  # where the project was, when it is a copy here
        self.rehash = False
        self.known: dict[str, Staged] = {}
        if store.shared is not None and store.exists(NAME):
            data = json.loads(store.read_bytes(NAME))
            self.known = {path: from_json(Staged, item) for path, item in data.items()}

    def send(self, paths: Iterable[Path]) -> None:
        """Put these files and folders into the store, by one job; not those that are there."""
        names = {str(path): _name(path, self.root) for path in paths}
        new = {path: name for path, name in names.items() if name not in self.known}
        if not new:
            return
        params = {"paths": list(new), "rehash": self.rehash}
        result = self.beside.run(StageInputs, "staging", params)
        if result.code != 0:
            raise StagingError(f"an input cannot be put into the run store: {result.message}")
        for path, item in result.outputs["staged"].items():
            found = from_json(Staged, item)
            # A path as it was written may be the absolute one: elsewhere it names nothing.
            self.known[new[path]] = self.known[path] = found
            if self.log is not None:
                text = f"input: {new[path]} is {found.key}, {found.size} bytes"
                self.log(text, logging.INFO)
        data = {path: item.to_json() for path, item in self.known.items()}
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        self.store.write_bytes(NAME, text.encode())

    def for_job(self, value: Any, access: str) -> Any:
        """The values of a job as its worker can read them: with access `sync` each local file
        is one in the store; else a file that is only in the store is brought here."""
        if self.store.shared is None:
            return value
        if access == "sync":
            self.send(self.local(value))
            return self._mapped(value, away=True)
        value = self._mapped(value, away=False)
        self.fetch(value)
        return value

    def fetch(self, value: Any) -> None:
        """Bring the staged inputs of a value to this machine."""
        remote = self.store.shared
        assert remote is not None
        for key, place, folder in staged_in(value):
            bring(remote, key, self.store.root.parent / place, folder)

    def value_of(self, text: str, key: str = "$file") -> dict[str, Any]:
        """The file value of a path. One that leads out of the project, and to nothing in this
        copy of it, means the place where it led to when the run started."""
        value = file_value(text, self.root, key)
        if self.origin is None or value["root"] != "abs" or Path(value[key]).exists():
            return value
        before = os.path.abspath(Path(self.origin.project) / text)
        return {**value, key: before} if before in self.known else value

    def of(self, value: Any) -> Any:
        """The source of a `PER` line: the one in the store when the original is not here."""
        file = self.value_of(value) if isinstance(value, str) else value
        moved = self._mapped(file, away=False)
        if not is_staged(moved):
            return value
        return {**moved, "size": self.known[file["$file"]].size}

    def local(self, value: Any) -> Iterator[Path]:
        """The files and folders of this machine that a value names."""
        if isinstance(value, list):
            for item in value:
                yield from self.local(item)
        elif isinstance(value, dict):
            if (key := _key(value)) is not None and value[key] not in self.known:
                path = local_file(value, self.root, self.store, key)
                if path.exists():  # else the worker says that it is not there
                    yield path
            for item in value.values():
                yield from self.local(item)

    def _mapped(self, value: Any, away: bool) -> Any:
        if isinstance(value, list):
            return [self._mapped(item, away) for item in value]
        if not isinstance(value, dict):
            return value
        value = {name: self._mapped(item, away) for name, item in value.items()}
        if not away and is_staged(value):
            return self._original(value) or value
        key = _key(value)
        if key is None or value[key] not in self.known:
            return value
        if not away and local_file(value, self.root, self.store, key).exists():
            return value
        found = self.known[value[key]]
        moved = {**value, key: found.key, "root": "store", "name": found.name}
        if is_value(value):
            moved["snapshot"] = True  # the object is what was sent, whatever happens here
        return moved

    def _original(self, value: dict[str, Any]) -> dict[str, Any] | None:
        """The local file that a staged input was made of, while it is unchanged."""
        key = next(k for k in KEYS if k in value)
        for path, item in self.known.items():
            if item.key != value[key]:
                continue
            local = self.root / path
            if local.exists() and item.is_still(local):
                plain = {name: part for name, part in value.items() if name != "name"}
                return {**plain, **file_value(path, self.root, key)}
        staged_place(value, key)
        return None


def _key(value: dict[str, Any]) -> str | None:
    """The key of a value that names a file outside the run by its path, or None."""
    if value.get("root") not in ("project", "abs"):
        return None
    return next((k for k in KEYS if isinstance(value.get(k), str)), None)


def _name(path: Path, root: Path) -> str:
    """The path as a file value has it."""
    return str(file_value(str(path), root)["$file"])
