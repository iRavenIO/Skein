"""Resume a paused or interrupted run."""

from __future__ import annotations

import json
from collections.abc import Mapping
from contextlib import suppress
from pathlib import Path
from typing import Any

from skein.api import controls
from skein.api.engine_job import resume_on
from skein.api.engine_needs import elsewhere, on_instance, usable
from skein.api.fetching import refresh
from skein.api.naming import now_at
from skein.api.placing import placed
from skein.api.results import (
    Run,
)
from skein.api.running import Running
from skein.api.starting import refused
from skein.engine.resume import resume_run
from skein.model.controls import Stop
from skein.model.plan import Problem
from skein.model.protocols import Executor
from skein.model.result import Failure
from skein.model.serialize import from_json
from skein.sdk.driver import Driver
from skein.storage.journal import Journal, JournalError
from skein.storage.layout import RunLayout
from skein.storage.lock import RunLock
from skein.storage.logs import Console
from skein.storage.store import DirectoryStore

START_NEW = "The run cannot be resumed; start a new run with skein run."


class Resuming(Running):
    """Continues a run from its journal."""

    def resume(
        self,
        run_id: str,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
        console: Console | None = None,
        force: bool = False,
        rerun_interrupted: bool = False,
        stop: Stop | None = None,
        on: str | None = None,
        follow: bool = False,
    ) -> Run:
        """Continue a paused or interrupted run (docs/03 §7). It keeps its id and folder.
        It waits in exit mode unless `wait` says otherwise, so a run whose wait is still
        not done pauses again. `rerun_interrupted` runs an interrupted attempt of a step
        that is not safe again instead of failing its line. A run that is only in a remote
        store is brought here first. `on` names an executor instance: the engine that goes on
        is then a job there, as with `run`."""
        folder = self.runs_dir() / run_id
        if on is not None and (executor is not None or driver_objects is not None):
            raise ValueError("on: an executor or driver objects cannot go to another machine")
        if on is not None and (unusable := usable(self, on)) is not None:
            return Run(run_id, None, "invalid", 2, problems=(unusable, *self.problems))
        try:
            if on is not None or not (folder / "journal.jsonl").is_file():
                refresh(self, run_id)
        except (OSError, ValueError, JournalError) as error:
            return self._broken(run_id, folder, str(error), "Look at the run in the store.")
        if not (folder / "run.json").is_file():
            return self._unknown(run_id)
        if not (folder / "journal.jsonl").is_file():
            return self._not_begun(run_id, folder)
        data: dict[str, Any] = {}
        with suppress(OSError, ValueError):  # what is wrong with it is said under the lock
            data = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        there = self.copy_of(data)
        if there is not self:  # a copy of the project, with the names of the first
            return there.resume(
                run_id,
                executor,
                driver_objects,
                console,
                force,
                rerun_interrupted,
                stop,
                on,
                follow,
            )
        if wrong := self.store_problems():
            return Run(run_id, folder, "invalid", 2, problems=tuple(wrong))
        store = self.open_run(run_id)
        lock = RunLock(RunLayout(run_id, store))
        answer = refused(lock, run_id, folder, console, self.store_secrets())
        if answer is not None:
            return answer
        try:
            # Read the run only while holding its lock: another engine may be writing it.
            try:
                data = json.loads((folder / "run.json").read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                return self._broken(
                    run_id, folder, f"{folder / 'run.json'} cannot be read: {error}"
                )
            try:
                records = list(Journal(folder / "journal.jsonl").read())
            except (OSError, ValueError) as error:
                path = folder / "journal.jsonl"
                return self._broken(run_id, folder, f"{path} cannot be read: {error}")
            try:
                Journal(RunLayout(run_id, store).journal, store).sync()
            except JournalError as error:
                return self._broken(run_id, folder, str(error), "Look at the run in the store.")
            if records and records[-1].get("type") == "run.finished":
                completed = self._complete_run_json(store, data, records[-1])
                if completed is not None:
                    return completed
            if not records or records[0].get("type") != "run.started":
                what = "is empty" if not records else "does not start with a run.started record"
                return self._broken(run_id, folder, f"{folder / 'journal.jsonl'} {what}")
            registry = self._registry_with(driver_objects)
            dry_run = bool(data.get("dry_run"))
            chosen = self._executors(executor, driver_objects)
            places = chosen if on is None else elsewhere(chosen)
            planned = self._plan_again(records, data, registry, executors=places, on=on)
            if console is not None and now_at(path := Path(self.root) / data["feature"]) != path:
                console.engine(f"{path.name} is now {planned.path.name}")
            if planned.plan is None or planned.problems:
                return Run(run_id, folder, "invalid", 2, problems=planned.problems)
            built = planned.plan
            reached = controls.reached_after(built, records, stop)
            asked = built if on is None else on_instance(self, built, on)
            found = placed(self, asked, registry, chosen, reached)
            if found.problems:
                return Run(run_id, folder, "invalid", 2, problems=tuple(found.problems))
            if on is not None:
                lock.release()  # the engine there takes it
                options = {"force": force, "rerun_interrupted": rerun_interrupted}
                return resume_on(
                    self, on, store, planned, found.resolved, console, follow, stop, options
                )
            return self._drive(
                built,
                registry,
                store,
                chosen,
                console,
                self.wait or "exit",
                lambda rt: resume_run(built, records, rt, force, rerun_interrupted),
                found.resolved,
                planned.remote,
                dry_run,
                lock,
                stop=stop,
                rerun_of=data.get("rerun_of"),
                strict=bool(data.get("strict")),
                max_parallel=data.get("max_parallel"),
                trace_id=data.get("trace_id"),
                inputs_resolved=data.get("inputs_resolved"),
            )
        finally:
            lock.release()

    @staticmethod
    def _complete_run_json(
        store: DirectoryStore, data: dict[str, Any], closing: dict[str, Any]
    ) -> Run | None:
        """The engine stopped between the journal's `run.finished` and the write of
        `run.json`: finish that write from the journal. None when `run.json` is final."""
        if data.get("status") == closing.get("status"):
            return None
        data.update(
            status=closing["status"],
            exit_status=closing["exit_status"],
            finished=closing["ts"],
            failure=closing.get("failure"),
            metrics=closing.get("metrics", {}),
            path=closing.get("path", data.get("path", [])),
        )
        data.update(
            {k: closing[k] for k in ("failed_passes", "returned", "settled") if k in closing}
        )
        if closing.get("reason") is not None:
            data["reason"] = closing["reason"]
        data.pop("waiting", None)
        data.pop("stopped", None)
        text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        store.write_bytes("run.json", text.encode())
        failure = closing.get("failure")
        return Run(
            store.root.name,
            store.root,
            closing["status"],
            closing["exit_status"],
            tuple(data["path"]),
            failure=from_json(Failure, failure) if failure else None,
            settled=data.get("settled", []),
        )

    def _unknown(self, run_id: str) -> Run:
        where = self.store_url if self.store_access() is not None else str(self.runs_dir())
        message, hint = f"no run {run_id!r} in {where}", "See the runs with: skein runs"
        problem = Problem("R001", message, hint=hint)
        return Run(run_id, None, "invalid", 2, problems=(problem,))

    def _not_begun(self, run_id: str, folder: Path) -> Run:
        """The run has a `run.json` and no journal: it was submitted, and that is all."""
        with suppress(OSError, ValueError):
            data = json.loads((folder / "run.json").read_text(encoding="utf-8"))
            if data.get("status") == "submitted":
                message = f"the engine of run {run_id} has not begun on {data.get('on')}"
                hint = "Look at its job there. If it is gone, start a new run with skein run."
                return self._broken(run_id, folder, message, hint)
            if data.get("on") is not None:
                return self._broken(run_id, folder, f"the engine of run {run_id} never began")
        return self._unknown(run_id)

    @staticmethod
    def _broken(run_id: str, folder: Path, message: str, hint: str = START_NEW) -> Run:
        problem = Problem("R006", message, hint=hint)
        return Run(run_id, folder, "invalid", 2, problems=(problem,))
