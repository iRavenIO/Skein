"""The table `[tracing]` of `skein.toml` (docs/17 · Tracing)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from skein.env.config import _Loader

MAX_CAPTURE_BYTES = 64 * 1024
OWN_KEYS = ("use", "max_capture_bytes")  # the rest of the table are the tracer's settings


@dataclass(frozen=True)
class TracingTable:
    use: str = ""  # the name of an installed tracer; without one no run is traced
    max_capture_bytes: int = MAX_CAPTURE_BYTES  # of a request, and of an answer
    settings: dict[str, Any] = field(default_factory=dict)  # as they are written in the table


def read_tracing(loader: _Loader, table: dict[str, Any]) -> TracingTable:
    use = loader.string(table.get("use", ""), "tracing.use")
    if table and not use:
        loader.problem("tracing.use", 'must name an installed tracer, such as "file"')
    limit = table.get("max_capture_bytes", MAX_CAPTURE_BYTES)
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        loader.problem("tracing.max_capture_bytes", "must be a positive integer")
        limit = MAX_CAPTURE_BYTES
    settings = {name: value for name, value in table.items() if name not in OWN_KEYS}
    return TracingTable(use, limit, settings)
