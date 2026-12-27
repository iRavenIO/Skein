"""`ArchiveProject`: the built-in step whose job puts the project into the run store when a run
starts (docs/16 · Project code). No flow line matches it."""

from __future__ import annotations

from typing import Any

from skein.sdk.result import Result
from skein.sdk.step import Then


class ArchiveProject(Then):
    """Put the project into the run store. The worker does it itself (`skein.worker.snapshot`),
    because a step does not see the store."""

    pattern = "the project is archived without {exclude:json}"

    def run(self, ctx: Any, exclude: Any) -> Result:
        raise RuntimeError("the worker answers this job")
