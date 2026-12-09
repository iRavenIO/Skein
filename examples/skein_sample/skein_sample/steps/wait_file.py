from pathlib import Path
from typing import Any

from skein import Result, wait


@wait(
    "until {f} exists",
    params={"f": "the path of the file"},
    examples=["Wait until ready.txt exists"],
    poll="1s",
)
def wait_file(ctx: Any, f: str) -> Result | bool:
    """Wait until the named file appears."""
    return Result(0) if Path(f).is_file() else False
