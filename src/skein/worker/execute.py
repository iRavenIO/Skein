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
from typing import Any

from skein.env.masking import OUTPUT_MASKED
from skein.model.definitions import StepDef
from skein.model.job import StepJob
from skein.model.result import Result
from skein.sdk import rules as rules_module
from skein.sdk.contract import step_hash
from skein.sdk.driver import Driver, DriverError, DriverStore, map_strings
from skein.sdk.fakes import fake
from skein.sdk.loading import PROJECT_MODULE, load_folder, load_symbol
from skein.sdk.settings import Settings, build_settings
from skein.sdk.step import Step
from skein.storage.store import RunStore
from skein.worker import cache
from skein.worker.context import StepContext
from skein.worker.log import JobLog, append_bytes
from skein.worker.values import outputs, parameters


class _StoreLog(logging.Handler):
    def __init__(self, store: RunStore, path: str, mask: Callable[[str], str]) -> None:
        super().__init__()
        self.store, self.path, self.mask = store, path, mask

    def emit(self, record: logging.LogRecord) -> None:
        # Append, so lines from the worker and its captured stdout interleave safely.
        append_bytes(self.store, self.path, (self.mask(self.format(record)) + "\n").encode())


def apply_rules(
    values: dict[str, Any], rules: Mapping[str, str], only_present: bool = True
) -> dict[str, list[str]]:
    """Check and convert the values that have rules, in place. Returns the broken rules by
    name. A parameter that is not given (an extra parameter) is skipped; an output that is
    missing is checked as an empty value (so `required` finds it)."""
    broken: dict[str, list[str]] = {}
    for name, text in rules.items():
        if only_present and name not in values:
            continue
        converted, found = rules_module.check(values.get(name), rules_module.parse(text))
        if found:
            broken[name] = found
        elif name in values or converted is not None:
            values[name] = converted
    return broken


def cache_key_of(
    job: StepJob,
    definition: StepDef,
    project: Path,
    store: RunStore,
    environ: Mapping[str, str] | None = None,
) -> str | None:
    """The cache key of a job the engine allows to be cached, or None (the files of the job
    cannot be read: it is not cached, and not failed)."""
    if not (job.options.get("cache") and definition.cache and job.phase == "run"):
        return None
    if job.dry_run:
        return None
    try:
        return cache.cache_key(job, definition, project, store, environ)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _step(identifier: str, project: Path, job: StepJob) -> type[Step]:
    value: object
    if identifier.startswith(PROJECT_MODULE):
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
    environ: Mapping[str, str],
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
        _configure(driver, binding, name, environ)
        result[name] = driver
    return result


def _configure(
    driver: Driver, binding: Mapping[str, Any], name: str, environ: Mapping[str, str]
) -> None:
    """Set `driver.config` from the job's settings, unless the object has its own."""
    config = getattr(type(driver), "Config", None)
    if driver.config is not None or not (isinstance(config, type) and issubclass(config, Settings)):
        return
    secrets = {}
    for path, variable in binding.get("secret_settings", {}).items():
        if variable not in environ:
            raise ValueError(f"setting {path} of driver {name}: {variable} is not set")
        secrets[path] = environ[variable]
    try:
        driver.config = build_settings(config, binding.get("settings", {}), secrets)
    except (ValueError, TypeError) as error:
        raise ValueError(f"driver {name}: {error}") from error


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
        source = os.environ if environment is None else environment
        key = cache_key_of(job, definition, project_root, store, source)
        if key is not None and (hit := cache.lookup(store, key, job)) is not None:
            return hit  # the step does not run, no driver is built, no metrics
        drivers = _drivers(job, project_root, store, driver_objects or {}, masking, source)
        args = parameters(job, definition, project_root, store)
        broken = apply_rules(args, definition.rules)
        if broken:
            # The step does not run, and running it again cannot help: reason `failed`.
            return Result.fail(rules_module.failed(broken))
        workdir = store.local_path(job.workdir)
        if workdir is None:
            raise ValueError("V1 workers require a local work directory")
        workdir.mkdir(parents=True, exist_ok=True)
        run_view = json.loads(store.read_bytes(job.run_view)) if job.run_view else None
        if run_view is not None and definition.keyword != "Watch":
            raise ValueError("only Watch steps may read the run context")
        hidden = {  # the secret settings of a driver are for the driver, not for the step
            variable
            for binding in job.drivers.values()
            for variable in binding.get("secret_settings", {}).values()
        }
        env = {
            name: source[mapped]
            for name, mapped in job.env.items()
            if mapped in source and name not in hidden
        }
        job_log = JobLog(job, store, logger, masking)
        ctx = StepContext(job, drivers, workdir, job_log.step_log(), env, run_view)
        for name, driver in drivers.items():
            driver.log = job_log.driver_log(job.drivers[name].get("binding", name))
            driver.metrics = ctx.metrics
            driver.project_root = project_root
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
        if result.skipped and definition.keyword != "Start":
            raise ValueError("only START steps may return Result.skip")
        data = result.outputs
        checked = (
            result.code != 1
            and not result.pending
            and not result.skipped
            and job.phase not in ("begin", "on_failure", "cleanup")
        )
        if checked and definition.output_rules:
            converted = dict(result.outputs)
            broken = apply_rules(converted, definition.output_rules, only_present=False)
            if broken:
                # A model may answer correctly the second time: the line is retried when safe.
                return Result(
                    1, reason="error", message=rules_module.failed(broken), retryable=True
                )
            result = dataclasses.replace(result, outputs=converted)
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
        final = dataclasses.replace(
            result,
            outputs=masked_outputs,
            metrics=masked_metrics,
            message=masking(result.message) if result.message else None,
        )
        if key is not None and checked:
            cache.save(store, key, job, final)
        return final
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
