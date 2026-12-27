"""Discover project folders and entry points."""

from __future__ import annotations

import importlib
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, cast

from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.model.protocols import Kind
from skein.registry.interface import interface_problem, top_package
from skein.sdk.driver import Driver
from skein.sdk.loading import collect_steps, load_folder, project_path
from skein.sdk.step import Step


def load_kinds() -> dict[str, Kind]:
    return {entry.name: cast(Kind, entry.load()()) for entry in entry_points(group="skein.kinds")}


def load_executors(problems: list[Problem] | None = None) -> dict[str, Any]:
    """The executor types of the installed packages, by name."""
    found = {}
    for entry in entry_points(group="skein.executors"):
        try:
            found[entry.name] = entry.load()
        except Exception as error:
            if problems is not None:
                problems.append(
                    Problem(
                        "R007",
                        f"cannot load the executor type {entry.name!r}: {error}",
                        Location(entry.name, 1),
                        "Correct the package that registers it under skein.executors.",
                    )
                )
    return found


def load_driver_contracts(problems: list[Problem] | None = None) -> dict[str, DriverDef]:
    """The contracts of installed driver packages: the `skein.drivers` entry points. Each
    names a `Driver` class; installing a package binds nothing."""
    found: dict[str, DriverDef] = {}
    for entry in entry_points(group="skein.drivers"):
        try:
            refused = (
                interface_problem(top_package(entry.value)) if hasattr(entry, "value") else None
            )
            if refused is not None:
                if problems is not None:
                    problems.append(refused)
                continue
            loaded = entry.load()
            if not isinstance(loaded, type) or not issubclass(loaded, Driver):
                raise TypeError("it is not a Driver class")
            found[entry.name] = loaded.contract()
        except Exception as error:
            if problems is not None:
                problems.append(
                    Problem(
                        "R007",
                        f"cannot load the driver contract {entry.name!r}: {error}",
                        Location(entry.name, 1),
                        "Correct the package that registers it under skein.drivers.",
                    )
                )
    return found


def is_folder(entry: str, root: str | Path) -> bool:
    """Whether an entry of `[use] steps` is a folder, and not an installed package."""
    return entry.endswith("/") or (Path(root) / entry).is_dir()


def load_step_source(
    entry: str,
    root: str | Path,
    problems: list[Problem] | None = None,
    known_as: str | None = None,
) -> list[StepDef]:
    errors = problems if problems is not None else []
    path = Path(root) / entry
    classes: list[type[Step]] = []
    if is_folder(entry, root):
        classes, found = load_folder(path, root, known_as)
        errors.extend(found)
    else:
        selected = [
            ep
            for ep in entry_points(group="skein.steps")
            if ep.dist is not None
            and ep.dist.name.lower().replace("_", "-") == entry.lower().replace("_", "-")
        ]
        if not selected:
            errors.append(
                Problem(
                    "R003",
                    f"step distribution {entry!r} has no skein.steps entry points",
                    Location(str(Path(root) / "skein.toml"), 1),
                    "Install the distribution or correct [use] steps.",
                )
            )
        for ep in selected:
            refused = interface_problem(top_package(ep.value))
            if refused is not None:
                errors.append(refused)
                continue
            try:
                with project_path(root):
                    module = importlib.import_module(ep.value)
                    classes.extend(collect_steps(module))
            except Exception as error:
                errors.append(
                    Problem(
                        "R002",
                        f"cannot import {ep.value}: {error}",
                        Location(ep.value, 1),
                        "Correct this module or install its dependencies.",
                    )
                )
    definitions = []
    for cls in dict.fromkeys(classes):
        try:
            definitions.append(cls.to_def())
        except Exception as error:
            errors.append(
                Problem(
                    "R004",
                    f"invalid step {cls.__name__}: {error}",
                    Location(str(path), 1),
                    "Correct the step's fields or signature.",
                )
            )
    if problems is None and errors:
        raise ValueError("; ".join(problem.message for problem in errors))
    return definitions
