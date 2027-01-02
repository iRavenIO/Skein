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

from skein.env.clean import clean, encodable
from skein.env.masking import OUTPUT_MASKED, shorten
from skein.model.definitions import StepDef
from skein.model.job import StepJob
from skein.model.result import ERROR_LINES, Result, Skip
from skein.sdk import rules as rules_module
from skein.sdk.contract import step_hash
from skein.sdk.driver import Driver, DriverError, DriverStore, map_strings
from skein.sdk.fakes import fake
from skein.sdk.loading import PROJECT_MODULE, load_file, load_folder, load_symbol
from skein.sdk.settings import Settings, build_settings
from skein.sdk.step import Step
from skein.storage.store import RunStore
from skein.worker import cache, once, snapshot, staging
from skein.worker import serve as service
from skein.worker.calls import CallLog
from skein.worker.context import StepContext
from skein.worker.identity import code_identity
from skein.worker.log import JobLog, append_bytes
from skein.worker.slots import SLOTS, slots
from skein.worker.values import outputs, parameters


class _StoreLog(logging.Handler):
    def __init__(self, store: RunStore, path: str, mask: Callable[[str], str]) -> None:
        super().__init__()
        self.store, self.path, self.mask = store, path, mask

    def emit(self, record: logging.LogRecord) -> None:
        # Append, so lines from the worker and its captured stdout interleave safely.
        line = self.mask(self.format(record)) + "\n"
        # A half of a surrogate pair cannot be written: it becomes `\\udc80` in the file.
        append_bytes(self.store, self.path, line.encode("utf-8", "backslashreplace"))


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
    step_cls: type[Step] | None = None,
) -> cache.Key | None:
    """The cache key of a job the engine allows to be cached, or None (the files of the job
    cannot be read: it is not cached, and not failed)."""
    if not (job.options.get("cache") and definition.cache and job.phase == "run"):
        return None
    if job.dry_run or job.failure is not None:  # the failure may be part of the answer
        return None
    try:
        code = None if step_cls is None else code_identity(step_cls, project)
        return cache.make_key(job, definition, project, store, environ, code)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError):
        return None


def _step(identifier: str, project: Path, job: StepJob) -> type[Step]:
    value: object
    if identifier.startswith(PROJECT_MODULE):
        # Folder steps use private module ids: load the step's own file before the lookup.
        # A job written by skein 0.3 names no file: load its whole folder.
        if job.step_file is not None:
            classes, problems = load_file(project / job.step_file, project)
        else:
            source = project / job.options.get("step_source", "steps/")
            classes, problems = load_folder(source, project)
        if problems:
            raise ValueError("; ".join(problem.message for problem in problems))
        if job.step_file is not None:
            # The module id is made of the path of the project where the engine is; here it may
            # be another one. The file and the name of the class say which step it is.
            name = identifier.partition(":")[2]
            value = next((c for c in classes if c.to_def().id.partition(":")[2] == name), None)
        else:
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
    hide: Callable[[str], None] | None = None,
    excerpt: Callable[[str, int], str] | None = None,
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
                driver = fake(
                    contract.contract_class(), from_yaml=project / use.removeprefix("fake:")
                )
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
            raise ValueError("a driver needs a state folder on this machine")
        driver.store = DriverStore(path, mask)
        if hide is not None:
            driver.hide_with(hide)
        else:
            driver.hide_secret = None  # not the masker of an earlier job
        driver.job_excerpt = excerpt  # an object serves several jobs: set it each time
        _configure(driver, binding, name, environ)
        settings = binding.get("settings", {})
        driver.call_retries = settings.get("call_retries", 1)
        driver.call_retry_max_wait_s = settings.get("call_retry_max_wait_s", 60.0)
        limit = settings.get("max_concurrent", 0)
        if limit > 0:
            folder = store.local_path("")
            if folder is None:
                raise ValueError("max_concurrent requires a local run store")
            driver.slot = slots(folder.parent / SLOTS / binding.get("binding", name), limit)
        result[name] = driver
    return result


