from typing import Any

from skein import Result, then


@then("notify the channel {channel} about {text}", drivers={"chat": ["post"]})
def notify(ctx: Any, channel: str, text: str) -> Result:
    """Post a notification about the named workflow failure."""
    ctx.drivers.chat.post(channel, text)
    return Result(0)
