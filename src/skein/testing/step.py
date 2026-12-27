"""run_step: run one step without a flow, also with a failure that is made up."""

from __future__ import annotations

import dataclasses
import inspect
import tempfile
from collections.abc import Mapping
from datetime import timedelta
from pathlib import Path
from typing import Any

from skein.model.definitions import StepDef
from skein.model.job import StepJob
from skein.model.result import LineFailure, Result
from skein.sdk.contract import step_hash
from skein.sdk.driver import Driver
from skein.sdk.step import Step
from skein.storage.store import DirectoryStore
from skein.worker.execute import execute
from skein.worker.values import parameters

KEYWORDS = ("Given", "When", "Then", "Otherwise")
MADE_UP = {"step": "line", "reason": "failed"}  # what a failure says when the test does not


def run_step(
    step: type[Step],
    params: Mapping[str, Any] | None = None,
    drivers: Mapping[str, Driver] | None = None,
    *,
    failure: Mapping[str, Any] | None = None,
    environ: Mapping[str, str] | None = None,
    root: str | Path | None = None,
) -> Result:
    """Run the main method of a `GIVEN`, `WHEN`, `THEN` or `OTHERWISE` step once, as a worker does.

    `params` are the values of its parameters, a data table and a doc string included. `drivers`
    has an object for each driver that the step declares. `failure` is what `ctx.failure` says:
    any of `step`, `reason`, `message`, `unknown` and `attempts`; a step made with `@otherwise`
    gets one also when none is given. `environ` has the variables that the step declares. `root`
    is the project folder, else the current folder.

    What the step does wrong is in the result, as in a run: code 1 with a reason. A `Skip` is a
    result with `skipped` and the reason as its message. A wrong call is a `ValueError`. There
    are no further attempts, and no hooks."""
    definition = step.to_def()
    if definition.keyword not in KEYWORDS:
        raise ValueError(f"{definition.name}: run_step runs a GIVEN, WHEN, THEN or OTHERWISE step")
    given, objects = dict(params or {}), dict(drivers or {})
    _check(step, definition, given, objects)
    # The folder outlives the call, so a test can read the files that the step has made.
    store = DirectoryStore(tempfile.mkdtemp(prefix="skein-step-"))
    project = Path(root) if root is not None else Path.cwd()
    job = StepJob(
        job_id="test/1/run/1",
        run_id="test",
        execution=1,
        attempt=1,
        phase="run",
        step=definition.id,
        step_hash=step_hash(definition),
        params={name: _seconds(value) for name, value in given.items()},
        inputs=[],
        error=None,
        drivers={
            name: {"use": "", "capabilities": list(definition.drivers.get(name, ()))}
            for name in objects
        },
        env={name.split(":")[0]: name.split(":")[0] for name in definition.env},
        secret_names=[],
        workdir="steps/0001-step/attempt-1",
        timeout_s=definition.timeout_s or 600,
        dry_run=False,
        failure=_failure(definition, failure),
    )
    result = execute(job, project, store, objects, environment=environ or {}, step_class=step)
    if not result.outputs:
        return result
    # Files are `File` objects again, not references into the folder of this call.
    made = dataclasses.replace(job, params=result.outputs)
    plain = dataclasses.replace(definition, params=())
    return dataclasses.replace(result, outputs=parameters(made, plain, project, store))


def _check(
    step: type[Step], definition: StepDef, given: Mapping[str, Any], objects: Mapping[str, Driver]
) -> None:
    name = definition.name
    main = inspect.unwrap(getattr(step, step.required_method))
    known = {
        param.name: param
        for param in inspect.signature(main).parameters.values()
        if param.name not in ("self", "ctx")
    }
    for unknown in given.keys() - known.keys():
        raise ValueError(f"{name} has no parameter {unknown}")
    for param in known.values():
        if param.default is param.empty and param.name not in given:
            raise ValueError(f"{name} needs a value for {param.name}")
    optional = set(definition.optional_drivers)
    for unknown in objects.keys() - definition.drivers.keys():
        raise ValueError(f"{name} declares no driver {unknown}")
    for driver in definition.drivers.keys() - objects.keys() - optional:
        raise ValueError(f"{name} needs a driver object for {driver}")


def _failure(definition: StepDef, given: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if given is None and definition.keyword != "Otherwise":
        return None
    fields = [field.name for field in dataclasses.fields(LineFailure)]
    for unknown in (given or {}).keys() - set(fields):
        raise ValueError(f"a failure has no field {unknown}; it has {', '.join(fields)}")
    return dataclasses.asdict(LineFailure(**{**MADE_UP, **(given or {})}))


def _seconds(value: Any) -> Any:
    return value.total_seconds() if isinstance(value, timedelta) else value
