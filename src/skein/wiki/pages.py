"""The Markdown pages of a package: one per driver contract and per step (docs/18)."""

from __future__ import annotations

import inspect
import json
from collections.abc import Mapping
from typing import Any

from skein.model.definitions import CapabilityDef, DriverDef, StepDef
from skein.model.interface import INTERFACE
from skein.model.settings import SettingDef, leaves
from skein.registry.package import LoadedDriver, Package, implementations
from skein.sdk.step import File
from skein.sdk.values import Rows


def _plain(value: Any) -> Any:
    """A `File` in `dry_outputs` is shown as its path."""
    if isinstance(value, File):
        return {"$file": str(value.path)}
    if isinstance(value, Rows):
        return {"$rows": value.source, "count": value.count}
    raise TypeError(f"cannot show {type(value).__name__}")


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ") if str(text) else " "


def _table(header: list[str], rows: list[list[object]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return lines


def _first_line(text: str) -> str:
    return text.strip().splitlines()[0].strip() if text.strip() else ""


def env_variable(entry: str, path: tuple[str, ...]) -> str:
    """`files`, `root` -> `SKEIN_DRIVERS__FILES__ROOT`."""
    address = ".".join(("drivers", entry, *path))
    return "SKEIN_" + address.upper().replace(".", "__").replace("-", "_")


def _flags(capability: CapabilityDef) -> str:
    if capability.read_only:
        return "read-only"
    return "idempotent" if capability.idempotent else "neither"


def _signature(contract: type, name: str) -> str:
    signature = inspect.signature(getattr(contract, name))
    parameters = list(signature.parameters.values())[1:]  # without self
    return f"{name}{signature.replace(parameters=parameters)}"


def _default(item: SettingDef) -> str:
    if item.required:
        return "required"
    return json.dumps(item.default)


def _settings_table(entry: str, defs: tuple[SettingDef, ...]) -> list[str]:
    rows: list[list[object]] = []
    for path, item in leaves(defs):
        dotted = ".".join(path)
        rows.append(
            [
                f"`{dotted}`",
                item.type,
                _default(item),
                "yes" if item.secret else "no",
                item.doc,
                "none: environment only" if item.secret else f"`{dotted}`",
                f"`{env_variable(entry, path)}`",
            ]
        )
    header = ["Setting", "Type", "Default", "Secret", "Doc", "YAML key", "Environment variable"]
    return [*_table(header, rows)]


def _extra_for(package: Package, cls: type) -> str:
    """The install extra that belongs to an implementation: the extra named like its module."""
    module = cls.__module__.rsplit(".", 1)[-1]
    extras = package.pyproject.get("project", {}).get("optional-dependencies", {})
    name = str(package.pyproject.get("project", {}).get("name", package.top))
    if module in extras:
        return f'`pip install "{name}[{module}]"`'
    return f"`pip install {name}`"


def _names(features: frozenset[str]) -> str:
    return ", ".join(f"`{name}`" for name in sorted(features))


def driver_page(package: Package, driver: LoadedDriver) -> str:
    contract = driver.cls.contract_class()
    definition = driver.cls.contract()
    lines = [f"# Driver `{driver.entry}`", ""]
    lines += [inspect.getdoc(contract) or "No description.", ""]
    lines += [f"Package `{package.pyproject['project']['name']}` · interface {INTERFACE}", ""]
    lines += ["## Capabilities", ""]
    for capability in definition.capabilities:
        method = getattr(contract, capability.name)
        safe = "yes" if capability.safe else "no"
        lines += [f"### `{_signature(contract, capability.name)}`", ""]
        lines += [inspect.getdoc(method) or "No description.", ""]
        lines += [f"- Flags: {_flags(capability)}", f"- A step that uses it is safe: {safe}", ""]
    lines += ["## Implementations", ""]
    known: frozenset[str] = contract.features
    if known:
        lines += [f"Features this contract knows: {_names(known)}", ""]
    found = [cls for cls in implementations(package) if cls.contract_class() is contract]
    for cls in sorted(found, key=lambda c: c.__qualname__):
        lines += [f"### `{cls.__qualname__}`", ""]
        lines += [inspect.getdoc(cls) or "No description.", ""]
        lines += [
            "```toml",
            f"[drivers.{driver.entry}]",
            f'use = "{cls.__module__}:{cls.__qualname__}"',
        ]
        lines += ["```", "", f"Install: {_extra_for(package, cls)}", ""]
        if known:
            offered: frozenset[str] = cls.features
            lines += [f"Features: {_names(offered) if offered else 'none'}", ""]
        defs = cls.settings()
        if defs:
            lines += [*_settings_table(driver.entry, defs), ""]
        else:
            lines += ["No settings.", ""]
    if not found:
        lines += ["None in this package.", ""]
    fixture = package.folder / "fixtures" / f"{contract.__name__.lower()}.yaml"
    if fixture.is_file():
        text = fixture.read_text(encoding="utf-8").rstrip("\n")
        lines += ["## Example fake script", "", "```yaml", text, "```", ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def _safe(step: StepDef, contracts: Mapping[str, DriverDef]) -> bool:
    return all(
        name in contracts
        and (cap := contracts[name].capability(capability)) is not None
        and cap.safe
        for name, capabilities in step.drivers.items()
        for capability in capabilities
    )


def _retry(step: StepDef) -> str:
    retry = step.retry
    if retry is None:
        return "the default for the step's safety"
    return (
        f"{retry.attempts} attempts, {retry.delay_s:g} s, ×{retry.backoff:g}, "
        f"at most {retry.max_delay_s:g} s, on {', '.join(retry.retry_on)}"
    )


def step_page(package: Package, step: StepDef, contracts: Mapping[str, DriverDef]) -> str:
    lines = [f"# Step `{step.name}`", ""]
    lines += [f"`{step.keyword.upper()} {step.pattern}`", ""]
    lines += [step.description.strip() or "No description.", ""]
    lines += ["## Parameters", ""]
    if step.params:
        ruled = bool(step.rules)
        lines += _table(
            ["Name", "Type", "Description", *(["Rules"] if ruled else [])],
            [
                [
                    f"`{p.name}`",
                    p.type,
                    p.description,
                    *([step.rules.get(p.name, "")] if ruled else []),
                ]
                for p in step.params
            ],
        )
    else:
        lines.append("None.")
    lines += ["", "## Outputs", ""]
    if step.outputs:
        ruled = bool(step.output_rules)
        lines += _table(
            ["Name", "Type", *(["Rules"] if ruled else [])],
            [
                [f"`{n}`", t, *([step.output_rules.get(n, "")] if ruled else [])]
                for n, t in step.outputs.items()
            ],
        )
    else:
        lines.append("None.")
    lines += ["", "## Codes", ""]
    if step.codes:
        lines += _table(["Code", "Name"], [[str(c), n] for c, n in sorted(step.codes.items())])
    else:
        lines.append("None besides 0 (ok) and 1 (failed).")
    lines += ["", "## Drivers", ""]
    if step.drivers:
        lines += [
            f"- `{n}`: {', '.join(f'`{c}`' for c in caps)}" for n, caps in step.drivers.items()
        ]
    else:
        lines.append("None.")
    lines += ["", f"Safe: {'yes' if _safe(step, contracts) else 'no'}", ""]
    if step.table:
        lines += ["Takes a data table: yes", ""]
    lines += [f"Retry: {_retry(step)}", ""]
    timeout = "none" if step.timeout_s is None else f"{step.timeout_s:g} s"
    lines += [f"Timeout: {timeout}", "", "## Dry outputs", ""]
    if step.dry_outputs is None:
        lines.append("None.")
    else:
        lines += ["```json", json.dumps(step.dry_outputs, sort_keys=True, default=_plain), "```"]
    lines += ["", "## Examples", ""]
    if step.examples:
        lines += ["```gherkin", *step.examples, "```"]
    else:
        lines += ["```gherkin", f"{step.keyword.upper()} {step.pattern}", "```"]
    lines += ["", f"Package `{package.pyproject['project']['name']}` · interface {INTERFACE}", ""]
    return "\n".join(lines)


def build(package: Package, contracts: Mapping[str, DriverDef]) -> dict[str, Any]:
    """The pages of one package and its index entries."""
    name = str(package.pyproject.get("project", {}).get("name", package.folder.name))
    pages: dict[str, str] = {}
    index: list[dict[str, str]] = []
    for driver in package.drivers:
        page = f"driver-{driver.entry}.md"
        pages[page] = driver_page(package, driver)
        description = _first_line(inspect.getdoc(driver.cls.contract_class()) or "")
        index.append({"kind": "driver", "name": driver.entry, "page": page, "line": description})
    for item in package.steps:
        step = item.definition
        page = f"step-{step.name}.md"
        pages[page] = step_page(package, step, contracts)
        line = _first_line(step.description)
        index.append(
            {
                "kind": "step",
                "name": step.name,
                "keyword": step.keyword,
                "step_kind": step.kind,
                "page": page,
                "line": line,
            }
        )
    return {"package": name, "pages": pages, "index": index}
