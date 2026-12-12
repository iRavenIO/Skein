"""Import the step files of a folder."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
import os
import sys
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

from skein.model.feature import Location
from skein.model.plan import Problem
from skein.sdk.step import Step

_PROJECT_ROOTS: set[Path] = set()


@contextmanager
def project_path(root: str | Path) -> Iterator[None]:
    directory = Path(root).resolve()
    path = str(directory)
    local_names = {file.stem for file in directory.glob("*.py")} | {
        file.name for file in directory.iterdir() if file.is_dir()
    }
    # Plain string checks: this runs for every step source of every project, over every
    # loaded module, so it must stay cheap however many projects were loaded before.
    current = str(directory) + os.sep
    earlier = tuple(str(previous) + os.sep for previous in _PROJECT_ROOTS)
    for name, module in list(sys.modules.items()):
        origin = getattr(module, "__file__", None)
        if name.split(".")[0] in local_names and origin:
            file = os.path.abspath(origin)
            if not file.startswith(current) and file.startswith(earlier):
                sys.modules.pop(name, None)
    _PROJECT_ROOTS.add(directory)
    sys.path.insert(0, path)
    try:
        yield
    finally:
        sys.path.remove(path)


def collect_steps(module: ModuleType) -> list[type[Step]]:
    return [
        value
        for value in vars(module).values()
        if isinstance(value, type)
        and issubclass(value, Step)
        and value is not Step
        and value.__module__ == module.__name__
        and value.pattern
    ]


PROJECT_MODULE = "_skein_project_"


def project_module(file: Path) -> str:
    """The private module name a step file of a project folder is loaded as: the same file
    gives the same name in the planner and in the worker."""
    return PROJECT_MODULE + hashlib.sha256(str(file.resolve()).encode()).hexdigest()


def project_step_files(folder: Path, root: Path) -> dict[str, str]:
    """module name -> the file's path relative to `root`, for every step file of `folder`."""
    if not folder.is_dir():
        return {}
    found = {}
    for file in sorted(folder.glob("*.py")):
        if not file.name.startswith("_"):
            try:
                shown = file.resolve().relative_to(root.resolve()).as_posix()
            except ValueError:
                shown = str(file)
            found[project_module(file)] = shown
    return found


def load_folder(folder: str | Path, root: str | Path) -> tuple[list[type[Step]], list[Problem]]:
    steps: list[type[Step]] = []
    problems = []
    path = Path(folder)
    if not path.is_dir():
        return [], [
            Problem(
                "R001",
                f"step folder does not exist: {path}",
                Location(str(path), 1),
                "Create the folder or correct [use] steps.",
            )
        ]
    with project_path(root):
        for file in sorted(path.glob("*.py")):
            if file.name.startswith("_"):
                continue
            name = project_module(file)
            try:
                spec = importlib.util.spec_from_file_location(name, file)
                if spec is None or spec.loader is None:
                    raise ImportError("cannot create a module specification")
                module = importlib.util.module_from_spec(spec)
                sys.modules[name] = module
                spec.loader.exec_module(module)
                steps.extend(collect_steps(module))
            except Exception as error:
                sys.modules.pop(name, None)
                line = getattr(error, "lineno", None) or next(
                    (
                        frame.lineno
                        for frame in reversed(traceback.extract_tb(error.__traceback__))
                        if Path(frame.filename).resolve() == file.resolve()
                    ),
                    1,
                )
                problems.append(
                    Problem(
                        "R002",
                        f"cannot import step file: {error}",
                        Location(str(file), int(line or 1)),
                        "Correct this step module and its imports.",
                    )
                )
    return steps, problems


def load_symbol(identifier: str, root: str | Path) -> object:
    module_name, separator, name = identifier.partition(":")
    if not separator or not module_name or not name:
        raise ValueError("use module:Name")
    with project_path(root):
        module = sys.modules.get(module_name) or importlib.import_module(module_name)
        value: object = module
        for part in name.split("."):
            value = getattr(value, part)
        return value
