"""The Markdown pages of a package: one for each thing that it registers (docs/18)."""

from __future__ import annotations

import inspect
import json
import re
from collections.abc import Mapping
from typing import Any

from skein.model.definitions import CapabilityDef, DriverDef, StepDef
from skein.model.interface import INTERFACE
from skein.model.settings import SettingDef, leaves
from skein.registry.package import LoadedClass, LoadedDriver, Package, implementations
from skein.sdk.settings import settings_defs
from skein.sdk.step import File
from skein.sdk.tracers import config_of
from skein.sdk.using import contracts_for
from skein.sdk.values import Rows
from skein.wiki import split
from skein.wiki.install import install_line
from skein.wiki.text import doc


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


# Up to a point that a new sentence follows. A point inside `code` ends nothing.
SENTENCE = re.compile(r"(?:`[^`]*`|[^`])*?[.!?](?=\s+[A-Z`\"'({\[]|$)")


def first_sentence(text: str) -> str:
    """The first sentence of a docstring, also when it goes on over several lines."""
    first = " ".join(text.strip().split("\n\n")[0].split())
    found = SENTENCE.match(first)
    return found[0] if found else first


def env_variable(address: str, path: tuple[str, ...]) -> str:
    """`drivers.files`, `root` -> `SKEIN_DRIVERS__FILES__ROOT`."""
    return "SKEIN_" + ".".join((address, *path)).upper().replace(".", "__").replace("-", "_")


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


def _settings_table(address: str, defs: tuple[SettingDef, ...]) -> list[str]:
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
                f"`{env_variable(address, path)}`",
            ]
        )
    header = ["Setting", "Type", "Default", "Secret", "Doc", "YAML key", "Environment variable"]
    return [*_table(header, rows)]


def _names(features: frozenset[str]) -> str:
    return ", ".join(f"`{name}`" for name in sorted(features))


def driver_pages(package: Package, driver: LoadedDriver) -> dict[str, str]:
    """The page of a driver. A long one is an index with a page for each group."""
    contract = driver.cls.contract_class()
    definition = driver.cls.contract()
    page = f"driver-{driver.entry}.md"
    title = f"Driver `{driver.entry}`"
    # The first paragraph says what it is. The rest, often a list of names, comes later.
    first, _, about = (doc(contract) or "No description.").partition("\n\n")
    name = package.pyproject["project"]["name"]
    head = [f"# {title}", "", first, "", f"Package `{name}` · interface {INTERFACE}", ""]
    blocks: dict[str, str] = {}
    for capability in definition.capabilities:
        method = getattr(contract, capability.name)
        safe = "yes" if capability.safe else "no"
        lines = [f"### `{_signature(contract, capability.name)}`", ""]
        lines += [doc(method) or "No description.", ""]
        lines += [f"- Flags: {_flags(capability)}", f"- A step that uses it is safe: {safe}", ""]
        blocks[capability.name] = "\n".join(lines)
    uses, script = _uses(package, driver)

    def joined(description: str, capabilities: list[str], last: list[str]) -> str:
        lines = list(head)
        lines += ["## About", "", description, ""] if description else []
        lines += ["## Capabilities", "", *capabilities, "## Implementations", "", *uses, *last]
        return "\n".join(lines).rstrip("\n") + "\n"

    whole = joined(about, list(blocks.values()), script)
    if len(whole.encode()) <= split.LIMIT:
        return {page: whole}
    found, rest = split.groups(about, list(blocks))
    pages, links = split.parts(page, title, found, blocks)
    if script:
        other = f"driver-{driver.entry}--fake-script.md"
        pages[other] = "\n".join([f"# {title}", "", f"[All groups]({page})", "", *script])
        script = ["## Example fake script", "", f"[The script]({other})"]
    capabilities = ["Each group has a page of its own.", "", *links, ""]
    return {page: joined(rest, capabilities, script), **pages}


