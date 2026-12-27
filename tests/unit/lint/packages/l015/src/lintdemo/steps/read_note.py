from typing import Any

from skein import Result, then


@then(
    "read the note {key}",
    params={"key": "the name of the note"},
    examples=["THEN read the note a"],
    drivers={"notes": ["peek"]},
    outputs={"text": str},
)
def read_note(ctx: Any, key: str) -> Result:
    """Read one note."""
    return Result(0, outputs={"text": ctx.drivers.notes.read(key)})
