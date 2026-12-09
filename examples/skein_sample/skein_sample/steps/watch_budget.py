from typing import Any

from skein import Result, watch


@watch(
    "the budget before each step",
    examples=["Watch the budget before each step"],
    events=["step.before"],
    blocking=True,
)
def watch_budget(ctx: Any, event: Any) -> Result:
    """Stop the run when its token budget is used up."""
    limit = int(ctx.run.config["budget"]["tokens"])
    if ctx.run.metrics.get("tokens", 0) >= limit:
        return Result.fail(f"token budget of {limit} is used up")
    return Result(0)
