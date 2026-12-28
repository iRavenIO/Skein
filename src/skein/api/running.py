"""Run a flow."""

from __future__ import annotations

import json
import traceback
from collections.abc import Callable, Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

from skein.api import controls
from skein.api.engine_job import run_on
from skein.api.last import asks, last_facts
from skein.api.naming import _line_feature
from skein.api.notes import ended, engine_failure
from skein.api.placing import placed
from skein.api.planning import Planning
from skein.api.results import PlanResult, Run
from skein.api.starting import (
    NO_GUARANTEE,
    away_of,
    begin_inputs,
    origin_of,
    refused,
    secret_names,
)
from skein.api.tracing import start_tracing, tracing_secrets
from skein.engine import controller, snapshot
from skein.engine.frames import RunState
from skein.engine.resume import ResumeError
from skein.engine.runtime import EngineRuntime
from skein.engine.staging import StagingError
from skein.env.masking import Masker
from skein.env.settings import Resolved
from skein.model.binding import binding_text
from skein.model.context import RunContext
from skein.model.controls import Stop
from skein.model.plan import Plan, Problem, every_line
from skein.model.protocols import Executor
from skein.model.result import Failure
from skein.model.serialize import to_json
from skein.planner.dataflow import line_references
from skein.planner.reach import reachable_lines
from skein.registry import Registry
from skein.registry.remote import Remote
from skein.registry.settings import resolve_log_service
from skein.sdk.driver import Driver
from skein.storage.journal import JournalTaken
from skein.storage.layout import RunLayout, new_run_id
from skein.storage.lock import RunLock
from skein.storage.logs import Console, append_log
from skein.storage.store import DirectoryStore


