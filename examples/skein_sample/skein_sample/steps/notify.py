from typing import Any

from skein import Result, then


@then(
    "notify the channel {channel} about {text}",
    params={"channel": "the channel to post in", "text": "what to tell it"},
    examples=["Then notify the channel ops about the failed run"],
    drivers={"chat": ["post"]},
)
def notify(ctx: Any, channel: str, text: str) -> Result:
    """Post a notification about the named workflow failure."""
    ctx.drivers.chat.post(channel, text)
    return Result(0)
