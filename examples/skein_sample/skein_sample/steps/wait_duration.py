import time
from datetime import timedelta
from typing import Any

from skein import Result, Wait


class WaitDuration(Wait):
    """Wait for the supplied duration."""

    pattern = "{d:duration}"
    params = {"d": "how long to wait"}
    examples = ["Wait 2s"]
    poll = "1s"

    def begin(self, ctx: Any, d: timedelta) -> None:
        (ctx.workdir / "started").write_text(str(time.time()))

    def check(self, ctx: Any, d: timedelta) -> Result | bool:
        started = float((ctx.workdir / "started").read_text())
        return Result(0) if time.time() - started >= d.total_seconds() else False
