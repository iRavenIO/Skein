"""`StageInputs`: the built-in step whose job puts local input files into the run store (docs/16 ·
Input files). No flow line matches it."""

from __future__ import annotations

from typing import Any

from skein.sdk.result import Result
from skein.sdk.step import Then


class StageInputs(Then):
    """Put input files into the run store. The worker does it itself (`skein.worker.staging`),
    because a step does not see the store."""

    pattern = "the inputs {paths:json} are staged, read again {rehash:json}"

    def run(self, ctx: Any, paths: Any, rehash: Any) -> Result:
        raise RuntimeError("the worker answers this job")
