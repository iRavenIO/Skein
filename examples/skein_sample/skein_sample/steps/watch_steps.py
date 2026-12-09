from typing import Any

from skein import Result, watch


@watch("every step", examples=["Watch every step"], events=["step.after"])
def watch_steps(ctx: Any, event: Any) -> Result:
    """Log each completed step event."""
    ctx.log.info("step event: %s", event)
    return Result(0)