def _uses(package: Package, driver: LoadedDriver) -> tuple[list[str], list[str]]:
    """What is said of the implementations, and the example fake script."""
    contract = driver.cls.contract_class()
    lines: list[str] = []
    known: frozenset[str] = contract.features
    if known:
        lines += [f"Features this contract knows: {_names(known)}", ""]
    found = [cls for cls in implementations(package) if cls.contract_class() is contract]
    for cls in sorted(found, key=lambda c: c.__qualname__):
        lines += [f"### `{cls.__qualname__}`", ""]
        # A class without a docstring inherits that of the contract: its list is not told twice.
        said = doc(cls) if cls.__doc__ else doc(cls).partition("\n\n")[0]
        lines += [said or "No description.", ""]
        lines += [
            "```toml",
            f"[drivers.{driver.entry}]",
            f'use = "{cls.__module__}:{cls.__qualname__}"',
        ]
        lines += ["```", "", install_line(package, cls), ""]
        if known:
            offered: frozenset[str] = cls.features
            lines += [f"Features: {_names(offered) if offered else 'none'}", ""]
        defs = cls.settings()
        if defs:
            lines += [*_settings_table(f"drivers.{driver.entry}", defs), ""]
        else:
            lines += ["No settings.", ""]
    if not found:
        lines += ["None in this package.", ""]
    script: list[str] = []
    fixture = package.folder / "fixtures" / f"{contract.__name__.lower()}.yaml"
    if fixture.is_file():
        text = fixture.read_text(encoding="utf-8").rstrip("\n")
        script = ["## Example fake script", "", "```yaml", text, "```", ""]
    return lines, script


def _safe(step: StepDef, contracts: Mapping[str, DriverDef]) -> bool:
    for name, capabilities in step.drivers.items():
        found = contracts_for(step, name, contracts)
        declared = [c.capability(capability) for c in found for capability in capabilities]
        if not found or not all(
            capability is not None and capability.safe for capability in declared
        ):
            return False
    return True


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
            f"- `{n}`{' (optional)' if n in step.optional_drivers else ''}: "
            f"{', '.join(f'`{c}`' for c in caps)}"
            for n, caps in step.drivers.items()
        ]
    else:
        lines.append("None.")
    if step.using:
        lines += ["", f"With a binding for each: `WITH {step.using}`"]
    if step.once:
        lines += ["", f"Key of a bare `ONCE`: `{step.once}`"]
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
        lines += ["```skein", *step.examples, "```"]
    else:
        lines += ["```skein", f"{step.keyword.upper()} {step.pattern}", "```"]
    lines += ["", f"Package `{package.pyproject['project']['name']}` · interface {INTERFACE}", ""]
    return "\n".join(lines)


# How a project names the class of each group, in `skein.toml`.
_USE = {
    "executor": '[executors.{0}]\ntype = "{0}"',
    "store": '[store]\nurl = "{0}://…"',
    "tracer": '[tracing]\nuse = "{0}"',
}


def class_page(package: Package, kind: str, loaded: LoadedClass) -> str:
    """The page of an executor, a store, a tracer or a trigger writer."""
    name = str(package.pyproject["project"]["name"])
    lines = [f"# {kind.capitalize()} `{loaded.entry}`", ""]
    lines += [doc(loaded.cls) or "No description.", ""]
    lines += [f"Package `{name}` · group `{loaded.group}` · interface {INTERFACE}", ""]
    lines += ["## Use", ""]
    if kind in _USE:
        lines += ["```toml", *_USE[kind].format(loaded.entry).splitlines(), "```", ""]
    else:
        lines += ["Every installed writer is asked for the `START` lines of a project.", ""]
    lines += [install_line(package, loaded.cls), ""]
    config = config_of(loaded.cls) if kind == "tracer" else None
    if config is not None:
        lines += ["## Settings", "", *_settings_table("services.tracing", settings_defs(config))]
    return "\n".join(lines).rstrip("\n") + "\n"


def build(package: Package, contracts: Mapping[str, DriverDef]) -> dict[str, Any]:
    """The pages of one package and its index entries."""
    name = str(package.pyproject.get("project", {}).get("name", package.folder.name))
    pages: dict[str, str] = {}
    index: list[dict[str, str]] = []
    for driver in package.drivers:
        page = f"driver-{driver.entry}.md"
        pages.update(driver_pages(package, driver))
        description = first_sentence(doc(driver.cls.contract_class()))
        index.append({"kind": "driver", "name": driver.entry, "page": page, "line": description})
    for item in package.steps:
        step = item.definition
        page = f"step-{step.name}.md"
        pages[page] = step_page(package, step, contracts)
        line = first_sentence(step.description)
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
    for loaded in package.classes:
        kind = loaded.group.removeprefix("skein.").removesuffix("s")
        page = f"{kind}-{loaded.entry}.md"
        pages[page] = class_page(package, kind, loaded)
        description = first_sentence(doc(loaded.cls))
        index.append({"kind": kind, "name": loaded.entry, "page": page, "line": description})
    return {"package": name, "pages": pages, "index": index}