def _configure(
    driver: Driver, binding: Mapping[str, Any], name: str, environ: Mapping[str, str]
) -> None:
    """Set `driver.config` from the job's settings, unless the object has its own or is
    a fake, which has none."""
    config = getattr(type(driver), "Config", None)
    if (
        driver.scripted
        or driver.config is not None
        or not (isinstance(config, type) and issubclass(config, Settings))
    ):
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


def _metrics(result: Result | None, ctx: StepContext | None, calls: CallLog) -> dict[str, float]:
    """The metrics of a job: those of the result, of the step and drivers, and of the calls."""
    metrics = dict(result.metrics) if result is not None else {}
    for given in (ctx.metrics.values if ctx is not None else {}, calls.metrics()):
        for name, value in given.items():
            metrics[name] = metrics.get(name, 0) + value
    return metrics


def execute(
    job: StepJob,
    project_root: Path,
    store: RunStore,
    driver_objects: dict[str, Driver] | None = None,
    mask: Callable[[str], str] | None = None,
    environment: Mapping[str, str] | None = None,
    hide: Callable[[str], None] | None = None,
    step_class: type[Step] | None = None,
    excerpt: Callable[[str, int], str] | None = None,
) -> Result:
    """Run one phase. Convert errors into results instead of raising. A step reads its
    `ctx.env` from `environment` (the process environment when none is given), so the
    values it sees are the ones `mask` was built from. `hide` adds to what
    `mask` replaces, for a secret that a driver makes. `excerpt` is `Masker.excerpt` of the
    same masker, for `Driver.excerpt`; without it a driver masks with `mask`, then cuts.
    Without `hide`, a text with a secret that only the driver knows is shown as `***`.
    A line with `ONCE` first asks the record of its key. `step_class` is the step when the
    caller has it, else the job says where it is."""

    hiding = mask or (lambda text: text)

    def masking(text: str) -> str:
        return encodable(hiding(text))

    if excerpt is None and mask is not None:

        def excerpt(text: str, limit: int) -> str:
            return shorten(clean(mask(text)), limit)

    calls = CallLog(job, store, masking)

    def run(given: StepJob) -> Result:
        return _execute(
            given,
            project_root,
            store,
            driver_objects,
            masking,
            environment,
            calls,
            hide,
            step_class,
            excerpt,
        )

    if snapshot.is_archive(job):
        return snapshot.archive(job, project_root, store, masking)
    if staging.is_stage(job):
        return staging.stage(job, store, masking)
    if service.is_service(job):
        return service.serve(job, project_root, store, masking, environment)
    if once.is_record(job):
        return once.record_call(job, project_root, store, masking)
    if not once.applies(job):
        return run(once.for_looking(job, project_root, store))

    def warn(message: str) -> None:
        text = f"{masking(message)}\n".encode()
        append_bytes(store, f"{job.options.get('logdir', job.workdir)}/step.log", text)

    return once.run_once(
        job, project_root, store, masking, run, warn, lambda: calls.outcome_unknown
    )


