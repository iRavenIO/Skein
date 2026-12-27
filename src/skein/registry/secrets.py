"""The secrets the lines of a plan read: of steps, of drivers and of the project (docs/17)."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from skein.model.binding import Reference, Table, Template
from skein.model.plan import BoundLine, Plan, Problem, every_line
from skein.registry import Registry
from skein.sdk.values import secrets_in

MISPLACED = "C008"


def _references(value: Any) -> Iterator[Reference]:
    if isinstance(value, Reference):
        yield value
    elif isinstance(value, Template):
        for part in value.parts:
            yield from _references(part)
    elif isinstance(value, Table):
        for row in value.rows:
            for cell in row:
                yield from _references(cell)


def config_value(config: Mapping[str, Any] | None, reference: Reference) -> Any:
    value: Any = config
    for part in reference.path:
        if not isinstance(value, Mapping) or part not in value:
            return None
        value = value[part]
    return value


def _config_references(bound: BoundLine) -> Iterator[Reference]:
    for binding in bound.params.values():
        for reference in _references(binding):
            if reference.namespace == "config":
                yield reference


def config_paths(bound: BoundLine) -> list[tuple[str, ...]]:
    """The places in `[config]` that a line reads."""
    return [tuple(reference.path) for reference in _config_references(bound)]


def secrets_of(bound: BoundLine, config: Mapping[str, Any] | None) -> list[str]:
    """The variables of the secret settings that a line reads."""
    found = [
        name
        for reference in _config_references(bound)
        for name in secrets_in(config_value(config, reference))
    ]
    return list(dict.fromkeys(found))


def check_secrets(lines: Iterable[BoundLine], config: Mapping[str, Any] | None) -> list[Problem]:
    """`C008`: a secret goes only to a step. Any other line would write it into the journal."""
    return [
        Problem(
            MISPLACED,
            f"{variable} is a secret setting; only a parameter of a step line can read it",
            bound.line.location,
            "Give it to the step that needs it.",
        )
        for bound in lines
        if bound.step_id is None
        for variable in secrets_of(bound, config)
    ]


def plan_secrets(plan: Plan, registry: Registry) -> list[str]:
    """Every secret variable a line of the plan reads, after a binding's env map."""
    found: list[str] = []
    steps = {step.id: step for step in registry.sources.all()}
    for line in every_line(plan.lines):
        step = steps.get(line.step_id or "")
        if step is not None:
            found += [d.split(":")[0] for d in step.env if d.endswith(":secret")]
        for binding_name in line.drivers.values():
            contract = registry.contracts.get(binding_name)
            binding = registry.config.drivers.get(binding_name)
            for declared in contract.env if contract else ():
                if declared.endswith(":secret"):
                    name = declared.split(":")[0]
                    found.append(binding.env_map.get(name, name) if binding else name)
    return list(dict.fromkeys(found))
