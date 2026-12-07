"""The data behind list, describe and catalog."""

from typing import Any

from skein.model.definitions import DriverDef
from skein.registry.sources import StepSources


def catalog(sources: StepSources, bindings: dict[str, DriverDef]) -> list[dict[str, Any]]:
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
    return result
