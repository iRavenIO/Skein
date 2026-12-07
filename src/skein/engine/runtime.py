"""The engine's implementation of the Runtime protocol."""

from __future__ import annotations

import dataclasses
import logging
import time
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from skein.env.masking import OUTPUT_MASKED
from skein.model.binding import Binding, Literal, Reference, Template
from skein.model.definitions import StepDef
from skein.model.job import HOOK_PHASES, RunInfo, StepJob
from skein.model.plan import BoundLine, Plan
from skein.model.protocols import Executor, FrameView, Handle, Kind
from skein.model.result import Result
from skein.model.serialize import to_json
from skein.registry import Registry
from skein.sdk.contract import step_hash
from skein.sdk.patterns import convert_literal
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout
from skein.storage.logs import Console, Mask, core_logger
from skein.storage.snapshots import write_snapshot


class EngineRuntime:
    def __init__(
        self,
        plan: Plan,
        registry: Registry,
        layout: RunLayout,
        executors: Mapping[str, Executor] | None = None,
        dry_run: bool = False,
        console: Console | None = None,
        mask: Mask | None = None,
    ) -> None:
        self.plan, self.registry, self.layout = plan, registry, layout
        assert layout.store is not None
        self.store = layout.store
        self.journal = Journal(layout.journal, self.store)
        self.executors = dict(executors if executors is not None else registry.executors)
        self.steps = {step.id: step for step in registry.sources.all()}
        self.dry_run = dry_run
        self.execution = 0
        self.metrics: dict[str, float] = {}
        self.current: tuple[BoundLine, FrameView] | None = None
        self.console = console
        self.logger = core_logger(
            self.store, layout.core_log, registry.config.log_level, mask or (lambda text: text)
        )
        self.retries = 0
        self.warnings: list[str] = []
        self.active: tuple[Executor, Handle, StepJob] | None = None
        root = self.store.local_path("")
        if root is None:
            raise ValueError("V1 requires a local run store")
        info = RunInfo(layout.run_id, str(registry.root), f"file://{root.parent}")
        for executor in {id(e): e for e in self.executors.values()}.values():
            executor.prepare(info)

    def definition(self, line: BoundLine) -> StepDef:
        return self.steps[line.step_id or ""]

    def kind(self, line: BoundLine) -> Kind:
        return self.registry.kinds[line.line.kind]

    def begin_line(self, line: BoundLine, frame: FrameView) -> None:
        self.execution += 1
        self.current = line, frame
        self.journal.append(
            "line.started",
            frame=frame.frame_id,
            line=line.line.location.line,
            execution=self.execution,
        )
        if self.console:
            where = line.line.location.line
            self.console.engine(f"line {where}: {line.line.written_keyword} {line.line.text}")

    def resolve(self, binding: Binding, frame: FrameView) -> object:
        if isinstance(binding, Literal):
            return binding.value
        if isinstance(binding, Template):

            def text(reference: Reference) -> str:
                value = self.resolve(reference, frame)
                return "" if value is None else str(value)

            return "".join(part if isinstance(part, str) else text(part) for part in binding.parts)
        ctx = frame.ctx
        namespaces: dict[str, Any] = {
            "input": ctx.inputs,
            "config": ctx.config,
            "each": ctx.each,
            "ref": ctx.outputs,
            "run": {"id": ctx.run_id, "failure": ctx.failure or {}},
        }
        value = namespaces.get(binding.namespace, {})
        try:
            for part in binding.path:
                value = value[part]
        except (KeyError, TypeError):
            if binding.optional:
                return None
            raise ValueError(
                f"missing value: {binding.namespace}.{'.'.join(binding.path)}"
            ) from None
        return value

    def _parameter(self, binding: Binding, type_name: str, frame: FrameView) -> Any:
        value: Any = self.resolve(binding, frame)
        if value is None:
            return None
        if type_name == "str":
            return str(value)
        # A path given as text (a literal, an input, a config value) is under the project
        # root; a File output of an earlier step already names its run-root path.
        if type_name == "file":
            return {"$file": value, "root": "project"} if isinstance(value, str) else value
        if type_name == "files":
            if isinstance(value, str):
                value = [value]
            return [
                {"$file": path, "root": "project"} if isinstance(path, str) else path
                for path in value
            ]
        if type_name in ("int", "float"):
            if isinstance(value, bool):
                raise ValueError("boolean values cannot fill numeric parameters")
            return convert_literal(str(value), type_name)
        if type_name == "list" and isinstance(value, str):
            return convert_literal(value, "list")
        return value

    def build_job(
        self,
        line: BoundLine,
        frame: FrameView,
        phase: str = "run",
        attempt: int = 1,
        error: dict[str, Any] | None = None,
    ) -> StepJob:
        step = self.definition(line)
        types = {param.name: param.type for param in step.params}
        params = {
            name: self._parameter(binding, types.get(name, "str"), frame)
            for name, binding in line.params.items()
        }
        if step.keyword == "When":
            params.update(
                {
                    name: frame.ctx.inputs[name]
                    for name in step.extra_params
                    if name in frame.ctx.inputs
                }
            )
        ref = line.ref_name or step.name
        directory = self.layout.step_dir(self.execution, ref)
        logdir = (
            self.layout.hook_dir(self.execution, ref, phase)
            if phase in ("on_failure", "cleanup")
            else self.layout.attempt_dir(self.execution, ref, attempt)
        )
        inputs: list[str] = []
        env = {declared.split(":")[0]: declared.split(":")[0] for declared in step.env}
        secret_names = [
            declared.split(":")[0] for declared in step.env if declared.endswith(":secret")
        ]
        drivers: dict[str, dict[str, Any]] = {}
        for name, binding_name in line.drivers.items():
            binding = self.registry.config.drivers[binding_name]
            state = self.layout.driver_state(binding_name)
            inputs.append(state)
            drivers[name] = {
                "binding": binding_name,
                "use": binding.use,
                "contract": binding.contract,
                "capabilities": list(step.drivers[name]),
                "options": binding.options,
                "state": state,
            }
            for declared in self.registry.contracts[binding_name].env:
                original = declared.split(":")[0]
                env[original] = binding.env_map.get(original, original)
                if declared.endswith(":secret"):
                    secret_names.append(original)

        def files(value: Any) -> None:
            if isinstance(value, dict):
                if "$file" in value and value.get("root") == "run":
                    inputs.append(value["$file"])
                else:
                    for item in value.values():
                        files(item)
            elif isinstance(value, list):
                for item in value:
                    files(item)

        files(params)
        run_view = write_snapshot(self.layout, frame.ctx) if step.keyword == "Watch" else None
        if run_view:
            inputs.append(run_view)
        options = {
            "executor": line.executor,
            "logdir": logdir,
            "max_output_bytes": self.registry.config.max_output_bytes,
        }
        source = Path(step.source_file)
        if source.is_relative_to(self.registry.root):
            options["step_source"] = str(source.parent.relative_to(self.registry.root))
        timeout = line.line.sublines.timeout
        seconds = timeout.total_seconds() if timeout else step.timeout_s or 60
        return StepJob(
            f"{self.layout.run_id}/{self.execution}/{phase}/{attempt}",
            self.layout.run_id,
            self.execution,
            attempt,
            phase,
            step.id,
            step_hash(step),
            params,
            list(dict.fromkeys(inputs)),
            error,
            drivers,
            env,
            list(dict.fromkeys(secret_names)),
            f"{directory}/files",
            seconds,
            self.dry_run,
            run_view,
            options,
        )

    def run_job(self, job: StepJob) -> Result:
        executor = self.executors[job.options["executor"]]
        self.journal.append(
            "attempt.started",
            job_id=job.job_id,
            executor=executor.name,
            job=to_json(job),
            locator=None,
        )
        handle = executor.submit(job)
        if handle.locator is not None:
            self.journal.append(
                "attempt.started",
                job_id=job.job_id,
                executor=executor.name,
                job=to_json(job),
                locator=handle.locator,
            )
        self.active = executor, handle, job
        result = executor.wait(handle)
        self.active = None
        ref = (self.current[0].ref_name if self.current else None) or job.step
        # Only a job with secrets can have a masked output.
        lines = list(executor.logs(handle)) if self.console or job.secret_names else []
        if any(OUTPUT_MASKED in text for text in lines):
            self.warnings.append(f"{ref}: {OUTPUT_MASKED}")
        if self.console:
            self.console.step_lines(ref, lines)
            if result.code == 1:
                self.console.engine(
                    f"{ref}: {job.phase} attempt {job.attempt} failed: "
                    f"{result.reason or 'failed'}: {result.message or ''}".rstrip(": ")
                )
        if job.phase in HOOK_PHASES:
            self.journal.append(
                "hook.finished",
                job_id=job.job_id,
                phase=job.phase,
                ok=result.code == 0,
                result=to_json(result),
            )
        else:
            self.journal.append("attempt.finished", job_id=job.job_id, result=to_json(result))
        return result

    def commit(self, frame: FrameView, line: BoundLine, result: Result) -> None:
        if result.code == 1 or result.pending:
            raise ValueError("a failed or pending line cannot commit")
        self.commit_outputs(frame, line.ref_name, result.outputs, result.metrics)

    def commit_outputs(
        self,
        frame: FrameView,
        ref: str | None,
        outputs: dict[str, Any],
        metrics: dict[str, float],
        count: bool = True,
    ) -> None:
        """Commit a new context version. `count` is false when the run totals already hold
        the metrics, as for the summed metrics of the passes of an `Each` line."""
        updated = frame.ctx.commit(ref or "", outputs, metrics)
        if ref is None:
            updated = dataclasses.replace(
                updated, outputs={k: v for k, v in updated.outputs.items() if k != ""}
            )
        self.journal.append(
            "commit",
            frame=frame.frame_id,
            version=updated.version,
            reference=ref,
            outputs=outputs,
            metrics=metrics,
        )
        frame.ctx = updated
        if count:
            self.add_metrics(metrics)
        write_snapshot(self.layout, updated)

    def interrupt(self) -> None:
        """Ctrl-C: cancel the running job and journal its interrupted result."""
        if self.active is None:
            return
        executor, handle, job = self.active
        self.active = None
        executor.cancel(handle)
        result = executor.wait(handle)
        self.journal.append("attempt.finished", job_id=job.job_id, result=to_json(result))
        self.log(f"interrupted while {job.job_id} ran", logging.WARNING)

    def emit(self, event: str, **data: Any) -> bool:
        if event == "step.retrying":
            self.retries += 1
            if self.console:
                self.console.engine(f"{data.get('step')}: retrying in {data.get('delay_s', 0):g} s")
        elif event == "scenario.started" and self.console:
            self.console.engine(f"scenario: {data.get('scenario')}")
        return True

    def pause(self, until: datetime) -> bool:
        return True

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)

    def wait_async_watchers(self) -> None:
        """Async watchers arrive in T7.2; until then there is nothing to wait for."""

    def log(self, message: str, level: int = logging.ERROR) -> None:
        self.logger.log(level, message)

    def add_metrics(self, metrics: dict[str, float]) -> None:
        for name, value in metrics.items():
            self.metrics[name] = self.metrics.get(name, 0) + value
