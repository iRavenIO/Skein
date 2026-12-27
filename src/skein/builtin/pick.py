"""The built-in step `pick` (docs/20 · Pick): one value as the output of a line, so that a
route can test it. The worker reads the value, also a field of a row of a file."""

from __future__ import annotations

import dataclasses
from typing import Any

from skein.model.feature import Condition, Route
from skein.model.plan import BoundLine
from skein.sdk.result import Result
from skein.sdk.step import When


class Pick(When):
    """Take one value, such as a field of a row, so that routes and later lines can read it."""

    pattern = "pick {value:json}"
    outputs = {"value": object}
    cache = True

    def run(self, ctx: Any, value: Any) -> Result:
        return Result(0, outputs={"value": value})


PICK_ID = "skein.builtin.pick:Pick"


def condition_of(route: Route, line: BoundLine) -> Condition:
    """The condition of a route; under a `pick` line, the line's own name stands for its
    value: `ON [company = Visa]` under `WHEN pick … AS [company]`."""
    condition = route.condition
    if (
        line.step_id == PICK_ID
        and condition.name == line.ref_name
        and condition.kind in ("true", "false", "compare")
    ):
        return dataclasses.replace(condition, name="value")
    return condition
