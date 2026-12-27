"""The names of flow files, and runs made before a file had its name of today (docs/11)."""

from __future__ import annotations

import dataclasses
import hashlib
from collections.abc import Sequence
from pathlib import Path

from skein.model.feature import FEATURE_SUFFIX, Location
from skein.model.plan import Problem

OLD_SUFFIX = ".feature"  # until 0.4.0
OLD_FOLDER = "features"  # until 0.6.0
FOLDER = "flows"


def now_at(path: Path) -> Path:
    """Where a file that a run recorded is now: under its new name when `skein migrate` renamed
    it or its folder, else at the same path."""
    if path.exists():
        return path
    parts = path.parts
    folders = [path.parent]
    folders += [
        Path(*parts[:n], FOLDER, *parts[n + 1 : -1])
        for n in range(len(parts) - 2, 0, -1)
        if parts[n] == OLD_FOLDER
    ]
    names = [path.name]
    if path.suffix == OLD_SUFFIX:
        names.append(path.with_suffix(FEATURE_SUFFIX).name)
    found = (folder / name for folder in folders for name in names)
    return next((file for file in found if file.is_file()), path)


def renamed_problems(problems: Sequence[Problem], recorded: Path, now: Path) -> tuple[Problem, ...]:
    """The problems with the file as it is named now."""
    return tuple(
        dataclasses.replace(p, location=dataclasses.replace(p.location, file=str(now)))
        if p.location is not None and p.location.file == str(recorded)
        else p
        for p in problems
    )


def none_found(where: Path) -> Problem:
    hint = "Give an existing flow file or folder."
    if where.is_dir() and any(where.rglob(f"*{OLD_SUFFIX}")):
        hint = (
            f"Skein flow files end in {FEATURE_SUFFIX}; `skein migrate extension` renames those "
            f"that end in {OLD_SUFFIX}."
        )
    elif where.name == FOLDER and not where.exists() and where.with_name(OLD_FOLDER).is_dir():
        hint = f"The folder is {FOLDER}/ now; `skein migrate flow` changes a project."
    return Problem("P005", "no flow files found", Location(str(where), 1), hint)


def _line_feature(text: str, folder: Path) -> Path:
    """A flow with one scenario of one line, in `folder`, named after the line."""
    folder.mkdir(parents=True, exist_ok=True)
    name = hashlib.sha256(text.encode()).hexdigest()[:12]
    path = folder / f"step-{name}{FEATURE_SUFFIX}"
    path.write_text(f"FLOW: skein step\n  {text.strip()}\n", encoding="utf-8")
    return path
