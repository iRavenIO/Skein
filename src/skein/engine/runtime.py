"""The engine's implementation of the Runtime protocol."""

from __future__ import annotations

import dataclasses
import json
import logging
import time
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skein.builtin.rows import IndexRows, WriteRejected
from skein.engine import decide
from skein.engine.each import build_source
from skein.engine.events import Bus
from skein.engine.frames import Frame, RunState
from skein.env.masking import OUTPUT_MASKED
from skein.env.settings import Resolved
from skein.model.binding import Binding, Cell, Literal, Reference, Table, Template
from skein.model.controls import Stop
from skein.model.definitions import StepDef
from skein.model.feature import Per
from skein.model.job import HOOK_PHASES, RunInfo, StepJob
from skein.model.plan import BoundLine, Plan
from skein.model.protocols import Executor, FrameView, Handle, Kind, OutlineSource
from skein.model.result import Failure, Result, WaitState
from skein.model.serialize import from_json, to_json
from skein.registry import Registry
from skein.sdk.contract import step_hash
from skein.sdk.driver import map_strings
from skein.sdk.patterns import convert_literal
from skein.sdk.step import File
from skein.sdk.values import PARAM_TYPES, Rows, is_value
from skein.services.log import LogSettings, sink_class
from skein.storage.journal import Journal
from skein.storage.layout import RunLayout
from skein.storage.logs import Console, Mask, core_logger
from skein.storage.runlog import RunLog, core_count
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
        wait_mode: str = "block",
        settings: Mapping[str, Resolved] | None = None,
        log_settings: LogSettings | None = None,
        cache: bool = False,
    ) -> None:
        self.plan, self.registry, self.layout = plan, registry, layout
        self.cache = cache  # the result cache is on for this run (docs/20)
        self.settings = dict(settings or {})  # binding name -> its resolved settings
        assert layout.store is not None
        self.store = layout.store
        self.journal = Journal(layout.journal, self.store)
        self.executors = dict(executors if executors is not None else registry.executors)
        self.steps = {step.id: step for step in registry.sources.all()}
        for cls in (IndexRows, WriteRejected):  # never matched by a line, but run as jobs
            self.steps[cls.to_def().id] = cls.to_def()
        self.outlines = {s.name: s.per for s in plan.feature.scenarios if s.outline and s.per}
        self.dry_run = dry_run
        self.execution = 0  # the last execution number given to a line or a watcher
        self.line_execution = 0  # the execution number of the current line
        self.bus = Bus(self)
        self.wait_mode = wait_mode
        self.wait_state: WaitState | None = None  # the last state of the current wait line
        self.resume_state: WaitState | None = None  # set by resume for the wait line to go on
        self.metrics: dict[str, float] = {}
        self.current: tuple[BoundLine, FrameView] | None = None
        self.console = console
        self.logger = core_logger(
            self.store, layout.core_log, registry.config.log_level, mask or (lambda text: text)
        )
        self.retries = 0
        self.log_settings = log_settings
        self.runlog: RunLog | None = None
        self.log_file: Path | None = None  # the run log
        self.log_path = ""  # the run log, relative to the project root (run.json `log`)
        self.job_started: dict[str, float] = {}
        if log_settings is not None:
            self._open_log(log_settings, mask or (lambda text: text))
        self.warnings: list[str] = []
        self.active: tuple[Executor, Handle, StepJob] | None = None
        # Resume runs the interrupted line again; its journaled jobs give their results.
        self.replaying = False
        self.replay: dict[str, Result] = {}
        self.replay_pending: dict[str, Any] | None = None
        self.replay_commit = False
        self.resume_execution: int | None = None
        self.rerun_interrupted = False
        self.dry_skipped: list[str] = []  # each line a dry run did not execute
        self.state: RunState | None = None  # set by the controller
        # Run controls (docs/21): the stop of this session, whether the first decision is
        # the line a stopped run paused after, what stopped the run, and the lines that ran.
        self.stop: Stop | None = None
        self.stop_skip = False
        self.stopped: dict[str, Any] | None = None
        self.ran: set[int] = set()
        self.rerun_of: dict[str, Any] | None = None  # run.json `rerun_of` (docs/21)
        # `rerun --from`: the old run id, for the line before the cut that is decided, not run.
        self.kept_from: str | None = None
        root = self.store.local_path("")
        if root is None:
            raise ValueError("V1 requires a local run store")
        info = RunInfo(layout.run_id, str(registry.root), f"file://{root.parent}")
        for executor in {id(e): e for e in self.executors.values()}.values():
            executor.prepare(info)

    def _open_log(self, settings: LogSettings, mask: Mask) -> None:
        root = Path(self.registry.root)
        path = root / settings.dir / f"{self.feature_name()}/{self.layout.run_id}.jsonl"
        sink = sink_class(settings.sink, root)(path, settings)
        self.log_file = path
        self.runlog = RunLog(
            sink,
            self.layout.run_id,
            lambda record: map_strings(record, mask),
            settings.level,
            settings.fields,
            core_count(path),
            self.feature_name(),
        )
        try:
            self.log_path = path.relative_to(root).as_posix()
        except ValueError:
            self.log_path = path.as_posix()

    def record(
        self,
        event: str,
        message: str = "",
        level: str = "info",
        job: StepJob | None = None,
        context: Mapping[str, Any] | None = None,
        **fields: Any,
    ) -> None:
        """A core record of the run log. A failing sink never stops the run."""
        if self.runlog is None:
            return
        context = dict(context or {})
        if job is not None:
            context = {
                **job.log_context,
                "step_id": job.step,
                "execution": job.execution,
                "attempt": job.attempt,
                "phase": job.phase,
            }
        try:
            self.runlog.core(event, message, level, context, **fields)
        except Exception as error:
            self.drop_log(error)

    def drop_log(self, error: Exception) -> None:
        """The run log failed: say so in skein.log and go on without it."""
        self.logger.error("the run log stopped: %s: %s", type(error).__name__, error)
        self.runlog = None

    def close_log(self) -> None:
        if self.runlog is not None:
            try:
                self.runlog.close()
            except Exception as error:
                self.drop_log(error)

    def definition(self, line: BoundLine) -> StepDef:
        return self.steps[line.step_id or ""]

    def kind(self, line: BoundLine) -> Kind:
        return self.registry.kinds[line.line.kind]

    def start_replay(
        self,
        execution: int,
        results: dict[str, Result],
        pending: dict[str, Any] | None,
        committed: bool,
        rerun_interrupted: bool,
    ) -> None:
        """Set up running the started line `execution` again after a resume."""
        self.replaying = True
        self.replay, self.replay_pending = dict(results), pending
        self.replay_commit, self.resume_execution = committed, execution
        self.rerun_interrupted = rerun_interrupted

    def end_replay(self) -> None:
        self.replaying = False
        self.replay, self.replay_pending = {}, None
        self.replay_commit, self.resume_execution = False, None

    def begin_line(self, line: BoundLine, frame: FrameView) -> None:
        if self.resume_execution is not None:
            # The line started before the engine stopped: same execution, no new record.
            self.line_execution, self.resume_execution = self.resume_execution, None
            self.current = line, frame
            kept, self.kept_from = self.kept_from, None
            if self.console:
                where = line.line.location.line
                self.console.engine(
                    f"line {where}: kept from run {kept}"
                    if kept
                    else f"line {where}: resumed {line.line.written_keyword} {line.line.text}"
                )
            return
        self.execution += 1
        self.line_execution = self.execution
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
        if isinstance(binding, Table):
            return self._table(binding, frame)
        if isinstance(binding, Literal):
            return binding.value
        if isinstance(binding, Template):

            def text(reference: Reference) -> str:
                value = self.resolve(reference, frame)
                return "" if value is None else str(value)

            return "".join(part if isinstance(part, str) else text(part) for part in binding.parts)
        ctx = frame.ctx
        # The row of a file is read by the worker of a step, never here (docs/20 · Loop
        # variables): `{x}` and `{x.field}` of rows fill a whole parameter or table cell.
        if (
            binding.namespace == "each"
            and len(binding.path) > 1
            and is_value(ctx.each.get(binding.path[0]), "Slice")
        ):
            raise ValueError(
                f"{{{'.'.join(binding.path)}}} is a field of a row of a file: it can only "
                "fill a whole parameter or a table cell (D013)"
            )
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

    def _row(
        self, binding: Binding | Cell, type_name: str, frame: FrameView
    ) -> dict[str, Any] | None:
        """`{x}` or `{x.field}` of a loop variable that holds a `Slice`: the engine never
        reads the row; it passes where the worker finds it (docs/20 · Loop variables)."""
        if not (isinstance(binding, Reference) and binding.namespace == "each"):
            return None
        item = frame.ctx.each.get(binding.path[0])
        if not is_value(item, "Slice") or type_name in ("slice", "chunk"):
            return None
        if len(binding.path) > 2:
            raise ValueError(f"{{{'.'.join(binding.path)}}} reads inside a field of a row")
        field = binding.path[1] if len(binding.path) == 2 else None
        return {"$row": item, "field": field}

    def _table(self, table: Table, frame: FrameView) -> list[dict[str, Any]]:
        """The rows of a data table: a literal cell is its text, a reference its value."""
        found = []
        for row in table.rows:
            cells: dict[str, Any] = {}
            for name, cell in zip(table.header, row, strict=True):
                moved = self._row(cell, "str", frame)
                cells[name] = moved if moved is not None else self.resolve(cell, frame)
            found.append(cells)
        return found

    def _parameter(self, binding: Binding, type_name: str, frame: FrameView) -> Any:
        if isinstance(binding, Table):
            return self._table(binding, frame)
        moved = self._row(binding, type_name, frame)
        if moved is not None:
            return moved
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
        if type_name in PARAM_TYPES:
            if not is_value(value, PARAM_TYPES[type_name]):
                raise ValueError(f"a {type_name} parameter takes a {PARAM_TYPES[type_name]} value")
            return value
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
        fresh: bool = False,
    ) -> StepJob:
        step = self.definition(line)
        types = {param.name: param.type for param in step.params}
        params = {
            name: self._parameter(binding, types.get(name, "str"), frame)
            for name, binding in line.params.items()
        }
        if step.keyword == "Start":
            params.update(
                {
                    name: frame.ctx.inputs[name]
                    for name in step.extra_params
                    if name in frame.ctx.inputs
                }
            )
        execution = self.line_execution
        if fresh:
            # A built-in job of a RUN line, which can have two: its own execution number.
            self.execution += 1
            execution = self.execution
        if step.keyword == "Watch":
            # A watcher job is its own execution, with no line.started record.
            self.execution += 1
            execution = self.execution
            params["event"] = dict(self.bus.event or {})
        ref = line.ref_name or step.name
        directory = self.layout.step_dir(execution, ref)
        logdir = (
            self.layout.hook_dir(execution, ref, phase)
            if phase in ("on_failure", "cleanup")
            else self.layout.attempt_dir(execution, ref, attempt)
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
            resolved = self.settings.get(binding_name) or Resolved()
            drivers[name] = {
                "binding": binding_name,
                "use": binding.use,
                "contract": binding.contract,
                "capabilities": list(step.drivers[name]),
                "options": binding.options,
                "state": state,
                "settings": resolved.values,
                "secret_settings": resolved.secret_env,
            }
            for variable in resolved.secret_env.values():
                env[variable] = variable
                secret_names.append(variable)
            for declared in self.registry.contracts[binding_name].env:
                original = declared.split(":")[0]
                env[original] = binding.env_map.get(original, original)
                if declared.endswith(":secret"):
                    secret_names.append(original)

        def files(value: Any) -> None:
            if isinstance(value, dict):
                # A Rows or Chunk source in the run store (a snapshot, or an earlier
                # output); a URI is read by the worker itself.
                if is_value(value) and value.get("root") == "run":
                    inputs.append(value["source"])
                if "$file" in value and value.get("root") == "run":
                    inputs.append(value["$file"])
                else:
                    for item in value.values():
                        files(item)
            elif isinstance(value, list):
                for item in value:
                    files(item)

        files(params)
        run_view = None
        if step.keyword == "Watch":
            # Frozen at this moment: later commits do not change what the watcher reads.
            run_view = f"{directory}/run_view.json"
            view = dataclasses.replace(frame.ctx, metrics=dict(self.metrics))
            self.store.write_bytes(
                run_view, (json.dumps(to_json(view), ensure_ascii=False) + "\n").encode()
            )
            inputs.append(run_view)
        options = {
            "executor": line.executor,
            "logdir": logdir,
            "max_output_bytes": self.registry.config.max_output_bytes,
        }
        if self.log_settings is not None:
            options["log_level"] = self.log_settings.level
        if step.cache and line.safe and self.cache and not self.dry_run:
            options["cache"] = True
        source = Path(step.source_file)
        if source.is_relative_to(self.registry.root):
            options["step_source"] = str(source.parent.relative_to(self.registry.root))
        timeout = line.line.sublines.timeout
        seconds = timeout.total_seconds() if timeout else step.timeout_s or 60
        return StepJob(
            f"{self.layout.run_id}/{execution}/{phase}/{attempt}",
            self.layout.run_id,
            execution,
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
            {
                "feature": self.feature_name(),
                "scenario": frame.scenario,
                "frame": frame.frame_id,
                "line": line.line.location.line,
                "keyword": line.line.keyword,
                "step": ref,
            },
        )

    def feature_name(self) -> str:
        """The feature path relative to the features folder, without `.feature`."""
        file = Path(self.plan.feature.location.file)
        root = Path(self.registry.root)
        try:
            relative = (
                (root / file)
                .resolve()
                .relative_to((root / self.registry.config.features).resolve())
            )
        except ValueError:
            relative = Path(file.name)
        return relative.with_suffix("").as_posix()

    def run_job(self, job: StepJob) -> Result:
        if job.job_id in self.replay:
            return self.replay.pop(job.job_id)
        pending = self.replay_pending
        if pending is not None and pending["job_id"] == job.job_id:
            self.replay_pending = None
            self.replaying = False
            return self._resume_job(from_json(StepJob, pending["job"]))
        self.replaying = False
        executor, handle = self.submit_job(job)
        self.active = executor, handle, job
        result = executor.wait(handle)
        self.active = None
        self.finish_job(executor, handle, job, result)
        return result

    def _resume_job(self, job: StepJob) -> Result:
        """The attempt that started before the engine stopped, by docs/03 §7."""
        executor = self.executors[job.options["executor"]]
        read_result = getattr(executor, "read_result", None)
        saved: Result | None = read_result(job) if read_result is not None else None
        if saved is not None:
            self.finish_job(executor, None, job, saved)
            return saved
        handle = executor.find(job.job_id)
        if handle is not None:
            self.active = executor, handle, job
            result = executor.wait(handle)
            self.active = None
            self.finish_job(executor, handle, job, result)
            return result
        line = self.current[0] if self.current else None
        safe = job.phase != "run" or (line is not None and line.safe)
        if safe or self.rerun_interrupted:
            return self.run_job(self._rerun(job))
        result = Result(
            1,
            reason="interrupted",
            message="the engine stopped while this attempt ran; it may or may not have happened",
            retryable=False,
        )
        self.finish_job(executor, None, job, result)
        return result

    def _rerun(self, job: StepJob) -> StepJob:
        """The same attempt in a new folder `<folder>-r<n>`."""
        options = dict(job.options)
        logdir = str(options.get("logdir", ""))
        number = 1
        while self.store.exists(f"{logdir}-r{number}"):
            number += 1
        options["logdir"] = f"{logdir}-r{number}"
        return dataclasses.replace(job, options=options)

    def submit_job(self, job: StepJob) -> tuple[Executor, Handle]:
        executor = self.executors[job.options["executor"]]
        self.job_started[job.job_id] = time.monotonic()
        self.record("step.started", job=job)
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
        return executor, handle

    def finish_job(
        self, executor: Executor, handle: Handle | None, job: StepJob, result: Result
    ) -> None:
        self.finish_records(job, result)
        step = self.steps.get(job.step)
        if step is not None and step.keyword == "Watch":
            ref = step.name
        else:
            ref = (self.current[0].ref_name if self.current else None) or job.step
        # Only a job with secrets can have a masked output.
        wanted = handle is not None and (self.console or job.secret_names)
        lines = list(executor.logs(handle)) if handle is not None and wanted else []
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

    def finish_records(self, job: StepJob, result: Result) -> None:
        """Copy the job's records into the run log, then write `step.finished`."""
        started = self.job_started.pop(job.job_id, None)
        if self.runlog is None:
            return
        try:
            self.runlog.copy_job(self.store, f"{job.options.get('logdir', job.workdir)}/step.jsonl")
        except Exception as error:
            self.drop_log(error)
            return
        status = (
            "skipped"
            if result.skipped
            else "failed"
            if result.code == 1
            else "pending"
            if result.pending
            else "ok"
        )
        duration = None if started is None else round((time.monotonic() - started) * 1000)
        extra: dict[str, Any] = {"cached": True} if result.cached else {}
        self.record(
            "step.finished",
            job=job,
            status=status,
            reason=result.reason,
            duration_ms=duration,
            **extra,
        )

    def outline(self, scenario: str) -> Per | None:
        return self.outlines.get(scenario)

    def outline_source(
        self, line: BoundLine, frame: FrameView, value: Any, per: Per
    ) -> OutlineSource:
        # A snapshot lives in the RUN line's own folder, so deleting the run removes it.
        folder = self.layout.step_dir(self.line_execution, line.ref_name or "each")
        sample = per.sample if per.sample is not None else self.plan.sample
        return build_source(
            value, per, self.registry.root, self.store, f"{folder}/snapshot", sample
        )

    def cap_failure(self, frame: FrameView, line: BoundLine, result: Result) -> Failure | None:
        if self.state is None or not isinstance(frame, Frame):
            return None
        return decide.cap_failure(line, result, frame, self.state, self)

    def commit(self, frame: FrameView, line: BoundLine, result: Result) -> None:
        if result.code == 1 or result.pending:
            raise ValueError("a failed or pending line cannot commit")
        self.commit_outputs(frame, line.key, result.outputs, result.metrics)

    def commit_outputs(
        self,
        frame: FrameView,
        ref: str | None,
        outputs: dict[str, Any],
        metrics: dict[str, float],
        count: bool = True,
    ) -> None:
        """Commit a new context version. `count` is false when the run totals already hold
        the metrics, as for the summed metrics of the passes of an outline."""
        if self.replay_commit:
            # Journaled and replayed before the engine stopped.
            self.replay_commit = False
            return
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
            count=count,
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

    @property
    def veto_message(self) -> str:
        """Why the last `step.before` gate said no."""
        return self.bus.veto

    def submit_async(self, job: StepJob) -> None:
        """Start an async watcher job; `wait_async_watchers` collects it."""
        self.bus.submit(job)

    def emit(self, event: str, **data: Any) -> bool:
        if self.replaying:
            # The events of the part of the line that ran before the engine stopped.
            return True
        if event == "step.retrying" and not self.bus.busy:
            self.retries += 1
            if self.console:
                self.console.engine(f"{data.get('step')}: retrying in {data.get('delay_s', 0):g} s")
        elif event == "scenario.started" and self.console:
            self.console.engine(f"scenario: {data.get('scenario')}")
        return self.bus.emit(event, **data)

    def pause(self, until: datetime) -> bool:
        """Block mode: sleep until the next check and say so; exit mode: stop the run."""
        if self.wait_mode == "exit":
            self.emit("run.paused", at=self.current[1] if self.current else None)
            return False
        seconds = max((until - self.now()).total_seconds(), 0.0)
        if self.console and self.current:
            line = self.current[0]
            message = f"{line.ref_name or line.line.text}: waiting for {line.line.text}"
            message += f", next check in {seconds:.0f} s"
            if self.wait_state is not None:
                left = (self.wait_state.deadline - self.now()).total_seconds()
                message += f", {max(left, 0):.0f} s left"
            self.console.engine(message)
        self.sleep(seconds)
        return True

    def sleep(self, seconds: float) -> None:
        if not self.replaying:
            time.sleep(seconds)

    def now(self) -> datetime:
        return datetime.now(UTC)

    def wait_checked(self, state: WaitState) -> None:
        self.wait_state = state
        self.journal.append("wait.checked", execution=self.line_execution, state=to_json(state))

    def resumed_wait(self) -> WaitState | None:
        state, self.resume_state = self.resume_state, None
        return state

    def wait_async_watchers(self) -> None:
        self.bus.wait_async()

    def log(self, message: str, level: int = logging.ERROR) -> None:
        self.logger.log(level, message)
        name = (
            "debug"
            if level < logging.INFO
            else "info"
            if level < logging.WARNING
            else ("warning" if level < logging.ERROR else "error")
        )
        self.record("log", message, name)

    def dry_capabilities(self, line: BoundLine) -> list[str]:
        """In a dry run, the line's capabilities that are not read-only, as driver.name."""
        if not self.dry_run:
            return []
        step = self.definition(line)
        found = []
        for driver, names in step.drivers.items():
            contract = self.registry.contracts.get(line.drivers.get(driver, driver))
            for name in names:
                capability = contract.capability(name) if contract else None
                if capability is None or not capability.read_only:
                    found.append(f"{driver}.{name}")
        return found

    def skip_dry(self, line: BoundLine, capabilities: list[str]) -> Result:
        """The result of a line a dry run does not execute: code 0 with its dry_outputs."""
        step = self.definition(line)
        name = line.ref_name or step.name
        folder = self.layout.files_dir(self.line_execution, name)

        def reference(value: Any) -> Any:
            """A `File` in `dry_outputs` is the file the step would have made: a reference to
            its place in the step's folder, which a dry run does not create."""
            if isinstance(value, File):
                return {"$file": f"{folder}/{value.path.name}", "root": "run"}
            if isinstance(value, Rows):
                data = value.to_json()
                data["source"] = f"{folder}/{Path(value.source).name}"
                data["index"] = {"$file": f"{folder}/{value.index.path.name}", "root": "run"}
                data["root"] = "run"
                return data
            if isinstance(value, list):
                return [reference(item) for item in value]
            if isinstance(value, dict):
                return {key: reference(item) for key, item in value.items()}
            return value

        result = Result(0, outputs={k: reference(v) for k, v in (step.dry_outputs or {}).items()})
        self.journal.append(
            "attempt.finished",
            job_id=f"{self.layout.run_id}/{self.line_execution}/run/1",
            result=to_json(result),
            skipped="dry-run",
            capabilities=capabilities,
        )
        frame = self.current[1] if self.current else None
        self.record(
            "step.finished",
            status="skipped",
            reason="dry-run",
            duration_ms=None,
            context={
                "feature": self.feature_name(),
                "scenario": frame.scenario if frame else None,
                "frame": frame.frame_id if frame else None,
                "line": line.line.location.line,
                "keyword": line.line.keyword,
                "step": name,
                "step_id": step.id,
                "execution": self.line_execution,
                "attempt": 1,
                "phase": "run",
            },
        )
        what = ", ".join(capabilities) or "wait"
        self.dry_skipped.append(f"line {line.line.location.line} {name} ({what})")
        if self.console:
            self.console.engine(f"{name}: dry run, not executed ({what})")
        return result

    def add_metrics(self, metrics: dict[str, float]) -> None:
        for name, value in metrics.items():
            self.metrics[name] = self.metrics.get(name, 0) + value
