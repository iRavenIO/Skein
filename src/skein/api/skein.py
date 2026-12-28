"""The class `Skein`: the parts of the API together, and the run store."""

from __future__ import annotations

import contextlib
from collections.abc import Collection, Iterable, Iterator, Mapping
from pathlib import Path
from typing import Any

from skein.api import cache, controls, once, probing
from skein.api.parts import Parts, parts_of
from skein.api.results import (
    Run,
)
from skein.api.resuming import Resuming
from skein.api.texts import flow_path
from skein.api.triggers import TriggerFiles, trigger_files
from skein.env.masking import Masker
from skein.model.controls import Stop
from skein.model.plan import Problem
from skein.model.protocols import Executor
from skein.model.stores import StoreError
from skein.planner.plan import as_read
from skein.planner.scope import Scope, scope_at
from skein.sdk.driver import Driver, ProbeRow
from skein.storage.export import export_run
from skein.storage.logs import Console
from skein.storage.once_remote import Records
from skein.storage.show import Shown


class Skein(Resuming):
    """A project: its configuration, its steps and drivers, and its flows."""

    def clear_cache(self) -> Path | None:
        """Remove `<runs>/.cache/` (`skein cache clear`). Returns the folder removed, or None
        when there was none."""
        return cache.clear(self.runs_dir())

    @contextlib.contextmanager
    def _once_place(self) -> Iterator[Records]:
        """Where the records of `ONCE` are. A request that the store refuses is the `ValueError`
        of every command that reads the store, with the secrets masked."""
        try:
            with self.asking():
                try:
                    yield self.once_records_place()
                except once.Halted as error:
                    raise self._halted(error) from None
        except StoreError as error:
            raise self.store_error(error) from None

    def _halted(self, error: once.Halted) -> ValueError:
        """What `forget` or `done` had changed when it stopped, and why it stopped."""
        cause = error.__cause__
        text = Masker(self.store_secrets()).mask(str(cause))
        what = "forgot" if error.action == "forget" else "set to done"
        made = f" ({', '.join(error.made)})" if error.made else ""
        return ValueError(
            f"{what} {len(error.made)} of {error.named} records{made}, then stopped: "
            f"{type(cause).__name__}: {text}; {error.at} may be changed in part (skein once list)"
        )

    def once_records(self, flow: str | None = None) -> list[dict[str, Any]]:
        """The records of `ONCE` in the run store, the oldest first, or those of the flow with
        this name (docs/09 · Once records). Each has its `hash` besides the fields of its file."""
        with self._once_place() as place:
            return once.records(place, flow)

    def forget_once(self, which: str, dry_run: bool = False) -> list[dict[str, Any]]:
        """Remove the records that `which` names, so that a later run does the thing again: the
        start of a hash (6 characters or more), one part of a key, or a whole key with ` / `
        between its parts. One part names only records of this project. Returns them; with
        `dry_run` nothing is removed."""
        with self._once_place() as place:
            return once.forget(place, which, self.config.name, dry_run)

    def once_of_others(self, which: str) -> int:
        """How many records of other projects in the run store have `which` as a part of their
        key. `forget_once` and `done_once` leave them."""
        with self._once_place() as place:
            return once.of_others(place, which, self.config.name)

    def done_once(self, which: str, dry_run: bool = False) -> list[dict[str, Any]]:
        """Say that the things that `which` names were done, so that no later run does them: for
        a lost answer. `which` is as in `forget_once`. A later run skips the line, because nobody
        has its outputs. Returns the records that change; those that are done stay as they are,
        and so does one that a run may still work on, unless `which` is its hash."""

        def ended() -> set[str]:
            return {str(run["id"]) for end in ("passed", "failed") for run in self.list_runs(end)}

        with self._once_place() as place:
            return once.done(place, which, self.config.name, dry_run, ended)

    def show(
        self, run_id: str = "last", stop: str | None = None, pass_: int | None = None
    ) -> Shown:
        """What a run did, or with a stop everything about one line of it (docs/21 ·
        `skein show`). Reads the run store only and takes no lock. The stop is resolved
        against the run's own `plan.json`. Raises `ValueError` for an unknown run or an
        empty run store, and for a stop that names no line of the run."""
        return controls.show(self, run_id, stop, pass_)

    def probe(self, address: str) -> list[ProbeRow]:
        """Try the ways a driver binding can be used, with real calls (docs/17 · Probe).
        Raises `ValueError` when it cannot be probed."""
        return probing.probe(self, address)

    def export(
        self,
        run_id: str,
        dir: str | Path,
        include: Iterable[str] = ("returns",),
        archive: bool = False,
        force: bool = False,
    ) -> list[Path]:
        """Copy what a run left behind (docs/11 · `skein export`): its returned values, and
        with `include` its `outputs`, `logs`, `journal` and `plan`, or `all`. Returns the
        files written. Raises `ValueError` for an unknown run or part, and for a target that
        is not empty unless `force`."""
        shown = self.show(run_id)
        try:
            with self.asking(shown.run_id):
                store = self.open_run(shown.run_id)
                return export_run(shown, Path(self.root), Path(dir), include, archive, force, store)
        except StoreError as error:
            raise self.store_error(error) from None

    def last_run(self) -> str | None:
        """The newest run in the run store, by id (`last`)."""
        return controls.last_run(self)

    def rerun(
        self,
        run_id: str,
        frm: str,
        *,
        stop: Stop | None = None,
        cache: bool | None = None,
        console: Console | None = None,
        executor: Executor | str | None = None,
        driver_objects: Mapping[str, Driver] | None = None,
    ) -> Run:
        """A new run that reuses `run_id` up to the first time the line `frm` started, and
        runs the flow as it is now from that line (docs/21 · `skein rerun`). The old run
        is not changed. `run_id` may be `last`."""
        return controls.rerun(
            self,
            run_id,
            frm,
            stop=stop,
            cache=cache,
            console=console,
            executor=executor,
            driver_objects=driver_objects,
        )

    def parts(self, flow: str | Path) -> Parts:
        """The parts of a flow, one for each job of a CI (docs/21 · A run in parts). `whole`
        says why the flow must be one job. It runs nothing."""
        return parts_of(self, flow)

    def resolve_stop(
        self,
        text: str,
        flow: str | Path | None = None,
        run_id: str | None = None,
        inputs: Mapping[str, Any] | None = None,
    ) -> tuple[int, str | None] | Problem:
        """The line number and key a stop names (docs/21 · Stops), or the problem: against a
        flow file as it is now, or against the flow of a run with that run's inputs."""
        return controls.resolve_stop(self, text, flow, run_id, inputs)

    def triggers(self, names: Collection[str] | None = None) -> TriggerFiles:
        """The files that make a platform start the flows of the project by their `START` lines
        (docs/18 · Trigger packages): path from the project root -> content, from every
        installed writer or from those in `names`. It writes nothing. `refused` and `problems`
        of the answer say which lines no installed writer accepts. Raises `ValueError` for a
        name that is not installed."""
        return trigger_files(self, names)

    def scope_at(
        self, flow: str | Path, line: int, column: int = 1, *, text: str | bytes | None = None
    ) -> Scope:
        """The names a reference may use at this position of a flow file, and the scenarios
        and stops it has (docs/11 · `skein scope`), for an editor. It works on a flow with
        a syntax error: `partial_from` is the line of the first one. A `text` is used instead of
        what the file holds, which then need not exist; `ValueError` for a path that cannot be
        a flow of the project."""
        path = Path(flow) if Path(flow).is_absolute() else Path(self.root) / flow
        if text is not None:
            path = flow_path(self.root, flow)
        typed = self.project_settings
        defs = typed.defs if typed is not None else ()
        held = path.read_text(encoding="utf-8") if text is None else as_read(text)
        return scope_at(held, str(path), line, column, self.registry, defs)
