"""Driver rules L020 to L026."""

from __future__ import annotations

import ast
import inspect
import sys
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import yaml

from skein.model.plan import Problem
from skein.model.settings import leaves
from skein.registry.package import LoadedDriver, Package, implementations, problem
from skein.sdk.driver import Driver
from skein.sdk.fakes import fake
from skein.testing.contract import contract_suite

ALLOWED_ROOTS = {"skein", "typing_extensions", "__future__"}


def _where(cls: type) -> tuple[str, int]:
    try:
        return inspect.getsourcefile(cls) or cls.__module__, inspect.getsourcelines(cls)[1]
    except (OSError, TypeError):
        return cls.__module__, 1


def _contract(driver: LoadedDriver) -> type[Driver]:
    return driver.cls.contract_class()


def _contracts(package: Package) -> dict[str, type[Driver]]:
    """The contract classes of this package by name, found through its drivers."""
    return {_contract(driver).__name__: _contract(driver) for driver in package.drivers}


def l020(package: Package) -> list[Problem]:
    """Every capability has a docstring and hints on every parameter and the return value."""
    found: list[Problem] = []
    for contract in _contracts(package).values():
        for name, method in contract.__dict__.items():
            if getattr(method, "_skein_capability", None) is None:
                continue
            file, line = _where(contract)
            signature = inspect.signature(method)
            lacking = [
                p.name
                for p in signature.parameters.values()
                if p.name != "self" and p.annotation is inspect.Parameter.empty
            ]
            if signature.return_annotation is inspect.Signature.empty:
                lacking.append("the return value")
            if not (inspect.getdoc(method) or "").strip():
                found.append(
                    problem(
                        "L020",
                        f"capability {contract.__name__}.{name} has no docstring",
                        file,
                        line,
                        "Say in one sentence what the capability does.",
                    )
                )
            if lacking:
                found.append(
                    problem(
                        "L020",
                        f"capability {contract.__name__}.{name} has no type hint for "
                        f"{', '.join(lacking)}",
                        file,
                        line,
                        "Hint every parameter and the return value.",
                    )
                )
    return found


def l021(package: Package) -> list[Problem]:
    """Every implementation overrides every capability of its contract."""
    found: list[Problem] = []
    for cls in implementations(package):
        contract = cls.contract_class()
        between = [k for k in cls.__mro__ if k is not contract and issubclass(k, contract)]
        for capability in cls.contract().capabilities:
            if not any(capability.name in k.__dict__ for k in between):
                file, line = _where(cls)
                found.append(
                    problem(
                        "L021",
                        f"{cls.__name__} does not override {capability.name} of "
                        f"{contract.__name__}",
                        file,
                        line,
                        "Implement every capability of the contract.",
                    )
                )
    return found


def l022(package: Package) -> list[Problem]:
    """Every Config field has a doc; secrets have no default."""
    found: list[Problem] = []
    for cls in implementations(package):
        file, line = _where(cls)
        for path, item in leaves(cls.settings()):
            name = ".".join(path)
            if not item.doc.strip():
                found.append(
                    problem(
                        "L022",
                        f"{cls.__name__}.Config.{name} has no doc",
                        file,
                        line,
                        'Write setting(..., doc="one sentence").',
                    )
                )
            if item.secret and item.default is not None:
                found.append(
                    problem(
                        "L022",
                        f"{cls.__name__}.Config.{name} is a secret with a default",
                        file,
                        line,
                        "A secret comes only from the environment: remove the default.",
                    )
                )
    return found


def fixture_path(package: Package, contract: type[Driver]) -> Path:
    return package.folder / "fixtures" / f"{contract.__name__.lower()}.yaml"


def l023(package: Package) -> list[Problem]:
    """fixtures/<contract>.yaml exists, loads as a fake script, names only its capabilities."""
    found: list[Problem] = []
    for contract in _contracts(package).values():
        path = fixture_path(package, contract)
        hint = f"Add {path.relative_to(package.folder)} with an answers mapping."
        if not path.is_file():
            found.append(problem("L023", f"{path.name} is missing", path, 1, hint))
            continue
        try:
            data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as error:
            found.append(problem("L023", f"{path.name} is not valid YAML: {error}", path, 1, hint))
            continue
        if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
            found.append(problem("L023", f"{path.name} has no answers mapping", path, 1, hint))
            continue
        known = {c.name for c in contract.contract().capabilities}
        unknown = sorted(set(data["answers"]) - known)
        if unknown:
            found.append(
                problem(
                    "L023",
                    f"{path.name} names {', '.join(unknown)}, not capabilities of "
                    f"{contract.__name__}",
                    path,
                    1,
                    f"Use only: {', '.join(sorted(known))}.",
                )
            )
    return found


