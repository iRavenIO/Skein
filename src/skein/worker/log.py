"""StepLog: structured records in `step.jsonl`, and the text lines of `step.log` (docs/17)."""

from __future__ import annotations

import json
import logging
import math
import threading
import traceback
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from skein.model.job import StepJob
from skein.sdk.driver import map_strings
from skein.storage.store import RunStore

LEVELS = {"debug": logging.DEBUG, "info": logging.INFO, "warning": logging.WARNING, "error": 40}
DEFAULT_LEVEL = "info"


def append_bytes(store: RunStore, path: str, data: bytes) -> None:
    """Append to a file of the run store; whole writes, so lines from two writers interleave."""
    local = store.local_path(path)
    if local is None:
        previous = store.read_bytes(path) if store.exists(path) else b""
        store.write_bytes(path, previous + data)
        return
    local.parent.mkdir(parents=True, exist_ok=True)
    with local.open("ab") as stream:
        stream.write(data)


def json_safe(value: Any) -> Any:
    """`value` as JSON; what JSON cannot hold becomes its `repr`."""
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else repr(value)
    if isinstance(value, list | tuple):
        return [json_safe(item) for item in value]
    if isinstance(value, dict):
        return {(k if isinstance(k, str) else repr(k)): json_safe(v) for k, v in value.items()}
    return repr(value)


def timestamp() -> str:
    """UTC, ISO 8601 with milliseconds."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class JobLog:
    """The log of one job: counts records, filters by level, masks and writes `step.jsonl`."""

    def __init__(
        self, job: StepJob, store: RunStore, logger: logging.Logger, mask: Callable[[str], str]
    ) -> None:
        self.job, self.store, self.logger, self.mask = job, store, logger, mask
        self.path = f"{job.options.get('logdir', job.workdir)}/step.jsonl"
        self.threshold = str(job.options.get("log_level", DEFAULT_LEVEL))
        self.count = 0
        self.counting = threading.Lock()

    def step_log(self) -> StepLog:
        return StepLog(self, "step", None, {})

    def driver_log(self, binding: str) -> StepLog:
        return StepLog(self, "driver", binding, {})

    def write(
        self, level: str, source: str, driver: str | None, message: str, fields: dict[str, Any]
    ) -> None:
        if LEVELS[level] < LEVELS.get(self.threshold, LEVELS[DEFAULT_LEVEL]):
            return
        with self.counting:
            self.count += 1
            number = self.count
        job, context = self.job, self.job.log_context
        record: dict[str, Any] = {
            "ts": timestamp(),
            "level": level,
            "message": message,
            "source": source,
            "event": None,
            "feature": context.get("feature"),
            "run_id": job.run_id,
            "scenario": context.get("scenario"),
            "frame": context.get("frame"),
            "line": context.get("line"),
            "keyword": context.get("keyword"),
            "step": context.get("step"),
            "step_id": job.step,
            "execution": job.execution,
            "attempt": job.attempt,
            "phase": job.phase,
            "driver": driver,
            "record_id": f"{job.job_id}/{number}",
            "fields": json_safe(fields),
        }
        masked = map_strings(record, self.mask)
        line = json.dumps(masked, ensure_ascii=False, allow_nan=False) + "\n"
        append_bytes(self.store, self.path, line.encode())


class StepLog:
    """`ctx.log` and a driver's `self.log`: `debug`, `info`, `warning`, `error`, `exception`.

    Each call takes `(message, *args, **fields)`. `%` formatting of `args` works as in
    `logging`. The text goes to `step.log` and the console; the record, with its
    fields, goes to `step.jsonl`."""

    def __init__(
        self, job_log: JobLog, source: str, driver: str | None, fields: dict[str, Any]
    ) -> None:
        self._job_log, self._source, self._driver, self._bound = job_log, source, driver, fields

    def bind(self, **fields: object) -> StepLog:
        """A `StepLog` that adds `fields` to every record."""
        return StepLog(self._job_log, self._source, self._driver, {**self._bound, **fields})

    def _emit(
        self,
        level: str,
        message: str,
        args: tuple[object, ...],
        fields: dict[str, Any],
        failure: str = "",
    ) -> None:
        text = message
        if args:
            # As `logging` does: a single mapping gives the names of `%(name)s`.
            single = args[0] if len(args) == 1 else None
            try:
                text = message % (single if isinstance(single, Mapping) and single else args)
            except (KeyError, TypeError, ValueError):
                text = f"{message} {args!r}"
        extra = {**fields, "traceback": failure} if failure else dict(fields)
        shown = f"[{self._driver}] {text}" if self._driver else text
        if failure:
            shown = f"{shown}\n{failure.rstrip()}"
        self._job_log.logger.log(LEVELS[level], shown)
        self._job_log.write(level, self._source, self._driver, text, {**self._bound, **extra})

    def debug(self, message: str, /, *args: object, **fields: object) -> None:
        self._emit("debug", message, args, fields)

    def info(self, message: str, /, *args: object, **fields: object) -> None:
        self._emit("info", message, args, fields)

    def warning(self, message: str, /, *args: object, **fields: object) -> None:
        self._emit("warning", message, args, fields)

    def error(self, message: str, /, *args: object, **fields: object) -> None:
        self._emit("error", message, args, fields)

    def exception(self, message: str, /, *args: object, **fields: object) -> None:
        """Log at `error` level with the traceback of the exception being handled."""
        self._emit("error", message, args, fields, traceback.format_exc())
