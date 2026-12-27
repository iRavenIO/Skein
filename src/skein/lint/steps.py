"""Step rules L010 to L016."""

from __future__ import annotations

import inspect
import re
from collections.abc import Mapping

from skein.model.definitions import DriverDef
from skein.model.plan import Problem
from skein.registry.package import LoadedStep, Package, contracts_of, problem
from skein.sdk.patterns import compile_pattern
from skein.sdk.using import contracts_for, drivers_in
from skein.worker.values import matches_type

# docs/05 · Output types. An output declared with `object` has the type `any`.
OUTPUT_TYPES = {"str", "int", "float", "bool", "list", "dict", "File", "Folder", "Rows", "any"}
KEYWORDS = ("START", "GIVEN", "WHEN", "THEN", "WAIT", "WATCH", "OTHERWISE")


def where(item: LoadedStep) -> tuple[str, int]:
    """The file and line of a step class."""
    try:
        return inspect.getsourcefile(item.cls) or item.module.__name__, inspect.getsourcelines(
            item.cls
        )[1]
    except (OSError, TypeError):
        return getattr(item.module, "__file__", None) or item.module.__name__, 1


def _problem(item: LoadedStep, code: str, message: str, hint: str) -> Problem:
    file, line = where(item)
    return problem(code, f"step {item.definition.name}: {message}", file, line, hint)


def l010(package: Package) -> list[Problem]:
    """One step per module."""
    found: list[Problem] = []
    for name, module in package.step_modules.items():
        defined = [item for item in package.steps if item.module is module]
        if len(defined) != 1:
            found.append(
                problem(
                    "L010",
                    f"the module of entry point {name!r} defines {len(defined)} steps, not one",
                    module.__file__ or name,
                    1,
                    "Put each step in its own module and register each module.",
                )
            )
    return found


def l011(item: LoadedStep) -> list[Problem]:
    """A description, a description for every parameter, and at least one example."""
    step, found = item.definition, []
    if not step.description.strip():
        found.append(_problem(item, "L011", "has no description", "Give the step a docstring."))
    missing = [p.name for p in step.params if not p.description.strip()]
    if missing:
        found.append(
            _problem(
                item,
                "L011",
                f"has no description for {', '.join(missing)}",
                "Describe every parameter in params={...}.",
            )
        )
    if not step.examples:
        found.append(
            _problem(item, "L011", "has no example", "Add examples=[...] with one flow line.")
        )
    return found


def l012(item: LoadedStep) -> list[Problem]:
    """Every example line parses and matches the step's own pattern."""
    step, found = item.definition, []
    pattern = compile_pattern(step.pattern)
    for example in step.examples:
        keyword, _, text = example.strip().partition(" ")
        if keyword not in KEYWORDS or keyword != step.keyword.upper():
            found.append(
                _problem(
                    item,
                    "L012",
                    f"the example {example!r} does not start with {step.keyword.upper()}",
                    f"Start each example with {step.keyword.upper()}, in capitals (S069).",
                )
            )
        elif pattern.match(text.strip()) is None:
            found.append(
                _problem(
                    item,
                    "L012",
                    f"the example {example!r} does not match the pattern {step.pattern!r}",
                    "Write an example the step's own pattern accepts.",
                )
            )
    return found


def _valid_output(name: str) -> bool:
    if name in OUTPUT_TYPES:
        return True
    inner = re.fullmatch(r"list\[(.+)\]", name)
    return inner is not None and _valid_output(inner.group(1))


def l013(item: LoadedStep) -> list[Problem]:
    """Every output has a type from docs/05 · Output types."""
    return [
        _problem(
            item,
            "L013",
            f"output {name} has the type {kind!r}",
            "Use str, int, float, bool, list[...], dict, File, list[File], Folder, Rows, or "
            "object for any JSON value.",
        )
        for name, kind in item.definition.outputs.items()
        if not _valid_output(kind)
    ]


def l014(item: LoadedStep, contracts: Mapping[str, DriverDef]) -> list[Problem]:
    """A step with outputs that a dry run would skip has complete, typed dry_outputs."""
    step = item.definition
    if not step.outputs or step.keyword == "Watch":
        return []
    changing = step.keyword == "Wait"
    for driver, names in step.drivers.items():
        for contract in contracts_for(step, driver, contracts):
            declared = [contract.capability(name) for name in names]
            if any(c is not None and not c.read_only for c in declared):
                changing = True  # an unknown driver or capability is L015's to report
    if not changing:
        return []
    given = step.dry_outputs
    wrong = (
        list(step.outputs)
        if given is None
        else [
            n
            for n, kind in step.outputs.items()
            if n not in given or not matches_type(given[n], kind)
        ]
    )
    if not wrong:
        return []
    return [
        _problem(
            item,
            "L014",
            f"a dry run skips it, but dry_outputs do not give {', '.join(wrong)} "
            "with the declared type",
            "Declare dry_outputs with a value of the right type for every output.",
        )
    ]


def l015(item: LoadedStep, contracts: Mapping[str, DriverDef]) -> list[Problem]:
    """Every declared driver is a registered contract and every capability exists there."""
    found: list[Problem] = []
    for driver, names in item.definition.drivers.items():
        contract = contracts.get(driver)
        if contract is None and contracts_for(item.definition, driver, contracts):
            continue  # a WITH line gives it a binding
        if contract is None and driver in drivers_in(item.definition.using):
            found.append(
                _problem(
                    item,
                    "L015",
                    f"names the driver {driver!r} in `using`, and no installed contract has all "
                    f"of its capabilities: {', '.join(names)}",
                    "Use capabilities of one contract.",
                )
            )
            continue
        if contract is None:
            found.append(
                _problem(
                    item,
                    "L015",
                    f"declares the driver {driver!r}, which no installed package or this "
                    "package registers",
                    'Register the contract under "skein.drivers", or install its package.',
                )
            )
            continue
        for name in names:
            if contract.capability(name) is None:
                found.append(
                    _problem(
                        item,
                        "L015",
                        f"lists the capability {name!r}, which driver {driver!r} does not have",
                        "Use a capability of the contract.",
                    )
                )
    return found


def l016(item: LoadedStep, package: Package) -> list[Problem]:
    """A file under tests/ whose name contains the step's name."""
    name = item.definition.name.lower()
    tests = package.folder / "tests"
    files = [f for f in tests.rglob("*") if f.is_file()] if tests.is_dir() else []
    if any(name in f.name.lower() for f in files):
        return []
    return [
        _problem(
            item,
            "L016",
            f"has no test file: nothing under tests/ has {name!r} in its name",
            f"Add tests/test_{name}.py.",
        )
    ]


def check_steps(package: Package) -> list[Problem]:
    found = l010(package)
    contracts = contracts_of(package) if package.steps else {}
    for item in package.steps:
        found += l011(item) + l012(item) + l013(item)
        found += l014(item, contracts) + l015(item, contracts) + l016(item, package)
    return found
