from typing import Any

from skein import Result, then


@then(
    "read the note {key}",
    params={"key": "the name of the note"},
    examples=["THEN read the note a"],
    drivers={"notes": ["read"]},
    outputs={"text": str},
)
def read_note(ctx: Any, key: str) -> Result:
    """Read one note."""
    return Result(0, outputs={"text": ctx.drivers.notes.read(key)})


@then(
    "read the second note {key}",
    params={"key": "the name of the note"},
    examples=["THEN read the second note a"],
    drivers={"notes": ["read"]},
    outputs={"text": str},
)
def read_second(ctx: Any, key: str) -> Result:
    """Read another note."""
    return Result(0, outputs={"text": ctx.drivers.notes.read(key)})
