"""`skein export`: copy what a run left behind into a folder or an archive (docs/11 ·
`skein export`). It reads the run's folder and never writes to it."""

from __future__ import annotations

import json
import shutil
import tarfile
import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from skein.storage.paths import local_file
from skein.storage.show import Execution, Shown
from skein.storage.store import DirectoryStore

PARTS = ("returns", "outputs", "logs", "journal", "plan")


def parts_of(include: Iterable[str]) -> tuple[str, ...]:
    """The parts to export, in a fixed order; `all` is every part."""
    names = [name.strip() for name in include if name.strip()]
    unknown = [name for name in names if name not in (*PARTS, "all")]
    if unknown or not names:
        raise ValueError(
            f"{', '.join(unknown) or 'nothing'} cannot be exported; "
            f"name one or more of {', '.join(PARTS)}, or all"
        )
    return PARTS if "all" in names else tuple(part for part in PARTS if part in names)


def check_target(target: Path, archive: Path | None, force: bool, run: Path | None = None) -> None:
    """Raise `ValueError` when the export would write into the run, or over something."""
    if run is not None and target.resolve().is_relative_to(run.resolve()):
        raise ValueError(f"{target} is inside the run's own folder")
    if target.exists() and not target.is_dir():
        raise ValueError(f"{target} is not a folder")
    if force:
        return
    if archive is not None:
        if archive.exists():
            raise ValueError(f"{archive} exists; add --force to replace it")
    elif target.is_dir() and any(target.iterdir()):
        raise ValueError(f"{target} is not empty; add --force to write into it")


def export_run(
    shown: Shown,
    project: Path,
    target: Path,
    include: Iterable[str] = ("returns",),
    archive: bool = False,
    force: bool = False,
    store: DirectoryStore | None = None,
) -> list[Path]:
    """Write the parts under `target`, or one archive of them. Returns the files written.
    `store` has the files of the run; without it, its folder has."""
    parts = parts_of(include)
    packed = target / f"{shown.run_id}.tar.gz" if archive else None
    check_target(target, packed, force, shown.folder)
    target.mkdir(parents=True, exist_ok=True)
    if packed is None:
        return _Export(shown, project, target, store).write(parts)
    with tempfile.TemporaryDirectory(prefix="skein-export-") as folder:
        tree = Path(folder)
        files = _Export(shown, project, tree, store).write(parts)
        with tarfile.open(packed, "w:gz") as tar:
            for file in files:
                tar.add(file, arcname=file.relative_to(tree).as_posix())
    return [packed]


class _Export:
    def __init__(
        self, shown: Shown, project: Path, out: Path, store: DirectoryStore | None
    ) -> None:
        self.shown, self.project, self.out = shown, project, out
        self.store = store or DirectoryStore(shown.folder)
        self.written: list[Path] = []
        self.taken: set[Path] = set()

    def write(self, parts: tuple[str, ...]) -> list[Path]:
        for part in parts:
            getattr(self, part)()
        return self.written

    # -- parts -------------------------------------------------------------------

    def returns(self) -> None:
        """Each file as `<name><suffix>`; the other values together in `returns.json`."""
        values: Mapping[str, Any] = self.shown.data.get("returned") or {}
        if set(values) == {"value"}:  # a RETURN without a name
            values = {"result": values["value"]}
        rest = {name: v for name, v in values.items() if not self.files(v, self.out, name)}
        if rest:
            path = self.free(self.out / "returns.json")
            path.write_text(json.dumps(rest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            self.written.append(path)

    def outputs(self) -> None:
        """The files of each line under `outputs/<line>-<key or step>/`. A line that ran more
        than once has a folder per execution, named by its number."""
        times: dict[int, int] = {}
        for execution in self.shown.executions:
            times[execution.line] = times.get(execution.line, 0) + 1
        for execution in self.shown.executions:
            folder = self.out / "outputs" / f"{execution.line}-{_label(execution)}"
            if times[execution.line] > 1:
                folder /= f"{execution.number:04d}"
            for name, value in (execution.outputs or {}).items():
                # A RUN line repeats the files of the lines it called; rejected.jsonl is its own.
                if not execution.run_line or name == "rejected":
                    self.files(value, folder)

    def logs(self) -> None:
        """The run log, the engine's log, and the logs of each attempt."""
        log = self.shown.data.get("log")
        run = self.shown.folder
        if log and (self.project / log).is_file():
            self.copy(self.project / log, self.out / "logs" / Path(log).name)
        for path in sorted(run.glob("engine/*/run.jsonl")):  # of an engine that was a job
            self.copy(path, self.out / "logs" / path.relative_to(run))
        for path in [run / "skein.log", *sorted((run / "steps").rglob("step.*"))]:
            if path.is_file() and path.name in ("skein.log", "step.log", "step.jsonl"):
                self.copy(path, self.out / "logs" / path.relative_to(run))

    def journal(self) -> None:
        self.copy(self.shown.folder / "journal.jsonl", self.out / "journal.jsonl")

    def plan(self) -> None:
        self.copy(self.shown.folder / "plan.json", self.out / "plan.json")

    # -- values ------------------------------------------------------------------

    def files(self, value: Any, folder: Path, name: str | None = None) -> bool:
        """Copy the files a value stands for: a `File`, a `Folder` or a list of files. False
        for any other value. Without a name a file keeps its own."""
        if isinstance(value, list) and value and all(_is_local(v, "$file") for v in value):
            for item in value:
                self.files(item, folder / name if name else folder)
            return True
        if _is_local(value, "$file"):
            source = local_file(value, self.project, self.store)
            self.copy(source, folder / (name + source.suffix if name else source.name))
            return True
        if _is_local(value, "$folder"):
            if value["root"] == "run":
                self.store.bring([value["$folder"]])  # a part of it may be here
            source = local_file(value, self.project, self.store, "$folder")
            for path in sorted(p for p in source.rglob("*") if p.is_file()):
                self.copy(path, folder / (name or source.name) / path.relative_to(source))
            return True
        return False

    def copy(self, source: Path, to: Path) -> None:
        if not source.is_file():
            url = getattr(self.store, "url", "")
            if url.startswith("memory://"):
                raise ValueError(
                    f"the files of the run were in {url}, which ends with its process; "
                    "set [store] url to a folder or a remote store, then run the flow again"
                )
            raise ValueError(f"{source} is gone; the run cannot be exported in full")
        to = self.free(to)
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, to)
        self.written.append(to)

    def free(self, path: Path) -> Path:
        """The path, or `name-2.txt` and so on when this export has written it already."""
        found, number = path, 1
        while found in self.taken:
            number += 1
            found = path.with_name(f"{path.stem}-{number}{path.suffix}")
        self.taken.add(found)
        return found


def _is_local(value: Any, key: str) -> bool:
    return (
        isinstance(value, dict) and key in value and value.get("root") in ("run", "project", "abs")
    )


def _label(execution: Execution) -> str:
    name = execution.key or execution.step
    return "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
