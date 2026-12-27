from typing import Any

from skein import Result, then


@then(
    "score the check {check}",
    params={"check": "the check to score"},
    examples=["THEN score the check tests"],
    drivers={"model": ["score"]},
    outputs={"value": int},
)
def score(ctx: Any, check: str) -> Result:
    """Score one readiness check."""
    answer = ctx.drivers.model.score(check)
    ctx.metrics.add("tokens", answer.tokens)
    return Result(0, outputs={"value": answer.value})
