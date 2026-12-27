"""`run`: the built-in step whose job is an engine (docs/16 · The engine as a job). No flow line
matches it."""

from __future__ import annotations

from typing import Any

from skein.sdk.result import Result
from skein.sdk.step import then


@then("the engine works on {command:json}")
def run(ctx: Any, command: Any) -> Result:
    """Run a flow. The worker does it itself (`skein.api.engine_worker`), because a step sees
    neither the run store nor the project's configuration."""
    raise RuntimeError("the worker answers this job")
