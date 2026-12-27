"""The tracer `file`: the spans of a run as JSON lines in its folder (docs/17 · Tracing)."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from skein.sdk.tracers import Span


class FileTracer:
    """Append each span to `spans.jsonl`."""

    name = "file"

    def export(self, spans: Sequence[Span], settings: Mapping[str, Any]) -> None:
        lines = [json.dumps(asdict(span), ensure_ascii=False) + "\n" for span in spans]
        path = Path(settings["run_dir"]) / "spans.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write("".join(lines))
