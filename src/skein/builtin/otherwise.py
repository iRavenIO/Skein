"""The steps for `OTHERWISE` that the core brings (docs/20 · `OTHERWISE`)."""

from __future__ import annotations

from typing import Any

from skein.model.result import Result
from skein.sdk.result import Skip
from skein.sdk.step import Otherwise

# The step below that the engine knows: after it, the record of ONCE is free.
DONE_AGAIN_ID = "skein.builtin.otherwise:LineIsDoneAgain"


class LineIsSkipped(Otherwise):
    """The line counts as skipped, with its failure as the reason, and the flow goes on."""

    name = "the_line_is_skipped"
    pattern = "the line is skipped"

    def run(self, ctx: Any) -> Skip:
        failure = ctx.failure
        return Skip(f"{failure.reason}: {failure.message}" if failure.message else failure.reason)


class LineIsDoneAgain(Otherwise):
    """After a lost answer the line stays failed in this run, and the next run does it again. The
    thing may then happen twice. Only under a line with ONCE."""

    name = "the_line_is_done_again"
    pattern = "the line is done again"

    def run(self, ctx: Any) -> Result:
        return Result(
            1, reason="failed", message="the next run does the line again", retryable=False
        )
