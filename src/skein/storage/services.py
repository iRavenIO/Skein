"""The files of the services of a run: `services/<name>/service.json` says how each is
(docs/17 · Services of a run)."""

from __future__ import annotations

import json
from typing import Any

from skein.storage.store import RunStore

SERVE_ID = "skein.builtin.serve:serve"  # the built-in step whose job is a service
FOLDER = "services"
STARTING, READY, FAILED, STOPPED = "starting", "ready", "failed", "stopped"
RECORDS = ("service.started", "service.ended")  # in the journal
ADDRESS = "address.json"  # in the folder of the job: the engine tells the worker its address
BINDING = "binding.json"  # there too: the worker tells the engine the driver to use


def state_path(name: str) -> str:
    return f"{FOLDER}/{name}/service.json"


def write_state(store: RunStore, name: str, state: str, address: str | None, restarts: int) -> None:
    data = {"state": state, "address": address, "restarts": restarts}
    write_json(store, state_path(name), data)


def write_json(store: RunStore, path: str, data: dict[str, Any]) -> None:
    store.write_bytes(path, (json.dumps(data, ensure_ascii=False) + "\n").encode())


def read_json(store: RunStore, path: str) -> dict[str, Any] | None:
    """The object in a file; None while there is none, or not all of it."""
    try:
        data = json.loads(store.read_bytes(path))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def service_states(store: RunStore) -> list[dict[str, Any]]:
    """`{name, state, address, restarts}` of every service of a run."""
    if not store.exists(FOLDER):
        return []
    names = sorted({path.split("/")[1] for path in store.list(FOLDER) if path.count("/") > 1})
    found = ((name, read_json(store, state_path(name))) for name in names)
    return [{"name": name, **data} for name, data in found if data is not None]
