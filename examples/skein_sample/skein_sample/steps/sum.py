from typing import Any

from skein import Result, then


@then(
    "sum {values:json}",
    params={"values": "a JSON list of whole numbers"},
    examples=["THEN sum [1, 2, 3]"],
    outputs={"total": int},
)
def sum(ctx: Any, values: list[int]) -> Result:
    """Sum the scores returned by the check passes."""
    if not isinstance(values, list) or any(type(value) is not int for value in values):
        return Result.fail("scores must be a list of integers")
    total = 0
    for value in values:
        total += value
    return Result(0, outputs={"total": total})
