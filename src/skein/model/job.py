"""StepJob: one phase of one step, as data."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

PHASES = frozenset({"run", "begin", "check", "on_failure", "cleanup"})
HOOK_PHASES = frozenset({"on_failure", "cleanup"})


@dataclass(frozen=True)
class StepJob:
    """Everything an executor needs to run one phase of one step, sent as JSON."""

    job_id: str  # "<run_id>/<execution>/<phase>/<attempt>"
    run_id: str
    execution: int
    attempt: int
    phase: str
    step: str  # "package.module:Name"
    step_hash: str
    params: dict[str, Any]  # a File is {"$file": path, "root": "run", "project" or "abs"}
    inputs: list[str]  # every run-store path the job reads
    error: dict[str, Any] | None
    drivers: dict[str, dict[str, Any]]  # name -> {"use", "capabilities", "options"}
    env: dict[str, str]  # name the step sees -> name to read where the job runs
    secret_names: list[str]
    workdir: str  # relative to the run root
    timeout_s: float
    dry_run: bool
    run_view: str | None = None  # watchers only; relative to the run root
    options: dict[str, Any] = field(default_factory=dict)
    # Base fields of the log records that the worker cannot know (docs/17 · Records):
    # flow, scenario, frame, line, keyword, step. Filled by the engine.
    log_context: dict[str, Any] = field(default_factory=dict)
    # A project step's file, relative to the project root: the only step file a worker loads.
    step_file: str | None = None
    # W3C trace context: the trace is the run, the span is the execution of the line.
    traceparent: str | None = None
    # The branch of the run whose line this is (docs/03 · Branches).
    branch: str | None = None
    # The span of that branch: the span of the line hangs under it.
    parent_span_id: str | None = None
    # Under OTHERWISE: why the line above failed, the fields of `ctx.failure`.
    failure: dict[str, Any] | None = field(default=None, metadata={"omit_default": True})

    def __post_init__(self) -> None:
        if self.phase not in PHASES:
            raise ValueError(f"unknown phase {self.phase!r}; use one of {sorted(PHASES)}")


@dataclass(frozen=True)
class RunInfo:
    """What an executor learns about a run before its first job."""

    run_id: str
    project_root: str
    store_url: str
    options: dict[str, Any] = field(default_factory=dict)
