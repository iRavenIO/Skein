"""Load a step or driver package from its folder: pyproject, entry points, classes."""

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
class Package:
    folder: Path
    pyproject: dict[str, Any]
    src: Path
    top: str | None
    module: ModuleType | None = None
    steps: list[LoadedStep] = field(default_factory=list)
    step_modules: dict[str, ModuleType] = field(default_factory=dict)
    drivers: list[LoadedDriver] = field(default_factory=list)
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


def _top_of(value: str) -> str:
    return value.split(":", 1)[0].split(".", 1)[0]


def load_package(folder: Path) -> Package:
    """Read `pyproject.toml`, put `src/` first on `sys.path` and load every entry point."""
    data = tomllib.loads((folder / "pyproject.toml").read_text(encoding="utf-8"))
    src = folder / "src" if (folder / "src").is_dir() else folder
    groups = data.get("project", {}).get("entry-points", {})
    entries = {group: dict(groups.get(group, {})) for group in (STEPS, DRIVERS)}
    values = [value for group in entries.values() for value in group.values()]
    wheel = data.get("tool", {}).get("hatch", {}).get("build", {}).get("targets", {})
    declared = wheel.get("wheel", {}).get("packages", [])
    top = _top_of(values[0]) if values else (Path(declared[0]).name if declared else None)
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
