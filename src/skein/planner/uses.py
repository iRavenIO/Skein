"""What a project uses, from the plans of its flows (docs/11 · What a project uses)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from skein.env.settings import PROJECT, env_name
from skein.model.binding import Binding, Literal, Reference, Table, Template
from skein.model.definitions import DriverDef, StepDef
from skein.model.plan import BoundLine, Plan, every_line
from skein.model.settings import SettingDef, leaves
from skein.planner.plan import steps_of
from skein.planner.secrets import declared_secrets
from skein.registry import Registry

VERSION = 1
SETTING = "config."  # in a driver's table: a setting of the binding, not a parameter
NOT_SAID = "the driver does not say"
BY_STEP = "the step gives it to the driver"
NO_HOST = "the text has no host"
BUILT = {
    "input": "built from an input",
    "ref": "built from the result of a line",
    "each": "built from a row",
}
WHILE_RUNNING = "built while the flow runs"
_SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://")
_HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?|\[[0-9A-Fa-f:.]+\]")
_ENDS_HOST = "/?#"


@dataclass
class _Found:
    drivers: set[str] = field(default_factory=set)
    secrets: set[str] = field(default_factory=set)
    hosts: set[tuple[str, str, int]] = field(default_factory=set)
    settings: set[str] = field(default_factory=set)
    contracts: dict[str, set[str]] = field(default_factory=dict)
    unknown: set[tuple[str, str, str, int, str]] = field(default_factory=set)
    silent: dict[str, tuple[str, int]] = field(default_factory=dict)  # binding -> first place


def uses(
    plans: Mapping[str, Plan], registry: Registry, project: Sequence[SettingDef] = ()
) -> dict[str, Any]:
    """The document of `skein uses`: the drivers, secrets, hosts, settings and contracts of the
    flows, each list in a fixed order. `plans` has each flow under the name it is listed by;
    `project` is the schema of the project's settings. Nothing runs and nothing is guessed: what
    a flow builds while it runs is in `unknown`, with its place."""
    found = _Found()
    maps = {name: binding.env_map for name, binding in registry.config.drivers.items()}
    secret_paths = [path for path, setting in leaves(tuple(project)) if setting.secret]
    for flow in sorted(plans):
        built = plans[flow]
        steps = steps_of(built, registry)
        for bound in every_line(built.lines):
            step = steps.get(bound.step_id or "")
            found.secrets.update(declared_secrets(bound, step, registry.contracts, maps))
            for reference in _references(bound):
                _setting(found, reference, secret_paths)
            for driver, binding in bound.drivers.items():
                _driver(found, registry, flow, bound, step, driver, binding)
        for value in built.handler_given.values():
            for reference in _in(value):
                _setting(found, reference, secret_paths)
    for binding, (flow, line) in found.silent.items():
        found.unknown.add(("host", binding, flow, line, NOT_SAID))
    return {
        "v": VERSION,
        "flows": sorted(plans),
        "drivers": sorted(found.drivers),
        "secrets": sorted(found.secrets),
        "hosts": [
            {"host": host, "from": f"{flow}:{line}"} for host, flow, line in sorted(found.hosts)
        ],
        "settings": sorted(found.settings),
        "contracts": [
            {"name": name, "values": sorted(values)}
            for name, values in sorted(found.contracts.items())
        ],
        "unknown": [
            {"what": what, "of": of, "from": f"{flow}:{line}", "why": why}
            for what, of, flow, line, why in sorted(found.unknown)
        ],
    }


def _driver(
    found: _Found,
    registry: Registry,
    flow: str,
    bound: BoundLine,
    step: StepDef | None,
    driver: str,
    binding: str,
) -> None:
    """What one driver of a line adds."""
    line = bound.line.location.line
    found.drivers.add(binding)
    for path, setting in leaves(registry.settings.get(binding, ())):
        if setting.secret and binding not in registry.replaced:
            found.secrets.add(env_name(".".join([f"drivers.{binding}", *path])))
    contract = registry.contracts.get(binding)
    if contract is None or contract.hosts is None:
        first = found.silent.get(binding)
        if first is None or (flow, line) < first:
            found.silent[binding] = (flow, line)
    if contract is None:
        return
    values = found.contracts.setdefault(contract.name, set())
    called = _called(contract, step.drivers.get(driver, ()) if step else ())
    for name in contract.hosts or ():
        if name.startswith(SETTING):
            found.settings.add(f"drivers.{binding}.{name.removeprefix(SETTING)}")
        elif name in called:
            host, why = _host_of(found, bound.params.get(name))
            if host is not None:
                found.hosts.add((host, flow, line))
            elif why is not None:
                found.unknown.add(("host", binding, flow, line, why))
    for name in contract.values:
        if name in called:
            value, why = _value_of(found, bound.params.get(name))
            if value is not None:
                values.add(value)
            elif why is not None:
                found.unknown.add(("value", contract.name, flow, line, why))


def _called(contract: DriverDef, capabilities: Sequence[str]) -> set[str]:
    """The parameters of the capabilities that the step calls."""
    declared = (contract.capability(name) for name in capabilities)
    return {param for capability in declared if capability for param in capability.params}


def _host_of(found: _Found, value: Binding | None) -> tuple[str | None, str | None]:
    """The host that a bound parameter names, or why it is not known. Neither for a setting of
    the project: its name is listed instead."""
    if value is None:
        return None, BY_STEP
    if isinstance(value, Literal):
        host = _host(value.value) if isinstance(value.value, str) else None
        return host, None if host else NO_HOST
    if isinstance(value, Reference):
        return None, _from(found, value)
    if isinstance(value, Table):
        return None, WHILE_RUNNING
    text, rest = _start(value.parts)
    scheme = _SCHEME.match(text)
    after = text[scheme.end() :] if scheme else text
    if any(mark in after for mark in _ENDS_HOST) or not rest:
        host = _host(text)
        return host, None if host else NO_HOST
    first = rest[0]
    follows = rest[1] if len(rest) > 1 else ""
    whole = not after and (not isinstance(follows, str) or follows[:1] in (*_ENDS_HOST, ""))
    if isinstance(first, Reference) and first.namespace == PROJECT and whole:
        return None, _from(found, first)
    if isinstance(first, Reference):
        return None, BUILT.get(first.namespace, WHILE_RUNNING)
    return None, WHILE_RUNNING


def _value_of(found: _Found, value: Binding | None) -> tuple[str | None, str | None]:
    """The literal value of a bound parameter, or why it is not known."""
    if value is None:
        return None, BY_STEP
    if isinstance(value, Literal):
        text = value.value
        return (text if isinstance(text, str) else json.dumps(text, sort_keys=True)), None
    if isinstance(value, Reference):
        return None, _from(found, value)
    if isinstance(value, Table):
        return None, WHILE_RUNNING
    references = [part for part in value.parts if isinstance(part, Reference)]
    if not references:
        return "".join(str(part) for part in value.parts), None
    return None, BUILT.get(references[0].namespace, WHILE_RUNNING)


def _from(found: _Found, reference: Reference) -> str | None:
    """Why the value of a reference is not known; None for a setting, which is listed."""
    if reference.namespace == PROJECT:
        found.settings.add(".".join(reference.path))
        return None
    return BUILT.get(reference.namespace, WHILE_RUNNING)


def _start(parts: Sequence[str | Reference]) -> tuple[str, Sequence[str | Reference]]:
    """The text before the first reference, and the parts from that reference on."""
    for index, part in enumerate(parts):
        if isinstance(part, Reference):
            return "".join(str(item) for item in parts[:index]), parts[index:]
    return "".join(str(item) for item in parts), ()


def _host(text: str) -> str | None:
    """The host of an address or of a bare host name, in lower case and without a port."""
    text = text.strip()
    if _SCHEME.match(text):
        try:
            found = urlsplit(text).hostname
        except ValueError:
            return None
        return found.lower() if found and _HOST.fullmatch(_bracketed(found)) else None
    name = re.split(r"[/?#]", text, maxsplit=1)[0].rpartition("@")[2]
    name = name[: name.find("]") + 1] if name.startswith("[") else name.partition(":")[0]
    return name.lower() if _HOST.fullmatch(name) else None


def _bracketed(host: str) -> str:
    return f"[{host}]" if ":" in host else host


def _setting(found: _Found, reference: Reference, secret_paths: Sequence[tuple[str, ...]]) -> None:
    """A setting of the project that a line reads; a secret one also by its variable."""
    if reference.namespace != PROJECT or not reference.path:
        return
    read = tuple(reference.path)
    found.settings.add(".".join(read))
    for path in secret_paths:
        if path[: len(read)] == read or read[: len(path)] == path:
            found.secrets.add(env_name(".".join([PROJECT, *path])))


def _references(bound: BoundLine) -> Iterator[Reference]:
    others = (*bound.given.values(), bound.once, bound.scenario_once)
    for value in (*bound.params.values(), *others):
        yield from _in(value)


def _in(value: Any) -> Iterator[Reference]:
    if isinstance(value, Reference):
        yield value
    elif isinstance(value, Template):
        for part in value.parts:
            yield from _in(part)
    elif isinstance(value, Table):
        for row in value.rows:
            for cell in row:
                yield from _in(cell)
