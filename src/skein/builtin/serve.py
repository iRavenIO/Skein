"""`serve`: the built-in step whose job is a service of a run (docs/17 · Services of a run). No
flow line matches it."""

from __future__ import annotations

from typing import Any

from skein.sdk.result import Result
from skein.sdk.step import then


@then("the service {service:json} runs")
def serve(ctx: Any, service: Any) -> Result:
    """Run a service until the job is stopped. The worker does it itself (`skein.worker.serve`),
    because a step does not see the run store."""
    raise RuntimeError("the worker answers this job")
