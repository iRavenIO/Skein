"""The data behind list, describe and catalog."""

from collections.abc import Mapping
from typing import Any

from skein.look.screen import json_text
from skein.model.definitions import DriverDef, StepDef
from skein.registry.sources import StepSources
from skein.sdk.using import contracts_for

KIND_ORDER = ("start", "task", "wait", "watch", "otherwise")


def is_safe(step: StepDef, bindings: Mapping[str, DriverDef]) -> bool:
    """Whether every capability the step may call is safe. An optional driver with no binding
    is not called; one that only `using` names counts with every binding it can get."""
    return all(
        (found := contracts_for(step, name, bindings))
        and all(
            (cap := contract.capability(capability)) is not None and cap.safe
            for contract in found
            for capability in capabilities
        )
        for name, capabilities in step.drivers.items()
        if name in bindings or name not in step.optional_drivers
    )


def catalog(sources: StepSources, bindings: dict[str, DriverDef]) -> list[dict[str, Any]]:
    """Every step of the sources in use, grouped by keyword, then by name."""
    result = []
    for step in sources.all():
        safe = is_safe(step, bindings)
        result.append(
            {
                "id": step.id,
                "name": step.name,
                "keyword": step.keyword,
                "kind": step.kind,
                "pattern": step.pattern,
                "description": step.description,
                "params": [
                    {
                        "name": p.name,
                        "type": p.type,
                        "description": p.description,
                        "rules": step.rules.get(p.name, ""),
                    }
                    for p in step.params
                ],
                "outputs": step.outputs,
                "output_rules": step.output_rules,
                "codes": step.codes,
                "drivers": step.drivers,
                "optional_drivers": list(step.optional_drivers),
                "using": step.using,
                "once": step.once,
                "safe": safe,
                "examples": step.examples,
                "table": step.table,
            }
        )
    return sorted(result, key=_order)


def _order(entry: dict[str, Any]) -> tuple[int, str, str]:
    kind = entry["kind"]
    rank = KIND_ORDER.index(kind) if kind in KIND_ORDER else len(KIND_ORDER)
    return rank, entry["name"], entry["id"]


def catalog_json(entries: list[dict[str, Any]]) -> str:
    return json_text(entries, indent=2, ensure_ascii=False) + "\n"


def catalog_markdown(entries: list[dict[str, Any]]) -> str:
    """The catalog for people and AI agents: one section per kind, one per step."""
    lines = ["# Steps", ""]
    kind = None
    for entry in entries:
        if entry["kind"] != kind:
            kind = entry["kind"]
            lines += [f"## {kind.capitalize()}", ""]
        lines += step_markdown(entry, level=3)
    return "\n".join(lines).rstrip("\n") + "\n"


def step_markdown(entry: dict[str, Any], level: int = 2) -> list[str]:
    """One step: example lines, description, parameters, outputs, codes, drivers, safety."""
    lines = [f"{'#' * level} {entry['name']}", ""]
    examples = entry["examples"] or [f"{entry['keyword'].upper()} {entry['pattern']}"]
    lines += [f"    {example}" for example in examples]
    lines.append("")
    if entry["description"]:
        lines += [entry["description"], ""]
    if entry.get("details"):  # only `skein describe` gives them
        lines += [entry["details"], ""]
    if entry["params"]:
        ruled = any(p["rules"] for p in entry["params"])
        lines += [
            "| Parameter | Type | Description |" + (" Rules |" if ruled else ""),
            "|---|---|---|" + ("---|" if ruled else ""),
        ]
        lines += [
            f"| {_cell(p['name'])} | {_cell(p['type'])} | {_cell(p['description'])} |"
            + (f" {_cell(p['rules'])} |" if ruled else "")
            for p in entry["params"]
        ]
        lines.append("")
    else:
        lines += ["Parameters: none", ""]
    if entry["outputs"]:
        rules = entry.get("output_rules", {})
        lines += [
            "| Output | Type |" + (" Rules |" if rules else ""),
            "|---|---|" + ("---|" if rules else ""),
        ]
        lines += [
            f"| {_cell(name)} | {_cell(kind)} |"
            + (f" {_cell(rules.get(name, ''))} |" if rules else "")
            for name, kind in entry["outputs"].items()
        ]
        lines.append("")
    else:
        lines += ["Outputs: none", ""]
    codes = ", ".join(f"{code} {name}" for code, name in sorted(entry["codes"].items()))
    lines.append(f"- Codes: 0 ok, 1 failed{', ' + codes if codes else ''}")
    drivers = "; ".join(
        f"{name} ({', '.join(capabilities)}{', optional' * (name in entry['optional_drivers'])})"
        for name, capabilities in entry["drivers"].items()
    )
    lines.append(f"- Drivers: {drivers or 'none'}")
    if entry["using"]:
        lines.append(f"- With a binding for each: `WITH {entry['using']}`")
    if entry["once"]:
        lines.append(f"- Key of a bare `ONCE`: `{entry['once']}`")
    lines.append(f"- Safe: {'yes' if entry['safe'] else 'no'}")
    if entry.get("table"):
        lines.append("- Takes a data table: yes")
    lines += [f"- Id: `{entry['id']}`", ""]
    return lines


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")