def l024(package: Package) -> list[Problem]:
    """The contract suite passes for the fake built from the fixture."""
    found: list[Problem] = []
    for contract in _contracts(package).values():
        path = fixture_path(package, contract)
        if not path.is_file():
            continue  # L023 reports it
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
                continue  # L023 reports it
            suite = contract_suite(contract, lambda c=contract, p=path: fake(c, from_yaml=p))  # type: ignore[misc]
        except Exception as error:
            found.append(
                problem(
                    "L024",
                    f"the fake of {path.name} cannot be built: {error}",
                    path,
                    1,
                    "Correct the fixture.",
                )
            )
            continue
        for name in sorted(n for n in vars(suite) if n.startswith("test_")):
            try:
                getattr(suite(), name)()
            except Exception as error:
                found.append(
                    problem(
                        "L024",
                        f"the contract suite fails for {contract.__name__} ({name}): "
                        f"{type(error).__name__}: {error}",
                        path,
                        1,
                        "Make the fixture give a value of the declared type for every capability.",
                    )
                )
    return found


def _imports(path: Path) -> list[tuple[str, int, int]]:
    """Each import of a file: its top-level module name, its line and its relative level."""
    tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    found: list[tuple[str, int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [(a.name.split(".")[0], node.lineno, 0) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            found.append(((node.module or "").split(".")[0], node.lineno, node.level))
    return found


def _package_files(package: Package) -> list[Path]:
    root = package.src / (package.top or "")
    return sorted(root.rglob("*.py")) if root.is_dir() else []


def l025(package: Package) -> list[Problem]:
    """No module of the package imports another driver package."""
    others = {
        value.split(":", 1)[0].split(".", 1)[0]
        for ep in entry_points(group="skein.drivers")
        for value in [ep.value]
    } - {package.top or ""}
    found: list[Problem] = []
    for path in _package_files(package) if package.drivers else []:
        for name, line, level in _imports(path):
            if level == 0 and name in others:
                found.append(
                    problem(
                        "L025",
                        f"{path.name} imports the driver package {name}",
                        path,
                        line,
                        "A driver never calls another driver: let the step call both.",
                    )
                )
    return found


def l026(package: Package) -> list[Problem]:
    """The contract module imports only the standard library, skein and typing helpers."""
    found: list[Problem] = []
    for contract in _contracts(package).values():
        file = _where(contract)[0]
        if not file.endswith(".py"):
            continue
        for name, line, level in _imports(Path(file)):
            allowed = (
                name in sys.stdlib_module_names or name in ALLOWED_ROOTS or name == package.top
            )
            if level == 0 and name and not allowed:
                found.append(
                    problem(
                        "L026",
                        f"the contract module of {contract.__name__} imports {name}",
                        file,
                        line,
                        "A contract never needs a provider SDK: import it in the implementation.",
                    )
                )
    return found


def l027(package: Package) -> list[Problem]:
    """An implementation's features are a frozenset of text, all known to its contract."""
    found: list[Problem] = []
    for cls in implementations(package):
        contract = cls.contract_class()
        offered: object = cls.features
        known: frozenset[str] = contract.features
        file, line = _where(cls)
        if not isinstance(offered, frozenset) or not all(isinstance(f, str) for f in offered):
            found.append(
                problem(
                    "L027",
                    f"{cls.__name__}.features is not a frozenset of text",
                    file,
                    line,
                    'Write features = frozenset({"name", ...}).',
                )
            )
            continue
        unknown = sorted(offered - known)
        if unknown:
            found.append(
                problem(
                    "L027",
                    f"{cls.__name__} offers {', '.join(unknown)}, not features of "
                    f"{contract.__name__}",
                    file,
                    line,
                    f"List them in {contract.__name__}.features, or remove them.",
                )
            )
    return found


DRIVER_RULES = (l020, l021, l022, l023, l024, l025, l026, l027)


def check_drivers(package: Package) -> list[Problem]:
    return [item for rule in DRIVER_RULES for item in rule(package)]
