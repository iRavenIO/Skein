"""The JSON schemas a step declares, checked against the bound driver before a run
(docs/05 · Schemas)."""

from __future__ import annotations

import ast
from collections.abc import Iterable
from pathlib import Path

from skein.model.definitions import StepDef
from skein.model.feature import Location
from skein.model.plan import BoundLine, Problem
from skein.registry import Registry
from skein.sdk.driver import Driver, DriverError
from skein.sdk.loading import load_symbol

REFUSED = "P039"
UNDECLARED = "R010"
CAPABILITY = "structured"


def schema_problems(
    lines: Iterable[BoundLine], steps: dict[str, StepDef], registry: Registry
) -> list[Problem]:
    """`P039`: the schemas that the driver of a line would refuse at the first call."""
    problems = []
    for bound in lines:
        step = steps.get(bound.step_id or "")
        if step is None or not step.schemas:
            continue
        for role, wanted in step.drivers.items():
            binding = bound.drivers.get(role, role)
            if CAPABILITY not in wanted or binding not in registry.contracts:
                continue
            for name, schema in step.schemas.items():
                refused = _refused(registry, binding, name, schema)
                if refused:
                    problems.append(
                        Problem(
                            REFUSED,
                            f"step {step.name!r}: the driver {binding!r} refuses the schema "
                            f"{name!r}: {refused}",
                            bound.line.location,
                            "Correct the schema in `schemas` of the step, or bind another driver.",
                        )
                    )
    return problems


def _refused(registry: Registry, binding: str, name: str, schema: object) -> str:
    """Why `precheck` of the bound class refuses the schema, or an empty text. The class is
    the one the binding names, also behind a fake: it has the provider's own limits. It gets
    no settings and `__init__` does not run."""
    config = registry.config.drivers[binding]
    named = config.contract if config.use.startswith("fake:") else config.use
    try:
        cls = registry.objects.get(binding) or load_symbol(named or "", registry.root)
        assert isinstance(cls, type) and issubclass(cls, Driver)
        object.__new__(cls).precheck(CAPABILITY, {"schema": schema, "name": name})
    except DriverError as error:
        return str(error)
    except Exception as error:
        return f"its precheck failed with {type(error).__name__}: {error}"
    return ""


def undeclared_schemas(steps: Iterable[StepDef]) -> list[Problem]:
    """`R010`: the steps whose source calls `structured` and that declare no `schemas`."""
    problems = []
    trees: dict[str, ast.Module | None] = {}
    for step in sorted(steps, key=lambda step: step.id):
        if step.schemas or not step.source_file:
            continue
        if step.source_file not in trees:
            trees[step.source_file] = _tree(Path(step.source_file))
        tree = trees[step.source_file]
        line = _call(tree, step.id.partition(":")[2]) if tree is not None else None
        if line is not None:
            problems.append(
                Problem(
                    UNDECLARED,
                    f"step {step.name!r} calls {CAPABILITY!r} and declares no schemas; a schema "
                    "the driver refuses is found only when the step runs",
                    Location(step.source_file, line),
                    'Declare it: schemas = {"<name>": SCHEMA}.',
                )
            )
    return problems


def _tree(file: Path) -> ast.Module | None:
    try:
        return ast.parse(file.read_bytes())
    except (OSError, SyntaxError, ValueError):
        return None


def _call(tree: ast.Module, qualname: str) -> int | None:
    """The line of the first call of `structured` in the class or function, or None."""
    body: ast.AST = tree
    for part in qualname.split("."):
        named = (
            node
            for node in ast.iter_child_nodes(body)
            if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
            and node.name == part
        )
        found = next(named, None)
        if found is None:
            return None
        body = found
    calls = [
        node.lineno
        for node in ast.walk(body)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == CAPABILITY
    ]
    return min(calls, default=None)
