"""Import the step files of a folder."""

from __future__ import annotations

import ast
import hashlib
import importlib
import importlib.util
import os
import sys
import traceback
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

from skein.model.feature import Location
from skein.model.plan import Problem
from skein.sdk.compiling import SourceLoader, drop_changed, from_source
from skein.sdk.step import Step

_PROJECT_ROOTS: set[Path] = set()


def _places(module: ModuleType) -> list[str]:
    """Where a module comes from: its file, or the folders of a package without `__init__.py`."""
    origin = getattr(module, "__file__", None)
    return [os.path.abspath(p) for p in ([origin] if origin else getattr(module, "__path__", []))]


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
    stale = []
    for name, module in list(sys.modules.items()):
        if name.split(".")[0] in local_names:
            places = _places(module)
            if any(p.startswith(earlier) and not p.startswith(current) for p in places):
                stale.append(name)
    for name in stale:  # after the loop: a folder without __init__.py asks its parent
        sys.modules.pop(name, None)
    _PROJECT_ROOTS.add(directory)
    from_source(directory)
    drop_changed(directory, keep=PROJECT_MODULE)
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


def project_module(file: Path, root: str | Path | None = None, known_as: str | None = None) -> str:
    """The private module name a step file of a project folder is loaded as: the same file
    gives the same name in the planner and in the worker. In a copy of a project, `known_as` is
    the folder of the first one, which gives the names."""
    path = file.resolve()
    if known_as is not None and root is not None and path.is_relative_to(Path(root).resolve()):
        path = Path(known_as) / path.relative_to(Path(root).resolve())
    return PROJECT_MODULE + hashlib.sha256(str(path).encode()).hexdigest()


def project_step_files(folder: Path, root: Path, known_as: str | None = None) -> dict[str, str]:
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
            found[project_module(file, root, known_as)] = shown
    return found


def load_file(file: Path, root: str | Path) -> tuple[list[type[Step]], list[Problem]]:
    """The steps of one step file. The planner loads every file of a folder; a worker loads
    only the file of its job's step."""
    with project_path(root):
        return _load(file, project_module(file))


def load_folder(
    folder: str | Path, root: str | Path, known_as: str | None = None
) -> tuple[list[type[Step]], list[Problem]]:
    steps: list[type[Step]] = []
    problems: list[Problem] = []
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
            found, wrong = _load(file, project_module(file, root, known_as))
            steps += found
            problems += wrong
    return steps, problems


def _load(file: Path, name: str) -> tuple[list[type[Step]], list[Problem]]:
    """Import one step file as the module `name`, with the project root on `sys.path`."""
    try:
        spec = importlib.util.spec_from_file_location(
            name, file, loader=SourceLoader(name, str(file))
        )
        if spec is None or spec.loader is None:
            raise ImportError("cannot create a module specification")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
        return collect_steps(module), []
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
        return [], [
            Problem(
                "R002",
                f"cannot import step file: {error}",
                Location(str(file), int(line or 1)),
                "Correct this step module and its imports.",
            )
        ]


def shared_step_files(folders: Sequence[Path], root: Path) -> list[Problem]:
    """`R009`: the step files that import another step file. It is then loaded twice, under
    its own name and as a step file. The files are read, not imported."""
    files = [
        file
        for folder in folders
        if folder.is_dir()
        for file in sorted(folder.glob("*.py"))
        if not file.name.startswith("_") and file.is_relative_to(root)
    ]
    modules = {".".join(file.relative_to(root).with_suffix("").parts): file for file in files}
    problems = []
    for file in files:
        try:
            tree = ast.parse(file.read_bytes())
        except (OSError, SyntaxError, ValueError):
            continue  # loading the file reports it
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
            for name in names:
                other = modules.get(name)
                if other is None or other == file:
                    continue
                shown, shared = (x.relative_to(root).as_posix() for x in (file, other))
                assert isinstance(node, ast.Import | ast.ImportFrom)
                problems.append(
                    Problem(
                        "R009",
                        f"{shown} imports the step file {shared}; it is then loaded twice",
                        Location(str(file), node.lineno),
                        f"Put shared code in {other.parent.relative_to(root).as_posix()}"
                        "/_<name>.py.",
                    )
                )
    return problems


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
