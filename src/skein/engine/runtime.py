"""The engine's implementation of the Runtime protocol."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import logging
import os
import re
import secrets
import time
from collections.abc import Mapping
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from skein.builtin.rows import IndexRows, RecordOnce, WriteRejected
from skein.engine import decide, snapshot
from skein.engine.beside import Beside
from skein.engine.branches import ROOT, Branch, LineState, Pool, Running
from skein.engine.each import build_source
from skein.engine.events import Bus
from skein.engine.exporter import Exporter
from skein.engine.frames import Frame, RunState
from skein.engine.inputs import Change, Inputs
from skein.engine.progress import Progress
from skein.engine.services import LOOK_S, Services
from skein.engine.staging import Staging
from skein.env.masking import OUTPUT_MASKED
from skein.env.settings import Resolved
from skein.executors.base import BaseExecutor
from skein.model.binding import Binding, Cell, Literal, Reference, Table, Template
from skein.model.controls import Stop
from skein.model.definitions import StepDef
from skein.model.feature import OnceMark, Per
from skein.model.job import HOOK_PHASES, RunInfo, StepJob
from skein.model.plan import BoundLine, Plan
from skein.model.protocols import Executor, FrameView, Handle, Kind, OutlineSource
from skein.model.result import Failure, Result, WaitState
from skein.model.serialize import from_json, to_json
from skein.registry import Registry
from skein.registry.remote import Remote
from skein.registry.secrets import config_value, secrets_of
from skein.registry.settings import default_capture
from skein.sdk.contract import step_hash
from skein.sdk.driver import map_strings
from skein.sdk.loading import PROJECT_MODULE
from skein.sdk.patterns import convert_literal
from skein.sdk.step import File
from skein.sdk.values import PARAM_TYPES, Rows, is_secret, is_uri, is_value
from skein.services.log import LogSettings, sink_class
from skein.storage.branches import branch_span
from skein.storage.journal import Journal, JournalError
from skein.storage.layout import RunLayout
from skein.storage.lock import RunLock
from skein.storage.logs import Console, Mask, core_logger
from skein.storage.mirror import MirroredStore
from skein.storage.once import RECORD_ONCE_ID, is_plain, key_hash, value_text
from skein.storage.runlog import RunLog, core_count
from skein.storage.snapshots import write_snapshot
from skein.storage.store import DirectoryStore


def traceparent(trace_id: str, execution: int) -> str:
    """The W3C trace context of an execution. Its span follows from the trace and the number,
    so every attempt, also after a resume, has the same one."""
    span = hashlib.sha256(f"{trace_id}/{execution}".encode()).hexdigest()[:16]
    return f"00-{trace_id}-{span}-01"


TURN_S = 5.0  # the longest wait of an engine that holds a lock in a store
_ONE_PARAMETER = re.compile(r"\{(\w+)\}")


def states_of(job: StepJob) -> list[str]:
    """The folders of the run store in which the drivers of a job keep their state."""
    return [str(binding["state"]) for binding in job.drivers.values() if binding.get("state")]


def store_options(store: DirectoryStore) -> dict[str, Any]:
    """What a worker needs to open a remote store: the settings as a variable, and the names of
    the variables with its secrets."""
    if not isinstance(store, MirroredStore):
        return {}
    env = store.worker_settings().env()
    return {"store_env": env, "store_secrets": list(store.settings.secret_env.values())}


def access_of(executor: object) -> str:
    return str(getattr(executor, "access", "direct"))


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
        self.trace_id = secrets.token_hex(16)  # one per run (docs/16 · The job)
        self.max_parallel: int | None = None  # `--max-parallel` of this run, also for a resume
        self.strict = False  # a driver error that a step caught gives exit status 5
        self.last: dict[str, str] = {}  # {last.…}, when the flow asks
        self.inputs_resolved: dict[str, str] = {}  # inputs that an earlier run returned
        self.remote: Remote | None = None  # the URIs of the run
        self.inputs: Inputs | None = None  # what the run was given, compared at its end
        self.inputs_changed: list[Change] = []
        self.fingerprints: dict[str, dict[str, str]] = {}  # input file -> its hash and stamp
        self.settings = dict(settings or {})  # binding name -> its resolved settings
        self.all_settings = settings is not None  # those of every line that can run
        assert layout.store is not None
        self.store = layout.store
        self.journal = Journal(layout.journal, self.store)
        self.lock: RunLock | None = None  # the one this engine holds, to be renewed
        self.executors = dict(executors if executors is not None else registry.executors)
        self.steps = {step.id: step for step in registry.sources.all()}
        for cls in (
            IndexRows,
            WriteRejected,
            RecordOnce,
        ):  # never matched by a line, but run as jobs
            self.steps[cls.to_def().id] = cls.to_def()
        self.outlines = {s.name: s.per for s in plan.feature.scenarios if s.outline and s.per}
        self.scenarios = {s.name: s for s in plan.feature.scenarios}
        self.dry_run = dry_run
        self.execution = 0  # the last execution number given to a line or a watcher
        self.bus = Bus(self)
        self.wait_mode = wait_mode
        self.metrics: dict[str, float] = {}
        self.branch = Branch(ROOT, [])  # the one the engine works on
        self.pool = Pool(registry.config.max_parallel)
        self.console = console
        self.progress = Progress(self, console)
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
        self.dry_skipped: list[str] = []  # each line a dry run did not execute
        self.state: RunState | None = None  # set by the controller
        # Run controls (docs/21): the stop of this session, what stopped the run, and the
        # lines that ran.
        self.stop: Stop | None = None
        self.stopped: dict[str, Any] | None = None
        self.ran: set[int] = set()
        self.rerun_of: dict[str, Any] | None = None  # run.json `rerun_of` (docs/21)
        self.snapshot: str | None = None  # the key of the project archive of this run
        self.lock_hash: str | None = None  # the SHA-256 of uv.lock
        self.run_info = info = RunInfo(
            layout.run_id, str(registry.root), self.store.url, store_options(self.store)
        )
        environment = next(
            (e.environment for e in self.executors.values() if isinstance(e, BaseExecutor)),
            os.environ,
        )
        self.beside = Beside(self.store, info, environment, self.wait_for)
        self.staging = Staging(self.store, registry.root, self.beside, self.log, registry.origin)
        self.exporter: Exporter | None = None  # sends the spans of the run (docs/17 · Tracing)
        self.capture_bytes: int | None = None  # the most of a call that is kept for it
        self.known: dict[str, Any] = {}  # more for `run.json`
        self.services = Services(self)
        for executor in {id(e): e for e in self.executors.values()}.values():
            if isinstance(executor, BaseExecutor):
                executor.run_store = self.store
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
        """End the exporter of the spans, whose fault is one warning, and the run log."""
        if self.exporter is not None and (fault := self.exporter.finish()):
            self.log(fault, logging.WARNING)
        if self.runlog is not None:
            try:
                self.runlog.close()
            except Exception as error:
                self.drop_log(error)

    def definition(self, line: BoundLine) -> StepDef:
        return self.steps[line.step_id or ""]

    def kind(self, line: BoundLine) -> Kind:
        return self.registry.kinds[line.line.kind]

    @property
    def stop_skip(self) -> bool:
        return self.line.stop_skip

    @stop_skip.setter
    def stop_skip(self, skip: bool) -> None:
        self.line.stop_skip = skip

    @property
    def line(self) -> LineState:
        return self.branch.line

    def use(self, branch: Branch) -> None:
        """Go on with this branch: what follows is about its line."""
        self.branch = branch
        self.journal.branch = branch.id
        if self.state is not None:
            self.state.branch = branch

    def labelled(self, text: str) -> str:
        """Text of the console, with the branch it is about unless that is the main one."""
        return text if self.branch.id == ROOT else f"{text} [{self.branch.id}]"

    def start_replay(
        self,
        execution: int,
        results: dict[str, Result],
        pending: dict[str, Any] | None,
        committed: bool,
        rerun_interrupted: bool,
    ) -> None:
        """Set up running the started line `execution` again after a resume."""
        line = self.line
        line.replaying = True
        line.replay, line.replay_pending = dict(results), pending
        line.replay_commit, line.resumed = committed, execution
        line.rerun_interrupted = rerun_interrupted

    def end_replay(self) -> None:
        line = self.line
        line.replaying, line.unresolved = False, ""
        line.replay, line.replay_pending = {}, None
        line.replay_commit, line.resumed = False, None

    def next_execution(self) -> int:
        self.execution += 1
        return self.execution

    def begin_line(self, line: BoundLine, frame: FrameView, failure: Failure | None = None) -> None:
        """`failure` is that of a line which did not begin, and whose `OTHERWISE` runs."""
        state = self.line
        state.begun = True
        if state.resumed is not None:
            # The line started before the engine stopped: same execution, no new record.
            state.execution, state.resumed = state.resumed, None
            state.current = line, frame
            kept, state.kept_from = state.kept_from, None
            if kept:
                self.progress.keep(line, frame, f"kept from run {kept}", kept)
            elif state.replay_commit:
                source = line.line
                self.progress.keep(line, frame, f"resumed {source.written_keyword} {source.text}")
            else:
                self.progress.start(line, frame, resumed=True)
            return
        state.execution = self.next_execution()
        state.current = line, frame
        self.journal.append(
            "line.started",
            frame=frame.frame_id,
            line=line.line.location.line,
            execution=state.execution,
            **({"failure": to_json(failure)} if failure is not None else {}),
        )
        self.progress.start(line, frame)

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
        # variables): `{x}` and `{x.field}` of rows fill a parameter, a doc string or a cell.
        if (
            binding.namespace == "each"
            and len(binding.path) > 1
            and is_value(ctx.each.get(binding.path[0]), "Slice")
        ):
            raise ValueError(
                f"{{{'.'.join(binding.path)}}} is a field of a row of a file: it can only "
                "fill a parameter, a doc string or a table cell (D013)"
            )
        namespaces: dict[str, Any] = {
            "input": ctx.inputs,
            "config": ctx.config,
            "each": ctx.each,
            "ref": ctx.outputs,
            "run": {"id": ctx.run_id, "failure": ctx.failure or {}},
            "last": self.last,
            "failure": self.line.failure or {},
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

    def _secret(self, binding: Binding | Cell, frame: FrameView) -> dict[str, Any] | None:
        """A secret project setting: the worker takes its value from the environment, so it
        is never in a job, the journal or a log."""
        if not isinstance(binding, Reference):
            return None
        if binding.namespace == "each" and len(binding.path) == 1:
            value = frame.ctx.each.get(binding.path[0])  # an input of a scenario with NEEDS
        elif binding.namespace == "config":
            value = config_value(frame.ctx.config, binding)
        else:
            return None
        return value if is_secret(value) else None

    def _template(self, binding: Binding | Cell, frame: FrameView) -> dict[str, Any] | None:
        """A template that holds a row, a field of a row or a secret: its text with numbered places,
        and the value or the `$row` of each. The worker fills it. None for any other."""
        if not isinstance(binding, Template):
            return None
        found = [
            (part, self._row(part, "str", frame) or self._secret(part, frame))
            for part in binding.parts
            if isinstance(part, Reference)
        ]
        if all(row is None for _, row in found):
            return None
        text = ""
        parts: dict[str, Any] = {}
        for part in binding.parts:
            if isinstance(part, str):
                text += part.replace("{", "{{").replace("}", "}}")
                continue
            reference, row = found[len(parts)]
            name = f"p{len(parts)}"
            text += f"{{{name}}}"
            parts[name] = row if row is not None else self.resolve(reference, frame)
        return {"$template": text, "parts": parts}

    def _table(self, table: Table, frame: FrameView) -> list[dict[str, Any]]:
        """The rows of a data table: a literal cell is its text, a reference its value."""
        found = []
        for row in table.rows:
            cells: dict[str, Any] = {}
            for name, cell in zip(table.header, row, strict=True):
                moved = (
                    self._row(cell, "str", frame)
                    or self._secret(cell, frame)
                    or self._template(cell, frame)
                )
                cells[name] = moved if moved is not None else self.resolve(cell, frame)
            found.append(cells)
        return found

    def _with_fingerprints(self, value: Any) -> Any:
        """The parameters of a cached step, whose input files carry the hash that was made
        when the run started, so that no job reads them again for the cache key."""
        if isinstance(value, list):
            return [self._with_fingerprints(item) for item in value]
        if not isinstance(value, dict):
            return value
        if "$file" in value or "$folder" in value:
            if value.get("root") in ("run", "uri", "store"):
                return value
            path = Path(
                self.registry.root, value.get("$file") or value["$folder"]
            )  # an absolute path stays as it is
            return {**value, **self.fingerprints.get(str(path), {})}
        return {key: self._with_fingerprints(item) for key, item in value.items()}

    def _file(self, value: Any) -> Any:
        """The file value of a job. A URI carries the fingerprint its source plugin gave, once
        per run; one that a step made is asked for here."""
        uri = value.get("$file") if isinstance(value, dict) else value
        if isinstance(uri, str) and is_uri(uri):
            if self.remote is None:
                raise ValueError(f"{uri}: this run cannot read remote storage")
            return self.remote.value(uri)
        return self.staging.value_of(value) if isinstance(value, str) else value

    def _parameter(self, binding: Binding, type_name: str, frame: FrameView) -> Any:
        if isinstance(binding, Table):
            return self._table(binding, frame)
        moved = (
            self._row(binding, type_name, frame)
            or self._secret(binding, frame)
            or self._template(binding, frame)
        )
        if moved is not None:
            return moved
        value: Any = self.resolve(binding, frame)
        if value is None:
            return None
        if type_name == "str":
            return str(value)
        # A path given as text (a literal, an input, a config value) starts at the project
        # root; a File output of an earlier step already names its run-root path.
        if type_name == "file":
            return self._file(value)
        if type_name == "folder":
            if isinstance(value, str):
                if is_uri(value):
                    raise ValueError(f"{value}: folders on remote storage are not supported yet")
                return self.staging.value_of(value, "$folder")
            if not isinstance(value, dict) or "$folder" not in value:
                raise ValueError("a folder parameter takes a path or a Folder value")
            return value
        if type_name == "files":
            if isinstance(value, str):
                value = [value]
            return [self._file(path) for path in value]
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

    def _once(
        self, line: BoundLine, frame: FrameView, params: dict[str, Any]
    ) -> dict[str, Any] | None:
        """The key of a `ONCE` line, for its worker. A value that holds a file or a row stays
        as it is: only the worker reads data."""
        if line.once is None:
            return None
        parts = line.once.parts if isinstance(line.once, Template) else (line.once,)
        if any(
            isinstance(part, Reference) and self._secret(part, frame) is not None for part in parts
        ):
            raise ValueError("a secret cannot be the value of ONCE: its record would show it")
        sub = line.line.sublines.once
        alone = _ONE_PARAMETER.fullmatch(self.definition(line).once)
        if sub is not None and sub.reference is None and alone is not None:
            value = params.get(alone[1])  # as the step gets it: a file is a file, not its path
        else:
            data = self._row(line.once, "str", frame) or self._template(line.once, frame)
            value = data or self.resolve(line.once, frame)
        control = line.line.control
        name = frame.scenario if isinstance(control, OnceMark) else line.line.sublines.as_name
        key: list[str | None] = [self.registry.config.name, self.plan.feature.name, name or ""]
        if not is_plain(value):
            return {"key": [*key, None], "value": value}
        whole = [str(part) for part in (*key, value_text(value))]
        return {"key": whole, "hash": key_hash(whole)}

    def once_of(self, line: BoundLine, frame: FrameView) -> tuple[dict[str, Any], list[str]] | None:
        """The key of a line with `ONCE`, or of the mark of a call, as its own job has it, and what
        a worker needs to read it. None when the line has no key: then it has no record either."""
        if line.once is None or self.dry_run:
            return None
        if line.step_id is None:
            line = dataclasses.replace(line, step_id=RECORD_ONCE_ID)
        try:
            job = self.build_job(line, frame)
        except Exception as error:  # a value that is missing: the line failed for it
            self.log(f"the record of ONCE has no key: {error}", logging.WARNING)
            return None
        given = {k: v for k, v in job.options["once"].items() if k != "safe"}
        return given, job.inputs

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
        execution = self.line.execution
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
        access = access_of(self.executors.get(line.executor or ""))
        params = self.staging.for_job(params, access)
        inputs: list[str] = []
        env = {declared.split(":")[0]: declared.split(":")[0] for declared in step.env}
        secret_names = [
            declared.split(":")[0] for declared in step.env if declared.endswith(":secret")
        ]
        settings = secrets_of(line, frame.ctx.config)  # from the line, never from its data
        env.update({variable: variable for variable in settings})
        secret_names += settings
        drivers: dict[str, dict[str, Any]] = {}
        named: dict[str, bool] = {}  # by the settings of the bindings, and whether secret
        for name, binding_name in line.drivers.items():
            if binding_name in self.services.all:  # `Services.for_job` gives the rest
                drivers[name] = {
                    "binding": binding_name,
                    "service": binding_name,
                    "capabilities": list(step.drivers[name]),
                    "state": self.layout.driver_state(binding_name),
                }
                inputs.append(self.layout.driver_state(binding_name))
                continue
            binding = self.registry.config.drivers[binding_name]
            state = self.layout.driver_state(binding_name)
            inputs.append(state)
            if self.all_settings and binding_name not in self.settings:
                # The line before the cut of a rerun does not run again: its results are there.
                self.line.unresolved = binding_name
                if not self.line.replaying:
                    self.refuse_unresolved()
            resolved = self.settings.get(binding_name) or Resolved()
            contract = self.registry.contracts[binding_name]
            drivers[name] = {
                "binding": binding_name,
                "use": binding.use,
                "contract": binding.contract,  # as it is written; only a fake needs it
                "contract_name": contract.name,
                "capabilities": list(step.drivers[name]),
                "options": binding.options,
                "state": state,
                "settings": resolved.values,
                "secret_settings": resolved.secret_env,
                **self.capture(contract.name, resolved.values),
            }
            for variable, secret in resolved.variables.items():
                named[variable] = named.get(variable, False) or secret
            for variable in resolved.secret_env.values():
                env[variable] = variable
                secret_names.append(variable)
            for declared in contract.env:
                original = declared.split(":")[0]
                env[original] = binding.env_map.get(original, original)
                if declared.endswith(":secret"):
                    secret_names.append(original)
        for_drivers = [variable for variable in named if variable not in env]
        env.update({variable: variable for variable in for_drivers})
        secret_names += [variable for variable, secret in named.items() if secret]

        def files(value: Any) -> None:
            if isinstance(value, dict):
                # A Rows or Chunk source in the run (a snapshot, or an earlier output) or
                # beside it (a staged input); a URI is read by the worker itself.
                there = ("run", "store") if access == "sync" else ("run",)
                if is_value(value) and value.get("root") in there:
                    inputs.append(value["source"])
                name = value.get("$file") or value.get("$folder")
                if name and value.get("root") in there:
                    inputs.append(name)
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
        options: dict[str, Any] = {
            "executor": line.executor,
            "logdir": logdir,
            "max_output_bytes": self.registry.config.max_output_bytes,
            "store": {
                "url": self.store.url,
                "access": access,
            },
            "project": snapshot.options_of(self.executors.get(line.executor or ""), self),
            "frame": frame.frame_id,
            "settings": line.settings,  # of the instance and of the tags of the line; no secret
        }
        if settings:
            options["secret_settings"] = settings
        if for_drivers:
            options["driver_env"] = for_drivers
        if self.capture_bytes is not None and drivers:
            options["capture_bytes"] = self.capture_bytes
        if self.log_settings is not None:
            options["log_level"] = self.log_settings.level
        once = self._once(line, frame, params) if phase == "run" and not self.dry_run else None
        if once is not None:
            if "value" in once:
                once["value"] = self.staging.for_job(once["value"], access)
            options["once"] = {**once, "safe": line.safe}
            files(once.get("value"))
        elif step.cache and line.safe and self.cache and not self.dry_run:
            options["cache"] = True
            params = self._with_fingerprints(params)
        source = Path(step.source_file)
        if source.is_relative_to(self.registry.root):
            source = source.relative_to(self.registry.root)
            options["step_source"] = str(source.parent)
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
            source.as_posix() if step.id.startswith(PROJECT_MODULE) else None,
            traceparent(self.trace_id, execution),
            self.branch.id,
            branch_span(self.trace_id, self.branch.id),
        )

    def capture(self, contract: str, settings: Mapping[str, Any]) -> dict[str, str]:
        """What a tracer gets of the calls of a driver, for its worker; nothing in a run that is
        not traced."""
        if self.capture_bytes is None:
            return {}
        return {"capture": settings.get("capture") or default_capture(self.registry, contract)}

    def feature_name(self) -> str:
        """The flow path relative to the flows folder, without `.skein`."""
        file, root = Path(self.plan.feature.location.file), Path(self.registry.root)
        origin = self.registry.origin
        if origin is not None and origin.flow is not None:
            file = root / origin.flow
        try:
            relative = (
                (root / file).resolve().relative_to((root / self.registry.config.flows).resolve())
            )
        except ValueError:
            relative = Path(file.name)
        return relative.with_suffix("").as_posix()

    def run_job(self, job: StepJob) -> Result:
        """Run a job and wait for it: the START line, a gate, and the job that writes the
        rejected passes. Jobs of other branches that finish meanwhile are kept for them."""
        found = self.prepare_job(job)
        if isinstance(found, StepJob):
            found = self.wait_for_services(found)
        if isinstance(found, StepJob):
            while not self.has_slot(found):
                self.collect()
            found = self.submit_line_job(found)
        if isinstance(found, Result):
            return found
        while found.result is None:
            self.collect()
        return found.result

    def prepare_job(self, job: StepJob) -> Result | Running | StepJob:
        """What is known of a job before it starts: its result, or the job that still runs,
        from before a resume; else the job to submit."""
        line = self.line
        if job.job_id in line.replay:
            result = line.replay.pop(job.job_id)
            if result.code == 1 or result.pending:
                # The line counts it again; `rebuild` already did.
                self.add_metrics({name: -value for name, value in result.metrics.items()})
            return result
        self.refuse_unresolved()
        pending = line.replay_pending
        line.replaying = False
        if pending is not None and pending["job_id"] == job.job_id:
            line.replay_pending = None
            before = from_json(StepJob, pending["job"])
            if before.options["executor"] not in self.executors:
                # The engine was at another place, where it had this instance: the same attempt,
                # as it would be made here.
                options = {**job.options, "logdir": before.options["logdir"]}
                before = dataclasses.replace(job, options=options)
            return self._resume_job(before, "cancelled" in pending)
        return job

    def refuse_unresolved(self) -> None:
        """No job starts for a driver without its settings: its defaults would run in silence
        where the project says something else."""
        if self.line.unresolved:
            name = self.line.unresolved
            raise RuntimeError(f"the settings of drivers.{name} were not resolved")

    def wait_for_services(self, job: StepJob) -> StepJob | Result:
        """The job once the services it uses are ready, for a line that nothing runs beside."""
        since = time.monotonic()
        while (found := self.for_services(job, time.monotonic() - since)) is None:
            time.sleep(self.services.poll_s)
            self.renew()
        return found

    def for_services(self, job: StepJob, waited_s: float) -> StepJob | Result | None:
        """The job with the drivers of its services, or its failure, which is recorded; None
        while a service is not ready."""
        found = self.services.for_job(job, waited_s)
        if isinstance(found, Result):
            self.finish_job(self.executors[job.options["executor"]], None, job, found)
        return found

    def has_slot(self, job: StepJob) -> bool:
        return self.pool.free(self.executors[job.options["executor"]])

    def submit_line_job(self, job: StepJob) -> Running:
        executor, handle = self.submit_job(job)
        return self._running(executor, handle, job)

    def _running(self, executor: Executor, handle: Handle, job: StepJob) -> Running:
        item = Running(executor, handle, job, self.branch)
        self.pool.running.append(item)
        return item

    def collect(self, timeout_s: float | None = None) -> Running | None:
        """Wait for the first job that finishes and record it for its branch."""
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        while True:
            left = None if deadline is None else max(deadline - time.monotonic(), 0)
            item = self.pool.wait(self.at_most(left))
            self.renew()
            if item is not None:
                break
            if deadline is not None and time.monotonic() >= deadline:
                return None
        assert item.result is not None
        now = self.branch
        self.use(item.branch)
        self.finish_job(item.executor, item.handle, item.job, item.result)
        self.use(now)
        return item

    def _resume_job(self, job: StepJob, cancelled: bool) -> Result | Running | StepJob:
        """The attempt that started before the engine stopped, by docs/03 §7. The saved
        result of a cancelled one says only that."""
        executor = self.executors[job.options["executor"]]
        read_result = None if cancelled else getattr(executor, "read_result", None)
        saved: Result | None = read_result(job) if read_result is not None else None
        if saved is not None:
            self.finish_job(executor, None, job, saved)
            return saved
        handle = executor.find(job.job_id)
        if handle is not None:
            return self._running(executor, handle, job)
        line = self.line.current[0] if self.line.current else None
        safe = job.phase != "run" or (line is not None and line.safe)
        if safe or self.line.rerun_interrupted:
            return self._rerun(job)
        result = Result(
            1,
            reason="interrupted",
            message="the engine stopped while this attempt ran; it may or may not have happened",
            retryable=False,
            lost=True,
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
        self.journal.sync()
        if access_of(executor) == "direct":
            self.store.bring([*job.inputs, job.workdir])  # what a job elsewhere made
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
        self.settle(job)
        self.finish_records(job, result)
        step = self.steps.get(job.step)
        if step is not None and step.keyword == "Watch":
            ref = step.name
        else:
            ref = (self.line.current[0].ref_name if self.line.current else None) or job.step
        # Only a job with secrets can have a masked output.
        wanted = handle is not None and (self.console or job.secret_names)
        lines = list(executor.logs(handle)) if handle is not None and wanted else []
        if any(OUTPUT_MASKED in text for text in lines):
            self.warnings.append(f"{ref}: {OUTPUT_MASKED}")
        ref = self.labelled(ref)
        if self.console:
            self.console.step_lines(ref, lines, self.progress.key, Path(self.registry.root))
            if result.code == 1:
                why = f"{result.reason or 'failed'}: {result.message or ''}".rstrip(": ")
                self.progress.say(
                    f"{ref}: {job.phase} attempt {job.attempt} failed: {why}",
                    f"try {job.attempt} failed: {result.message or result.reason or 'no reason'}",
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

    def settle(self, job: StepJob) -> None:
        """When the store has a remote side: what a job made is there, and what the engine reads
        of it is here."""
        logdir = str(job.options.get("logdir", job.workdir))
        if access_of(self.executors[job.options["executor"]]) == "sync":
            self.store.bring([logdir])
            for path in states_of(job):  # the worker changed its own copy
                self.store.forget_local(path)
            return
        for path in (logdir, job.workdir, *states_of(job)):
            self.store.publish(path)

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
        if result.once:
            extra["once"] = True
        if result.is_fallback:
            extra["fallback"] = result.message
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
        folder = self.layout.step_dir(self.line.execution, line.ref_name or "each")
        sample = per.sample if per.sample is not None else self.plan.sample
        if per.chunk is not None:
            value = self.staging.of(value)
        return build_source(
            value, per, self.registry.root, self.store, f"{folder}/snapshot", sample
        )

    def committed(self, frame: FrameView, key: str | None) -> dict[str, Any] | None:
        return frame.ctx.outputs.get(key or "") if self.line.replay_commit else None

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
        if self.line.replay_commit:
            # Journaled and replayed before the engine stopped.
            self.line.replay_commit = False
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
        self.journal.sync()
        write_snapshot(self.layout, updated)

    def interrupt(self) -> None:
        """Ctrl-C: cancel the running jobs and journal their interrupted results. A resume
        takes a cancelled attempt as one that did not finish (docs/03 §7)."""
        running, self.pool.running = self.pool.running, []
        with suppress(JournalError):  # the jobs must stop even when the store cannot be reached
            self.journal.sync()
        for item in running:
            item.executor.cancel(item.handle)
        for item in running:
            result = item.executor.wait(item.handle)
            self.use(item.branch)
            self.journal.append(
                "attempt.finished",
                job_id=item.job.job_id,
                result=to_json(result),
                cancelled=result.reason == "interrupted",
            )
            self.log(f"interrupted while {item.job.job_id} ran", logging.WARNING)
        self.services.stop()
        self.journal.sync()

    @property
    def veto_message(self) -> str:
        """Why the last `step.before` gate said no."""
        return self.bus.veto

    def submit_async(self, job: StepJob) -> None:
        """Start an async watcher job; `wait_async_watchers` collects it."""
        self.bus.submit(job)

    def emit(self, event: str, **data: Any) -> bool:
        if self.line.replaying:
            # The events of the part of the line that ran before the engine stopped.
            return True
        if event == "step.retrying" and not self.bus.busy:
            self.retries += 1
            delay = f"{data.get('delay_s', 0):g} s"
            self.progress.say(f"{data.get('step')}: retrying in {delay}", f"tries again in {delay}")
        elif event == "scenario.started" and self.console:
            self.console.scenario(str(data.get("scenario")))
        return self.bus.emit(event, **data)

    def pause(self, until: datetime) -> bool:
        """Block mode: sleep until the next check and say so; exit mode: stop the run."""
        if self.wait_mode == "exit":
            wait = self.line.wait
            self.progress.wait("", wait.deadline if wait is not None else None, None)
            self.emit("run.paused", at=self.line.current[1] if self.line.current else None)
            return False
        self.sleep(self.announce_wait(until))
        return True

    def announce_wait(self, until: datetime) -> float:
        """Say on the console what the line waits for; the seconds to its next check."""
        seconds = max((until - self.now()).total_seconds(), 0.0)
        if self.console and self.line.current:
            line = self.line.current[0]
            message = f"{line.ref_name or line.line.text}: waiting for {line.line.text}"
            message += f", next check in {seconds:.0f} s"
            if self.line.wait is not None:
                left = (self.line.wait.deadline - self.now()).total_seconds()
                message += f", {max(left, 0):.0f} s left"
            deadline = self.line.wait.deadline if self.line.wait is not None else None
            self.progress.wait(message, deadline, seconds)
        return seconds

    def sleep(self, seconds: float) -> None:
        if not self.line.replaying:
            self.journal.sync()
            until = time.monotonic() + seconds
            while (left := until - time.monotonic()) > 0:
                turn = self.at_most(left)
                time.sleep(left if turn is None else turn)
                self.renew()

    def at_most(self, seconds: float | None) -> float | None:
        """How long the engine may wait at one time: 5 s when it must renew its lock, 1 s when it
        looks after services."""
        most = [] if self.lock is None or self.lock.engine is None else [TURN_S]
        if self.services.live:
            most.append(LOOK_S)
        return min([*most, *([] if seconds is None else [seconds])], default=None)

    def renew(self) -> None:
        """What the engine does now and then while it waits."""
        if self.lock is not None:
            self.lock.renew()
        self.services.look()

    def wait_for(self, executor: Executor, handle: Handle) -> Result:
        """Wait for one job, and keep the lock meanwhile."""
        while (turn := self.at_most(None)) is not None:
            found = executor.wait_any([handle], turn)
            self.renew()
            if found is not None:
                return found[1]
        return executor.wait(handle)

    def now(self) -> datetime:
        return datetime.now(UTC)

    def wait_checked(self, state: WaitState) -> None:
        self.line.wait = state
        self.journal.append("wait.checked", execution=self.line.execution, state=to_json(state))

    def resumed_wait(self) -> WaitState | None:
        state, self.line.resumed_wait = self.line.resumed_wait, None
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
            if driver not in line.drivers and driver in step.optional_drivers:
                continue  # not bound
            binding = line.drivers.get(driver, driver)
            if binding in self.services.all:  # a dry run starts no service
                found += [f"{driver}.{name}" for name in names]
                continue
            contract = self.registry.contracts.get(binding)
            for name in names:
                capability = contract.capability(name) if contract else None
                if capability is None or not capability.read_only:
                    found.append(f"{driver}.{name}")
        return found

    def skip_dry(self, line: BoundLine, capabilities: list[str]) -> Result:
        """The result of a line a dry run does not execute: code 0 with its dry_outputs."""
        step = self.definition(line)
        name = line.ref_name or step.name
        folder = self.layout.files_dir(self.line.execution, name)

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
            job_id=f"{self.layout.run_id}/{self.line.execution}/run/1",
            result=to_json(result),
            skipped="dry-run",
            capabilities=capabilities,
        )
        frame = self.line.current[1] if self.line.current else None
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
                "execution": self.line.execution,
                "attempt": 1,
                "phase": "run",
            },
        )
        what = ", ".join(capabilities) or "wait"
        if line.line.sublines.once is not None:
            what += ", once"
        self.dry_skipped.append(f"line {line.line.location.line} {name} ({what})")
        if (key := self.progress.key) is not None:
            self.progress.dry.add(key)
        self.progress.say(f"{name}: dry run, not executed ({what})", f"not executed ({what})")
        return result

    def add_metrics(self, metrics: dict[str, float]) -> None:
        for name, value in metrics.items():
            self.metrics[name] = self.metrics.get(name, 0) + value
