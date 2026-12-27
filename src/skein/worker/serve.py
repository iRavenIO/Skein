"""The job of a service: it builds the service, runs `serve` in a thread and says in the run store
when it is ready (docs/17 · Services of a run)."""

from __future__ import annotations

import json
import os
import threading
import time
import traceback
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from skein.model.job import StepJob
from skein.model.result import Result
from skein.sdk.driver import map_strings
from skein.sdk.services import Service, load_service, make_service
from skein.storage.services import (
    ADDRESS,
    BINDING,
    FAILED,
    READY,
    SERVE_ID,
    STARTING,
    STOPPED,
    read_json,
    write_json,
    write_state,
)
from skein.storage.store import RunStore
from skein.worker.log import append_bytes
from skein.worker.remote import Terminated, ends_on_request

POLL_S = (0.05, 0.5)  # how often `ready` is asked: at first, and at most


def is_service(job: StepJob) -> bool:
    return job.step == SERVE_ID


def serve(
    job: StepJob,
    project: Path,
    store: RunStore,
    mask: Callable[[str], str],
    environ: Mapping[str, str] | None = None,
) -> Result:
    given = job.params["service"]
    name, restarts, folder = given["name"], given["restarts"], job.options["logdir"]

    def note(text: str) -> None:
        append_bytes(store, f"{folder}/step.log", f"{mask(text)}\n".encode())

    def tell(state: str, address: str | None = None) -> None:
        write_state(store, name, state, address, restarts)

    address: str | None = None
    try:
        with ends_on_request():
            tell(STARTING)
            service = _made(given, project, os.environ if environ is None else environ)
            running = _Serving(service, note)
            running.start()
            address = _until_ready(service, running, store, folder, note)
            if address is not None:
                binding = service.binding(address)
                write_json(store, f"{folder}/{BINDING}", _checked(binding, mask))
                note(f"ready at {address}")
                tell(READY, address)
            running.join()
            message = running.error or "serve() returned"
    except Terminated:
        tell(STOPPED, address)
        return Result(1, reason="interrupted", message="stopped", retryable=False)
    except Exception as error:
        note(traceback.format_exc())
        message = f"{type(error).__name__}: {error}"
    tell(FAILED, address)
    return Result(1, reason="error", message=mask(message), retryable=False)


def _made(given: Mapping[str, Any], project: Path, environ: Mapping[str, str]) -> Service:
    secrets = {}
    for path, variable in given["secret_settings"].items():
        if variable not in environ:
            raise ValueError(f"setting {path} of the service: {variable} is not set")
        secrets[path] = environ[variable]
    return make_service(load_service(given["use"], project), given["settings"], secrets)


class _Serving(threading.Thread):
    """`serve`, beside the questions whether it is ready. The end of the process ends it."""

    def __init__(self, service: Service, note: Callable[[str], None]) -> None:
        super().__init__(name="skein-service", daemon=True)
        self.service, self.note = service, note
        self.error = ""

    def run(self) -> None:
        try:
            self.service.serve()
        except BaseException as error:
            self.error = f"{type(error).__name__}: {error}"
            self.note(traceback.format_exc())


def _until_ready(
    service: Service,
    running: _Serving,
    store: RunStore,
    folder: str,
    note: Callable[[str], None],
) -> str | None:
    """The address once the service answers and the engine has told it; None when it ended."""
    pause, longest = POLL_S
    said = ""
    while running.is_alive():
        try:
            answers = bool(service.ready())
        except Exception as error:  # nothing listens yet, for example
            answers, text = False, f"not ready: {type(error).__name__}: {error}"
            if text != said:
                note(text)
                said = text
        if answers and (found := read_json(store, f"{folder}/{ADDRESS}")) is not None:
            return str(found["address"])
        time.sleep(pause)
        pause = min(pause * 2, longest)
    return None


def _checked(binding: Any, mask: Callable[[str], str]) -> dict[str, Any]:
    """The driver of the service as the engine gets it. It goes into the run store."""
    if not isinstance(binding, dict) or not isinstance(binding.get("use"), str):
        raise TypeError('binding() must return {"use": "module:Class", "settings": {…}}')
    settings = binding.get("settings", {})
    if binding.keys() - {"use", "settings"} or not isinstance(settings, dict):
        raise TypeError("binding() must return only use and settings")
    json.dumps(settings, allow_nan=False)
    if map_strings(settings, mask) != settings:
        raise ValueError("binding() holds a secret; its settings go into the run store")
    return {"use": binding["use"], "settings": settings}
