"""The driver calls of one job: a record per call in `calls.jsonl`, and the metrics made from
them (docs/08 · Call records)."""

from __future__ import annotations

import json
import secrets
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from skein.model.job import StepJob
from skein.sdk.calls import OpenCall, Recorder
from skein.sdk.driver import DriverError, capability_flags, map_strings
from skein.storage.journal import MAIN
from skein.storage.store import RunStore
from skein.worker.capture import FOLDER, size, write_capture
from skein.worker.log import append_bytes, json_safe

FILE = "calls.jsonl"


def _time(at: datetime) -> str:
    return at.isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class CallRecord:
    """One line of `calls.jsonl`."""

    binding: str
    capability: str
    started: str  # UTC, ISO 8601
    duration_s: float
    outcome: str  # ok or error
    kind: str | None = None  # of a DriverError; `error` for any other exception
    retries: int = 0
    dropped: list[str] = field(default_factory=list)  # settings the provider did not accept
    input_tokens: int | None = None
    output_tokens: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    line: int | None = None
    branch: str | None = None  # of the run (docs/03 · Branches)
    span_id: str = ""
    parent_span_id: str | None = None  # the span of the line's execution, from job.json
    error_data: dict[str, Any] = field(default_factory=dict)  # the `data` of a DriverError
    # Each try of a call that was made more than once: `started`, `duration_s` and `kind`.
    tries: list[dict[str, Any]] = field(default_factory=list)
    content: str | None = None  # the file of the run with the request and the answer (docs/17)
    result_bytes: int | None = None  # the size of the answer; None for a call that failed
    flags: dict[str, bool] = field(default_factory=dict)  # `read_only` and `idempotent`
    once: str | None = None  # the hash of the ONCE record of the job
    otherwise: str | None = None  # the step, when it runs under OTHERWISE
    failure: dict[str, Any] | None = None  # then: why the line failed, as `ctx.failure`


class CallLog:
    """Writes the records of one job. The calls may come from several threads."""

    def __init__(self, job: StepJob, store: RunStore, mask: Callable[[str], str]) -> None:
        self.job, self.store, self.mask = job, store, mask
        self.path = f"{job.options.get('logdir', job.workdir)}/{FILE}"
        self.records: list[CallRecord] = []
        self._changed = False  # whether a call was made that does more than read
        self._errors: list[BaseException] = []  # those of the recorded calls
        self._lock = threading.Lock()

    def recorder(self, binding: str) -> Recorder:
        def record(call: OpenCall, error: BaseException | None) -> None:
            self._write(binding, call, error)

        return record

    def _write(self, binding: str, call: OpenCall, error: BaseException | None) -> None:
        kind = error.kind if isinstance(error, DriverError) else "error" if error else None
        parts = (self.job.traceparent or "").split("-")
        span_id = secrets.token_hex(8)
        read_only, idempotent = capability_flags(type(call.driver), call.capability)
        record = CallRecord(
            binding,
            call.capability,
            _time(call.started),
            round(call.seconds, 6),
            "error" if error else "ok",
            kind,
            call.retries,
            list(call.dropped),
            call.input_tokens,
            call.output_tokens,
            json_safe(call.extra),
            self.job.log_context.get("line"),
            self.job.branch if self.job.branch != MAIN else None,
            span_id,
            parts[2] if len(parts) == 4 else None,
            json_safe(error.data) if isinstance(error, DriverError) else {},
            [
                {"started": _time(t.started), "duration_s": round(t.seconds, 6), "kind": t.kind}
                for t in (call.tries if len(call.tries) > 1 else ())
            ],
            self._capture(binding, span_id, call, error),
            size(call.answer) if error is None else None,
            {"read_only": read_only, "idempotent": idempotent},
            self.job.options.get("once", {}).get("hash"),
            self.job.log_context.get("step") if self.job.failure is not None else None,
            self.job.failure,
        )
        line = json.dumps(map_strings(asdict(record), self.mask), ensure_ascii=False) + "\n"
        with self._lock:
            self.records.append(record)
            self._changed = self._changed or not read_only
            if error is not None:
                self._errors.append(error)
            # A half of a surrogate pair cannot be written: it becomes `\udc80` in the file.
            append_bytes(self.store, self.path, line.encode("utf-8", "backslashreplace"))

    def _capture(
        self, binding: str, span_id: str, call: OpenCall, error: BaseException | None
    ) -> str | None:
        """Keep what was asked and answered, when the run is traced and the binding says `full`.
        A call never fails for this."""
        limit = self.job.options.get("capture_bytes")
        wanted = any(
            given.get("binding", name) == binding and given.get("capture") == "full"
            for name, given in self.job.drivers.items()
        )
        if limit is None or not wanted:
            return None
        path = f"{self.path.removesuffix(FILE)}{FOLDER}/{span_id}.json"
        try:
            write_capture(self.store, path, call, error, self.mask, limit)
        except Exception:
            return None
        return path

    @property
    def failed(self) -> bool:
        return any(record.outcome == "error" for record in self.records)

    @property
    def outcome_unknown(self) -> bool:
        """Whether the last call failed and may have done its work all the same: no answer came,
        and the driver does not say that nothing was sent (docs/20 · `ONCE`). A job whose calls
        only read has changed nothing."""
        last = self.records[-1] if self.records else None
        return (
            last is not None
            and self._changed
            and last.kind in ("timeout", "unavailable")
            and last.error_data.get("sent") is not False
        )

    def has(self, error: BaseException) -> bool:
        """Whether a record holds this error already."""
        return any(known is error for known in self._errors)

    def metrics(self) -> dict[str, float]:
        """`driver_calls`, `driver_errors.<kind>`, `input_tokens` and `output_tokens`; retries
        are counted while they happen."""
        found: dict[str, float] = {}
        for record in self.records:
            found["driver_calls"] = found.get("driver_calls", 0) + 1
            if record.kind is not None:
                name = f"driver_errors.{record.kind}"
                found[name] = found.get(name, 0) + 1
            for name in ("input_tokens", "output_tokens"):
                tokens = getattr(record, name)
                if tokens is not None:
                    found[name] = found.get(name, 0) + tokens
        return found