def _execute(
    job: StepJob,
    project_root: Path,
    store: RunStore,
    driver_objects: dict[str, Driver] | None,
    masking: Callable[[str], str],
    environment: Mapping[str, str] | None,
    calls: CallLog,
    hide: Callable[[str], None] | None,
    step_class: type[Step] | None,
    excerpt: Callable[[str, int], str] | None,
) -> Result:
    logger = logging.Logger(f"skein.worker.{job.job_id}", level=logging.DEBUG)
    ctx: StepContext | None = None
    retryable = False
    cache_miss: str | None = None
    try:
        logger.addHandler(
            _StoreLog(store, f"{job.options.get('logdir', job.workdir)}/step.log", masking)
        )
        cls = step_class or _step(job.step, project_root, job)
        definition = cls.to_def()
        if step_hash(definition) != job.step_hash:
            raise ValueError("step contract differs from the planned contract")
        source = os.environ if environment is None else environment
        key = cache_key_of(job, definition, project_root, store, source, cls)
        if key is not None:
            if (hit := cache.lookup(store, key.key, job)) is not None:
                return hit  # the step does not run, no driver is built, no metrics
            cache_miss = cache.miss(store, key, job)
        drivers = _drivers(
            job, project_root, store, driver_objects or {}, masking, source, hide, excerpt
        )
        args = parameters(job, definition, project_root, store, source)
        broken = apply_rules(args, definition.rules)
        if broken:
            # The step does not run, and running it again cannot help: reason `failed`.
            return Result.fail(rules_module.failed(broken))
        workdir = store.local_path(job.workdir)
        if workdir is None:
            raise ValueError("a worker needs a work folder on this machine")
        workdir.mkdir(parents=True, exist_ok=True)
        run_view = json.loads(store.read_bytes(job.run_view)) if job.run_view else None
        if run_view is not None and definition.keyword != "Watch":
            raise ValueError("only Watch steps may read the run context")
        hidden = {  # the secret settings of a driver are for the driver, not for the step
            variable
            for binding in job.drivers.values()
            for variable in binding.get("secret_settings", {}).values()
        }
        hidden.update(job.options.get("secret_settings", ()))
        hidden.update(job.options.get("driver_env", ()))  # what a binding names (docs/17)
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
            driver.once_key = ctx.once_key
            driver.recorder = calls.recorder(job.drivers[name].get("binding", name))
            driver.line_trace = job.traceparent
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
        elif isinstance(raw, Skip):
            if job.failure is None or job.phase != "run":
                raise ValueError("only the main method of a step under OTHERWISE may return Skip")
            result = Result(0, skipped=True, message=raw.reason)
        elif isinstance(raw, Result):
            if raw.skipped and definition.keyword != "Start":
                raise ValueError(
                    "only START steps may return Result.skip; under OTHERWISE return Skip"
                )
            result = raw
        else:
            raise TypeError("a step must return Result or None; a check may also return bool")
        if result.code not in (0, 1, *definition.codes):
            raise ValueError(f"step returned undeclared code {result.code}")
        data = result.outputs
        checked = (
            result.code != 1
            and not result.pending
            and not result.skipped
            and (
                job.phase not in ("begin", "on_failure", "cleanup")
                or (job.phase == "on_failure" and result.is_fallback)
            )
        )
        if checked and definition.output_rules:
            converted = dict(result.outputs)
            broken = apply_rules(converted, definition.output_rules, only_present=False)
            if broken:
                # A model may answer correctly the second time: the line is retried when safe.
                return Result(
                    1,
                    reason="error",
                    message=rules_module.failed(broken),
                    retryable=True,
                    metrics=_metrics(result, ctx, calls),
                    cache_miss=cache_miss,
                )
            result = dataclasses.replace(result, outputs=converted)
        if checked:
            data = outputs(result, definition, job, store, project_root)
        elif data:
            raise ValueError("failed, pending and hook results cannot return outputs")
        metrics = _metrics(result, ctx, calls)
        hook = job.phase in ("on_failure", "cleanup")
        if calls.failed and result.code == 0 and not result.pending and not hook:
            metrics[ERROR_LINES] = 1  # the step went on after a driver error
        if checked and result.is_fallback:
            metrics["fallbacks"] = metrics.get("fallbacks", 0) + 1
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
            cache_miss=cache_miss,
            lost=False,  # not for a step to say
        )
        if key is not None and checked:
            cache.save(store, key.key, job, final, key)
        return final
    except Exception as error:
        reason, metrics = "error", _metrics(None, ctx, calls)
        if isinstance(error, DriverError):
            reason, retryable = error.kind, error.retryable
            if not calls.has(error):  # raised by the step itself
                counter = f"driver_errors.{error.kind}"
                metrics[counter] = metrics.get(counter, 0) + 1
        with suppress(Exception):
            logger.error("%s", traceback.format_exc())
        return Result(
            1,
            reason=reason,
            message=masking(str(error)),
            retryable=retryable,
            metrics=metrics,
            cache_miss=cache_miss,
            driver_error=isinstance(error, DriverError),
        )
    finally:
        logger.handlers.clear()
