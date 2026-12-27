"""RunContext: the run's data."""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Any

from skein.model.feature import input_key


@dataclass(frozen=True)
class RunContext:
    """The data of one frame of a run. Every change returns a new object."""

    run_id: str
    frame: str = "root"
    version: int = 1
    inputs: dict[str, Any] = field(default_factory=dict)
    config: dict[str, Any] = field(default_factory=dict)
    outputs: dict[str, dict[str, Any]] = field(default_factory=dict)
    metrics: dict[str, float] = field(default_factory=dict)
    path: list[str] = field(default_factory=list)
    each: dict[str, Any] = field(default_factory=dict)
    failure: dict[str, Any] | None = None

    def commit(
        self, ref: str, outputs: dict[str, Any], metrics: dict[str, float] | None = None
    ) -> RunContext:
        """The next version: `ref` replaced by `outputs`, metrics added to the totals."""
        new_outputs = dict(self.outputs)
        new_outputs[ref] = dict(outputs)
        return dataclasses.replace(
            self,
            version=self.version + 1,
            outputs=new_outputs,
            metrics=_add(self.metrics, metrics or {}),
        )

    def with_inputs(self, scenario: str, given: dict[str, Any]) -> RunContext:
        """The context in which a scenario with `NEEDS` runs: with what its call gave."""
        if not given:
            return self
        values = {input_key(scenario, name): value for name, value in given.items()}
        return dataclasses.replace(self, each={**self.each, **values})

    def branch(self, frame: str, each: dict[str, Any]) -> RunContext:
        """A copy for one pass of an outline, with its loop variable added."""
        return dataclasses.replace(
            self,
            frame=frame,
            version=1,
            outputs=dict(self.outputs),
            metrics=dict(self.metrics),
            path=list(self.path),
            each={**self.each, **each},
        )


def _add(totals: dict[str, float], more: dict[str, float]) -> dict[str, float]:
    out = dict(totals)
    for name, value in more.items():
        out[name] = out.get(name, 0) + value
    return out
