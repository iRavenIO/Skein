"""The data behind list, describe and catalog."""

import json
from typing import Any

from skein.model.definitions import DriverDef
from skein.registry.sources import StepSources

KEYWORD_ORDER = ("When", "Then", "Wait", "Watch")


def catalog(sources: StepSources, bindings: dict[str, DriverDef]) -> list[dict[str, Any]]:
    """Every step of the sources in use, grouped by keyword, then by name."""
    result = []
    for step in sources.all():
        safe = all(
            name in bindings
            and (cap := bindings[name].capability(capability)) is not None
            and cap.safe
            for name, capabilities in step.drivers.items()
            for capability in capabilities
        )
        result.append(
            {
                "id": step.id,
                "name": step.name,
                "keyword": step.keyword,
                "kind": step.kind,
                "pattern": step.pattern,
                "description": step.description,
                "params": [
                    {"name": p.name, "type": p.type, "description": p.description}
                    for p in step.params
                ],
                "outputs": step.outputs,
                "codes": step.codes,
                "drivers": step.drivers,
                "safe": safe,
                "examples": step.examples,
            }
        )
    return sorted(result, key=_order)


def _order(entry: dict[str, Any]) -> tuple[int, str, str]:
    keyword = entry["keyword"]
    rank = KEYWORD_ORDER.index(keyword) if keyword in KEYWORD_ORDER else len(KEYWORD_ORDER)
    return rank, entry["name"], entry["id"]


def catalog_json(entries: list[dict[str, Any]]) -> str:
    return json.dumps(entries, indent=2, ensure_ascii=False) + "\n"


def catalog_markdown(entries: list[dict[str, Any]]) -> str:
    """The catalog for people and AI agents: one section per keyword, one per step."""
    lines = ["# Steps", ""]
    keyword = None
    for entry in entries:
        if entry["keyword"] != keyword:
            keyword = entry["keyword"]
            lines += [f"## {keyword}", ""]
        lines += step_markdown(entry, level=3)
    return "\n".join(lines).rstrip("\n") + "\n"


def step_markdown(entry: dict[str, Any], level: int = 2) -> list[str]:
    """One step: example lines, description, parameters, outputs, codes, drivers, safety."""
    lines = [f"{'#' * level} {entry['name']}", ""]
    examples = entry["examples"] or [f"{entry['keyword']} {entry['pattern']}"]
    lines += [f"    {example}" for example in examples]
    lines.append("")
    if entry["description"]:
        lines += [entry["description"], ""]
    if entry["params"]:
        lines += ["| Parameter | Type | Description |", "|---|---|---|"]
        lines += [
            f"| {_cell(p['name'])} | {_cell(p['type'])} | {_cell(p['description'])} |"
            for p in entry["params"]
        ]
        lines.append("")
    else:
        lines += ["Parameters: none", ""]
    if entry["outputs"]:
        lines += ["| Output | Type |", "|---|---|"]
        lines += [f"| {_cell(name)} | {_cell(kind)} |" for name, kind in entry["outputs"].items()]
        lines.append("")
    else:
        lines += ["Outputs: none", ""]
    codes = ", ".join(f"{code} {name}" for code, name in sorted(entry["codes"].items()))
    lines.append(f"- Codes: 0 ok, 1 failed{', ' + codes if codes else ''}")
    drivers = "; ".join(
        f"{name} ({', '.join(capabilities)})" for name, capabilities in entry["drivers"].items()
    )
    lines.append(f"- Drivers: {drivers or 'none'}")
    lines.append(f"- Safe: {'yes' if entry['safe'] else 'no'}")
    lines += [f"- Id: `{entry['id']}`", ""]
    return lines


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")
