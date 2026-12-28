"""What a command reads of a run whose files are in a remote store: brought to the local folder
first, when the store has more of it (docs/16 · The run store)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any

from skein.model.context import RunContext
from skein.model.origin import Origin, inside
from skein.model.serialize import from_json
from skein.model.stores import StoreError
from skein.sdk.loading import project_step_files
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout
from skein.storage.mirror import MirroredStore

if TYPE_CHECKING:
    from skein.api.project import Project

SMALL = ("plan.json", "context", "inputs.json", "staged.json", "skein.log", "engine", "services")
LARGE = ("files", "snapshot")  # the folders of a step whose files only an export needs


FINAL = ("passed", "skipped")  # a run that has ended so does not change


def run_ids(sk: Project) -> list[str]:
    """Every run of the store, oldest first; of the local folder too, where a run may be that
    never reached the store."""
    folder = sk.runs_dir()
    found = {p.parent.name for p in folder.glob("*/run.json")} if folder.is_dir() else set()
    return sorted(found.union(_there(sk)))


def _there(sk: Project) -> set[str]:
    try:
        if (remote := sk.remote_root()) is None:
            return set()
        with sk.asking():
            keys = [key.split("/") for key in remote.list("")]
    except StoreError as error:
        raise sk.store_error(error) from None
    return {parts[0] for parts in keys if len(parts) == 2 and parts[1] == "run.json"}


def run_states(sk: Project) -> Iterator[tuple[str, dict[str, Any]]]:
    """The `run.json` of every run, oldest first: the newer of the local one and that of the
    store. One that cannot be read is left out."""
    there = _there(sk)
    folder, remote = sk.runs_dir(), sk.remote_root() if there else None
    local = {p.parent.name for p in folder.glob("*/run.json")} if folder.is_dir() else set()
    for run_id in sorted(local | there):
        data = _state((folder / run_id / "run.json").read_bytes)
        if remote is not None and run_id in there and (data or {}).get("status") not in FINAL:
            key = f"{run_id}/run.json"
            try:
                with sk.asking(run_id):
                    newer = _state(partial(remote.get, key))
            except StoreError as error:
                raise sk.store_error(error) from None
            if data is None or (newer is not None and _finished(newer) >= _finished(data)):
                data = newer
        if data is not None:
            yield run_id, data


def _state(read: Callable[[], bytes]) -> dict[str, Any] | None:
    try:
        data = json.loads(read())
    except StoreError:
        raise
    except (OSError, ValueError, KeyError):
        return None
    return data if isinstance(data, dict) else None


def _finished(data: dict[str, Any]) -> str:
    return str(data.get("finished") or "")


def refresh(sk: Project, run_id: str, unreached: list[Exception] | None = None) -> Path:
    """Bring what the store has of a run and the local folder has not: its state, its journal,
    its context and the records of its steps, without the files that the steps made. A run that
    an engine on this machine works on is newer here, and stays. When the store does not answer,
    what is here is all there is, and the error goes into `unreached`; `ValueError` when that is
    nothing. Returns the local folder."""
    folder = sk.runs_dir() / run_id
    if sk.store_access() is None:
        return folder
    try:
        with sk.asking(run_id):
            store = sk.open_run(run_id)
            if isinstance(store, MirroredStore):
                _refresh(store)
    except StoreError as error:
        if not (folder / "run.json").is_file():
            raise sk.store_error(error) from None
        if unreached is not None:
            unreached.append(error)
    return folder


def _refresh(store: MirroredStore) -> None:
    layout = RunLayout(store.root.name, store)
    try:
        there = store.remote.get(store.key(layout.run_json))
    except KeyError:
        return
    journal = Journal(layout.journal, store)
    more = journal.behind()
    if more < 0:
        return
    local = store.root / layout.run_json
    if more > 0:
        journal.restore()
        for path in ("plan.json", "context"):
            store.forget_local(path)
    if more > 0 or not local.is_file() or _time(there) > _time(local.read_bytes()):
        store.forget_local(layout.run_json)
        store.read_bytes(layout.run_json)
    store.bring(SMALL)
    start = len(store.root.name) + 1
    names = [key[start:] for key in store.remote.list(store.key("steps") + "/")]
    store.bring([n for n in names if n.split("/")[2] not in LARGE])


def _time(data: bytes) -> str:
    """When this state of a run was written."""
    with suppress(ValueError, AttributeError):
        return str(json.loads(data).get("finished") or "")
    return ""


def context_of(folder: Path) -> RunContext | None:
    """The context of the main branch, as the run left it."""
    with suppress(OSError, ValueError, KeyError, TypeError):
        found: RunContext = from_json(
            RunContext, json.loads((folder / "context/root.json").read_text(encoding="utf-8"))
        )
        return found
    return None


def flow_of(sk: Project, data: dict[str, Any]) -> Path:
    """The flow file of a run in this project, which may be a copy of the one that the run
    started in."""
    root = Path(sk.root)
    file, origin = root / str(data["feature"]), Origin.of(data)
    if origin is None or origin.flow is None or inside(file, root) is not None:
        return file
    return root / origin.flow


def step_files(sk: Project, folder: Path) -> dict[str, str]:
    """The project's step files by the module name that the ids of their steps carry in the run
    of this folder."""
    root = Path(sk.root)
    origin = Origin.of(json.loads((folder / "run.json").read_text(encoding="utf-8")))
    known_as = origin.project if origin is not None else None
    found: dict[str, str] = {}
    for entry in sk.config.step_sources:
        if entry.endswith("/") or (root / entry).is_dir():
            found.update(project_step_files(root / entry, root, known_as))
    return found
