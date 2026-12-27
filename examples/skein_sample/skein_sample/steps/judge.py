from typing import Any

from skein import Result, then


@then(
    "judge the fix with the rubric",
    examples=["THEN judge the fix with the rubric"],
    drivers={"model": ["judge"]},
    outputs={"reason": str},
    codes={2: "rejected"},
)
def judge(ctx: Any, text: str = "") -> Result:
    """Judge the scripted sample fix against the doc-string rubric."""
    answer = ctx.drivers.model.judge("sample fix", text)
    ctx.metrics.add("tokens", answer.tokens)
    return Result(0 if answer.accepted else 2, outputs={"reason": answer.reason})
