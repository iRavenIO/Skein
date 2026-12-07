from typing import Any

from skein import Result, Then


class Comment(Then):
    """Post a note on a merge request."""

    pattern = "comment {text} on {mr:int}"
    drivers = {"gitlab": ["post_note"]}

    def run(self, ctx: Any, text: str, mr: int) -> Result:
        ctx.drivers.gitlab.post_note(mr, text)
        return Result(0)

    def on_failure(self, ctx: Any, text: str, mr: int) -> None:
        ctx.log.warning("comment failed")

    def cleanup(self, ctx: Any, text: str, mr: int) -> None:
        ctx.log.info("comment cleanup")