class Running(Planning):
    """Runs a flow, or one step alone."""

    def run(
        self,
        path: str | Path,
        inputs: Mapping[str, Any] | None = None,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
        console: Console | None = None,
        dry_run: bool = False,
        sample: int | None = None,
        cache: bool | None = None,
        stop: Stop | None = None,
        rehash: bool = False,
        strict: bool = False,
        max_parallel: int | None = None,
        on: str | None = None,
        follow: bool = False,
    ) -> Run:
        """Run a flow. With a console, step logs, engine messages and a summary are printed.
        A dry run executes only the steps whose capabilities are all read-only (docs/03 §8).
        `sample` runs only that many items of every `PER` line that has no `SAMPLE` of its own
        (docs/20 · Sub-lines of `PER`). `cache` turns the result cache on or off for this run;
        None takes the `[skein] cache` setting of the project. `stop` pauses the run after a
        line (docs/21; resolve its text with `resolve_stop`). `rehash` reads every input file
        again for the result cache, also one whose size and time did not change. `strict` gives
        a passed run exit status 5 when a step went on after a driver error. `max_parallel` is
        the most jobs at the same time; None takes `[skein] max_parallel`. `on` names an
        executor instance: the engine is then a job there, and this call returns when it is
        submitted, or with `follow` when the run ended (docs/16)."""
        if max_parallel is not None and max_parallel < 1:
            raise ValueError("max_parallel needs a number of 1 or more")
        if on is not None:
            if executor is not None or driver_objects is not None:
                raise ValueError("on: an executor or driver objects cannot go to another machine")
            return run_on(
                self,
                on,
                path,
                inputs,
                console,
                follow,
                new_run_id(),
                stop,
                lambda built: reachable_lines(built, stop=controls.cut_line(stop)),
                dry_run,
                sample,
                cache=cache,
                rehash=rehash,
                strict=strict,
                max_parallel=max_parallel,
            )
        registry = self._registry_with(driver_objects)
        chosen = self._executors(executor, driver_objects)
        planned = self._plan(path, inputs, registry, dry_run, sample, executors=chosen)
        if planned.plan is None:
            return Run(None, None, "invalid", 2, problems=planned.problems)
        reached = reachable_lines(planned.plan, stop=controls.cut_line(stop))
        found = placed(self, planned.plan, registry, chosen, reached)
        problems = (*planned.problems, *found.problems, *self.store_problems())
        if problems:
            return Run(None, None, "invalid", 2, problems=problems)
        return self._begin(
            planned,
            registry,
            chosen,
            found.resolved,
            self.claim_run(),
            console,
            dry_run,
            cache=cache,
            stop=stop,
            rehash=rehash,
            strict=strict,
            max_parallel=max_parallel,
        )

    def _begin(
        self,
        planned: PlanResult,
        registry: Registry,
        chosen: dict[str, Executor],
        resolved: Mapping[str, Resolved],
        run_id: str,
        console: Console | None,
        dry_run: bool,
        cache: bool | None = None,
        **controls: Any,
    ) -> Run:
        """Start the engine on a new run."""
        built = planned.plan
        assert built is not None
        store = self.open_run(run_id)
        root = RunContext(
            run_id,
            inputs=planned.inputs,
            config=self.config.config,
            path=[built.entry],
        )

        def start(rt: EngineRuntime) -> RunState:
            if rt.journal.behind():
                raise ResumeError(f"run {run_id} has started already")
            store.write_bytes(
                rt.layout.plan_json,
                (json.dumps(to_json(built), ensure_ascii=False) + "\n").encode(),
            )
            state = RunState([], root)
            if asks(built):
                rt.last = last_facts(self, planned.path, built, state.started)
            return state

        return self._drive(
            built,
            registry,
            store,
            chosen,
            console,
            self.wait or self.config.wait,
            start,
            resolved,
            planned.remote,
            dry_run,
            cache=self.config.cache if cache is None else cache,
            inputs_resolved=planned.inputs_resolved,
            **controls,
        )

    def _drive(
        self,
        built: Plan,
        registry: Registry,
        store: DirectoryStore,
        chosen: dict[str, Executor],
        console: Console | None,
        wait_mode: str,
        setup: Callable[[EngineRuntime], RunState],
        resolved: Mapping[str, Resolved],
        remote: Remote | None = None,
        dry_run: bool = False,
        held: RunLock | None = None,
        cache: bool | None = None,
        stop: Stop | None = None,
        rerun_of: dict[str, Any] | None = None,
        rehash: bool = False,
        strict: bool = False,
        trace_id: str | None = None,
        inputs_resolved: Mapping[str, str] | None = None,
        max_parallel: int | None = None,
    ) -> Run:
        """Run the controller on a new or rebuilt state, under the run's lock (`held` when
        the caller has taken it already; the caller releases it)."""
        run_id = store.root.name
        layout = RunLayout(run_id, store)
        environment = self.environment
        log_settings, _ = resolve_log_service(registry, environment, self.settings)
        secrets = secret_names(built, registry, resolved)
        values = [environment[name] for name in secrets if name in environment]
        values += [*self.store_secrets(), *tracing_secrets(self)]
        masker = Masker([*values, *(remote.secrets if remote is not None else ())])
        if console is not None:
            console.mask = masker.mask
        state = RunState([], RunContext(run_id))
        status, exit_status = "failed", 4
        lock = held or RunLock(layout)
        if held is None:
            answer = refused(lock, run_id, store.root, console, self.store_secrets())
            if answer is not None:
                return answer
        rt: EngineRuntime | None = None
        try:
            rt = EngineRuntime(
                built,
                registry,
                layout,
                chosen,
                console=console,
                mask=masker.mask,
                wait_mode=wait_mode,
                dry_run=dry_run,
                settings=resolved,
                log_settings=log_settings,
                cache=self.config.cache if cache is None else cache,
            )
            rt.lock = lock
            if lock.engine is not None and not lock.engine.guaranteed:
                rt.warnings.append(NO_GUARANTEE)
            rt.stop, rt.rerun_of, rt.remote, rt.strict = stop, rerun_of, remote, strict
            rt.max_parallel = max_parallel
            rt.pool.limit = max_parallel or rt.pool.limit
            rt.trace_id = trace_id or rt.trace_id
            rt.known["origin"] = origin_of(self, built).to_json()
            if self.inside is not None:
                rt.known["on"] = self.inside.on
                rt.snapshot = self.inside.snapshot
            rt.inputs_resolved = dict(inputs_resolved or {})
            state = setup(rt)
            start_tracing(self, rt, state, masker.to_pass_on())
            begin_inputs(rt, state.root, built, away_of(chosen), rehash, dry_run)
            snapshot.prepare(rt)
            status = controller.run(built, state, rt)
            exit_status = controller.exit_status_of(status, state, rt)
        except ResumeError as error:
            problem = Problem("R003", str(error), hint="See the runs with: skein runs")
            return Run(run_id, store.root, "invalid", 2, problems=(problem,))
        except KeyboardInterrupt:
            status, exit_status = "failed", 1
            state.failed = True
            state.failure = Failure("interrupted", "stopped by Ctrl-C")
            if rt is not None:
                with suppress(Exception):
                    rt.interrupt()
                # No run.finished record: the run stays resumable.
                with suppress(Exception):
                    controller.write_run_json(rt, state, status, exit_status)
        except (snapshot.SnapshotError, StagingError, JournalTaken) as error:
            status, exit_status = "failed", 4
            state.failed, state.failure = True, Failure("error", masker.mask(str(error)))
            if isinstance(error, JournalTaken):
                # The other engine writes the files of the run in the store; this one stops.
                store.disconnect()
            with suppress(Exception):
                append_log(store, layout.core_log, str(error) + "\n", masker.mask)
                if rt is not None:
                    controller.write_run_json(rt, state, status, exit_status)
            if console is not None:
                console.engine(str(error))
        except Exception as error:
            # The engine itself failed: keep the run inspectable, report exit status 4.
            status, exit_status = "failed", 4
            log = store.root / layout.core_log
            state.failed, state.failure = True, engine_failure(error, log, masker.mask, console)
            with suppress(Exception):
                append_log(store, layout.core_log, traceback.format_exc(), masker.mask)
            if rt is not None:
                with suppress(Exception):
                    rt.services.stop()
                with suppress(Exception):
                    controller.write_run_json(rt, state, status, exit_status)
        finally:
            if rt is not None:
                rt.close_log()
            with suppress(OSError):
                store.publish(layout.core_log)
            if held is None:
                lock.release()
        return ended(run_id, store.root, status, exit_status, state, rt, console)

    def step(
        self,
        text: str,
        inputs: Mapping[str, Any] | None = None,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
        console: Console | None = None,
    ) -> Run:
        """Run one flow line alone, wrapped in a one-line flow. It may read only
        `input` and `config`."""
        path = _line_feature(text, self.runs_dir() / ".steps")
        planned = self._plan(path, inputs, self._registry_with(driver_objects))
        problems = [
            Problem(
                "P029",
                f"skein step reads only input and config, not {binding_text(reference)}",
                bound.line.location,
                "Give the value as --input instead.",
            )
            for bound in every_line(planned.lines)
            for reference in line_references(bound)
            if reference.namespace not in ("input", "config", "failure")
        ]
        if problems:
            return Run(None, None, "invalid", 2, problems=tuple(problems))
        return self.run(path, inputs, executor, driver_objects, console)
