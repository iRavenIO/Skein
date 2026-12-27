"""Driver rules L020 to L028."""

from __future__ import annotations

import ast
import inspect
import sys
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

import yaml

from skein.model.plan import Problem
from skein.model.settings import CALL_SETTINGS, leaves
from skein.registry.package import LoadedDriver, Package, implementations, problem
from skein.sdk.driver import Driver
from skein.sdk.fakes import fake
from skein.testing.contract import contract_suite

ALLOWED_ROOTS = {"skein", "typing_extensions", "__future__"}


_places: dict[type, tuple[str, int]] = {}


def _where(cls: type) -> tuple[str, int]:
    """The file and line of a class. Python parses the whole module to find it, so each class is
    looked up once, not once per capability."""
    if cls not in _places:
        try:
            place = inspect.getsourcefile(cls) or cls.__module__, inspect.getsourcelines(cls)[1]
        except (OSError, TypeError):
            place = cls.__module__, 1
        _places[cls] = place
    return _places[cls]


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
    """Every Config field has a doc; a secret has no default other than None."""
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


def _script(path: Path, contract: type[Driver]) -> tuple[dict[str, Any], str]:
    """The data of a fixture, or what is wrong with it."""
    try:
        data: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (yaml.YAMLError, UnicodeError) as error:
        return {}, f"{path.name} is not valid YAML: {error}"
    if not isinstance(data, dict) or not isinstance(data.get("answers"), dict):
        return {}, f"{path.name} has no answers mapping"
    known = {c.name for c in contract.contract().capabilities}
    unknown = sorted(str(name) for name in set(data["answers"]) - known)
    if unknown:
        names = ", ".join(unknown)
        return {}, f"{path.name} names {names}, not capabilities of {contract.__name__}"
    return data, ""


def l023(package: Package) -> list[Problem]:
    """fixtures/<contract>.yaml exists, loads as a fake script, names only its capabilities."""
    found: list[Problem] = []
    for contract in _contracts(package).values():
        path = fixture_path(package, contract)
        hint = f"Add {path.relative_to(package.folder)} with an answers mapping."
        if not path.is_file():
            found.append(problem("L023", f"{path.name} is missing", path, 1, hint))
            continue
        data, wrong = _script(path, contract)
        if wrong:
            if "not capabilities of" in wrong:
                known = sorted(c.name for c in contract.contract().capabilities)
                hint = f"Use only: {', '.join(known)}."
            found.append(problem("L023", wrong, path, 1, hint))
    return found


def l024(package: Package) -> list[Problem]:
    """The contract suite passes for the fake built from the fixture."""
    found: list[Problem] = []
    for contract in _contracts(package).values():
        path = fixture_path(package, contract)
        if not path.is_file():
            continue  # L023 reports it
        try:
            data, wrong = _script(path, contract)
            if wrong:
                continue  # L023 reports it
            samples = data.get("samples")
            # One fake for all tests: each test calls its own capability once, so every
            # `$sequence` gives its first answer.
            driver = fake(contract, data["answers"])
            suite = contract_suite(contract, lambda d=driver: d, samples=samples)  # type: ignore[misc]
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
                        "Make the fixture give a value of the declared type for every capability, "
                        "and under `samples` the parameters the contract's precheck needs.",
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


def _top(cls: type) -> str:
    return cls.__module__.split(".")[0]


def l025(package: Package) -> list[Problem]:
    """No module of the package imports another driver package, except one whose contract it
    implements."""
    others = {
        value.split(":", 1)[0].split(".", 1)[0]
        for ep in entry_points(group="skein.drivers")
        for value in [ep.value]
    } - {package.top or "", *(_top(contract) for contract in _contracts(package).values())}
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
                name in sys.stdlib_module_names or name in ALLOWED_ROOTS or name == _top(contract)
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


def l028(package: Package) -> list[Problem]:
    """No Config declares a setting every binding already has."""
    taken = {item.name for item in CALL_SETTINGS}
    found: list[Problem] = []
    for cls in implementations(package):
        file, line = _where(cls)
        for item in cls.settings():
            if item.name in taken:
                found.append(
                    problem(
                        "L028",
                        f"{cls.__name__}.Config declares {item.name}, a setting every binding has",
                        file,
                        line,
                        "Remove it: the core reads it and retries the calls (docs/08).",
                    )
                )
    return found


DRIVER_RULES = (l020, l021, l022, l023, l024, l025, l026, l027, l028)


def check_drivers(package: Package) -> list[Problem]:
    return [item for rule in DRIVER_RULES for item in rule(package)]
