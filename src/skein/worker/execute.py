"""Execute one step job and return its result."""

from __future__ import annotations

import dataclasses
import inspect
import json
import logging
import os
import traceback
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path

from skein.env.masking import OUTPUT_MASKED
from skein.model.job import StepJob
from skein.model.result import Result
from skein.sdk.contract import step_hash
from skein.sdk.driver import Driver, DriverError, DriverStore, map_strings
from skein.sdk.fakes import fake
from skein.sdk.loading import load_folder, load_symbol
from skein.sdk.step import Step
from skein.storage.store import RunStore
from skein.worker.context import StepContext
from skein.worker.values import outputs, parameters


class _StoreLog(logging.Handler):
    def __init__(self, store: RunStore, path: str, mask: Callable[[str], str]) -> None:
        super().__init__()
        self.store, self.path, self.mask = store, path, mask

    def emit(self, record: logging.LogRecord) -> None:
        line = (self.mask(self.format(record)) + "\n").encode()
        local = self.store.local_path(self.path)
        if local is None:
            previous = self.store.read_bytes(self.path) if self.store.exists(self.path) else b""
            self.store.write_bytes(self.path, previous + line)
            return
        # Append, so lines from the worker and its captured stdout interleave safely.
        local.parent.mkdir(parents=True, exist_ok=True)
        with local.open("ab") as stream:
            stream.write(line)


def _step(identifier: str, project: Path, job: StepJob) -> type[Step]:
    value: object
    if identifier.startswith("_skein_project_"):
        # Folder steps use private module ids; load their source folder before lookup.
        source = project / job.options.get("step_source", "steps/")
        classes, problems = load_folder(source, project)
        if problems:
            raise ValueError("; ".join(problem.message for problem in problems))
        value = next((cls for cls in classes if cls.to_def().id == identifier), None)
    else:
        value = load_symbol(identifier, project)
    if not isinstance(value, type) or not issubclass(value, Step):
        raise ValueError("the job does not name a step class")
    return value


def _drivers(
    job: StepJob,
    project: Path,
    store: RunStore,
    objects: dict[str, Driver],
    mask: Callable[[str], str],
) -> dict[str, Driver]:
    result: dict[str, Driver] = {}
    for name, binding in job.drivers.items():
        key = binding.get("binding", name)
        if key in objects:
            driver = objects[key]
        else:
            use = binding["use"]
            if use.startswith("fake:"):
                contract = load_symbol(binding["contract"], project)
                if not isinstance(contract, type) or not issubclass(contract, Driver):
                    raise TypeError("fake binding must name a driver contract")
                driver = fake(contract, from_yaml=project / use.removeprefix("fake:"))
            else:
                cls = load_symbol(use, project)
                if not isinstance(cls, type) or not issubclass(cls, Driver):
                    raise TypeError("binding must name a driver implementation")
                driver = cls(**binding.get("options", {}))
        if not isinstance(driver, Driver):
            raise TypeError("driver objects must implement Driver")
        declared = driver.contract()
        for capability in binding["capabilities"]:
            if declared.capability(capability) is None:
                raise ValueError(f"driver {name} has no capability {capability}")
        path = store.local_path(binding.get("state", f"driver-state/{name}"))
        if path is None:
            raise ValueError("V1 drivers require a local state directory")
        driver.store = DriverStore(path, mask)
        result[name] = driver
    return result


def execute(
    job: StepJob,
    project_root: Path,
    store: RunStore,
    driver_objects: dict[str, Driver] | None = None,
    mask: Callable[[str], str] | None = None,
    environment: Mapping[str, str] | None = None,
) -> Result:
    """Run one phase. Convert errors into results instead of raising. A step reads its
    `ctx.env` from `environment` (the process environment when none is given), so the
    values it sees are the ones `mask` was built from."""
    masking = mask or (lambda text: text)
    logger = logging.Logger(f"skein.worker.{job.job_id}", level=logging.DEBUG)
    ctx: StepContext | None = None
    retryable = False
    try:
        logger.addHandler(
            _StoreLog(store, f"{job.options.get('logdir', job.workdir)}/step.log", masking)
        )
        cls = _step(job.step, project_root, job)
        definition = cls.to_def()
        if step_hash(definition) != job.step_hash:
            raise ValueError("step contract differs from the planned contract")
        drivers = _drivers(job, project_root, store, driver_objects or {}, masking)
        args = parameters(job, definition, project_root, store)
        workdir = store.local_path(job.workdir)
        if workdir is None:
            raise ValueError("V1 workers require a local work directory")
        workdir.mkdir(parents=True, exist_ok=True)
        run_view = json.loads(store.read_bytes(job.run_view)) if job.run_view else None
        if run_view is not None and definition.keyword != "Watch":
            raise ValueError("only Watch steps may read the run context")
        source = os.environ if environment is None else environment
        env = {name: source[mapped] for name, mapped in job.env.items() if mapped in source}
        ctx = StepContext(job, drivers, workdir, logger, env, run_view)
        method = getattr(cls(), job.phase)
        signature = inspect.signature(method)
        kwargs = {name: value for name, value in args.items() if name in signature.parameters}
        if job.phase == "on_failure" and "error" in signature.parameters:
            kwargs["error"] = job.error
        retryable = True
        raw = method(ctx, **kwargs)
        retryable = False
        if raw is None or (job.phase == "check" and raw is True):
            result = Result(0)
        elif job.phase == "check" and raw is False:
            result = Result(0, pending=True)
        elif isinstance(raw, Result):
            result = raw
        else:
            raise TypeError("a step must return Result or None; a check may also return bool")
        if result.code not in (0, 1, *definition.codes):
            raise ValueError(f"step returned undeclared code {result.code}")
        if result.skipped and definition.keyword != "When":
            raise ValueError("only When steps may return Result.skip")
        data = result.outputs
        if (
            result.code != 1
            and not result.pending
            and not result.skipped
            and job.phase
            not in (
                "begin",
                "on_failure",
                "cleanup",
            )
        ):
            data = outputs(result, definition, job, store, project_root)
        elif data:
            raise ValueError("failed, pending and hook results cannot return outputs")
        metrics = dict(result.metrics)
        for name, value in ctx.metrics.values.items():
            metrics[name] = metrics.get(name, 0) + value
        json.dumps(data, allow_nan=False)
        masked_outputs = map_strings(data, masking)
        masked_metrics = map_strings(metrics, masking)
        if masked_outputs != data or masked_metrics != metrics:
            logger.warning(OUTPUT_MASKED)
        return dataclasses.replace(
            result,
            outputs=masked_outputs,
            metrics=masked_metrics,
            message=masking(result.message) if result.message else None,
        )
    except Exception as error:
        if isinstance(error, DriverError):
            retryable = error.retryable
        with suppress(Exception):
            logger.error("%s", traceback.format_exc())
        return Result(
            1,
            reason="error",
            message=masking(str(error)),
            retryable=retryable,
            metrics=dict(ctx.metrics.values) if ctx else {},
        )
    finally:
        logger.handlers.clear()
