"""Load a package from its folder: pyproject, entry points, classes."""

from __future__ import annotations

import importlib
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any

from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import Location
from skein.model.plan import Problem
from skein.registry.discover import load_driver_contracts
from skein.sdk.driver import Driver
from skein.sdk.loading import collect_steps
from skein.sdk.step import Step

STEPS = "skein.steps"
DRIVERS = "skein.drivers"
# What a run is made of, beside steps and drivers. Each entry point names a class.
RUNTIME = ("skein.executors", "skein.stores", "skein.tracers", "skein.triggers")
GROUPS = (STEPS, DRIVERS, *RUNTIME)


def problem(code: str, message: str, file: Path | str, line: int, hint: str) -> Problem:
    return Problem(code, message, Location(str(file), line), hint)


@dataclass
class LoadedStep:
    entry: str
    module: ModuleType
    cls: type[Step]
    definition: StepDef


@dataclass
class LoadedDriver:
    entry: str
    cls: type[Driver]


@dataclass
class LoadedClass:
    """An entry point of one of the groups in `RUNTIME`."""

    group: str
    entry: str
    cls: type


@dataclass
class Package:
    folder: Path
    pyproject: dict[str, Any]
    src: Path
    top: str | None
    module: ModuleType | None = None
    steps: list[LoadedStep] = field(default_factory=list)
    step_modules: dict[str, ModuleType] = field(default_factory=dict)
    drivers: list[LoadedDriver] = field(default_factory=list)
    classes: list[LoadedClass] = field(default_factory=list)
    entries: dict[str, dict[str, str]] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)  # L003, found while loading

    @property
    def init_file(self) -> Path:
        return self.src / (self.top or "") / "__init__.py"

    @property
    def toml(self) -> Path:
        return self.folder / "pyproject.toml"

    @property
    def version(self) -> str:
        return str(self.pyproject.get("project", {}).get("version", ""))

    @property
    def library(self) -> bool:
        """`[tool.skein] library = true`: shared code for other packages, with no entry point."""
        return self.pyproject.get("tool", {}).get("skein", {}).get("library") is True


def _top_of(value: str) -> str:
    return value.split(":", 1)[0].split(".", 1)[0]


def _own_top(src: Path, names: list[str]) -> str | None:
    """The package's own top-level module. An entry point may name a class of another package:
    a driver that implements the contract of that one."""
    own = (n for n in names if (src / n).is_dir() or (src / f"{n}.py").is_file())
    return next(own, names[0] if names else None)


def load_package(folder: Path) -> Package:
    """Read `pyproject.toml`, put `src/` first on `sys.path` and load every entry point."""
    data = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    src = folder / "src" if (folder / "src").is_dir() else folder
    groups = data.get("project", {}).get("entry-points", {})
    entries = {group: dict(groups.get(group, {})) for group in GROUPS}
    values = [value for group in entries.values() for value in group.values()]
    wheel = data.get("tool", {}).get("hatch", {}).get("build", {}).get("targets", {})
    declared = wheel.get("wheel", {}).get("packages", [])
    top = _own_top(src, [*map(_top_of, values), *(Path(item).name for item in declared)])
    package = Package(folder, data, src, top, entries=entries)
    sys.path.insert(0, str(src))
    importlib.invalidate_caches()
    if top is not None:
        try:
            package.module = importlib.import_module(top)
        except Exception as error:
            package.problems.append(_cannot_load(package, top, error))
    for name, value in entries[STEPS].items():
        _load_step_entry(package, name, value)
    for name, value in entries[DRIVERS].items():
        _load_driver_entry(package, name, value)
    for group in RUNTIME:
        for name, value in entries[group].items():
            _load_class_entry(package, group, name, value)
    return package


def _cannot_load(package: Package, what: str, error: Exception) -> Problem:
    return problem(
        "L003",
        f"cannot load {what}: {type(error).__name__}: {error}",
        package.toml,
        1,
        "Correct the entry point in pyproject.toml, or the module it names.",
    )


def _load_step_entry(package: Package, name: str, value: str) -> None:
    try:
        module = importlib.import_module(value)
        package.step_modules[name] = module
        for cls in collect_steps(module):
            package.steps.append(LoadedStep(name, module, cls, cls.to_def()))
    except Exception as error:
        package.problems.append(_cannot_load(package, f"the {STEPS} entry point {name!r}", error))


def _load_driver_entry(package: Package, name: str, value: str) -> None:
    try:
        module_name, _, attribute = value.partition(":")
        found = getattr(importlib.import_module(module_name), attribute)
        if not isinstance(found, type) or not issubclass(found, Driver):
            raise TypeError(f"{value} is not a Driver class")
        found.contract()
        package.drivers.append(LoadedDriver(name, found))
    except Exception as error:
        package.problems.append(_cannot_load(package, f"the {DRIVERS} entry point {name!r}", error))


def _load_class_entry(package: Package, group: str, name: str, value: str) -> None:
    try:
        module_name, _, attribute = value.partition(":")
        module = importlib.import_module(module_name)
        found = getattr(module, attribute) if attribute else None
        if not isinstance(found, type):
            raise TypeError(f"{value} is not a class")
        package.classes.append(LoadedClass(group, name, found))
    except Exception as error:
        package.problems.append(_cannot_load(package, f"the {group} entry point {name!r}", error))


def implementations(package: Package) -> list[type[Driver]]:
    """Driver classes the package exports or registers that are not contracts."""
    seen: dict[type[Driver], None] = {}
    modules = [package.module, *(sys.modules.get(d.cls.__module__) for d in package.drivers)]
    for module in modules:
        for value in vars(module).values() if module else []:
            ours = isinstance(value, type) and value.__module__.split(".")[0] == package.top
            if ours and issubclass(value, Driver) and value is not Driver:
                seen[value] = None
    found = [cls for cls in seen if _is_implementation(cls)]
    found += [d.cls for d in package.drivers if _is_implementation(d.cls) and d.cls not in found]
    return found


def _is_implementation(cls: type[Driver]) -> bool:
    try:
        return cls.contract_class() is not cls
    except TypeError:
        return False


def contracts_of(package: Package) -> dict[str, DriverDef]:
    """The contracts this package registers, and those of installed packages."""
    found: dict[str, DriverDef] = dict(load_driver_contracts())
    for driver in package.drivers:
        found[driver.entry] = driver.cls.contract()
    return found
