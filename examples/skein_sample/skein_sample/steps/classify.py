from typing import Any

from skein import File, Result, then


@then(
    "classify the risk of {diff:file} as {levels:list}",
    params={"diff": "the patch to read", "levels": "the allowed labels, lowest first"},
    examples=["THEN classify the risk of {collect.diff} as low, medium, high"],
    drivers={"model": ["classify"]},
    outputs={"risk": str, "reason": str},
    codes={2: "high_risk"},
)
def classify(ctx: Any, diff: File, levels: list[str]) -> Result:
    """Classify a patch into one of the supplied risk levels."""
    answer = ctx.drivers.model.classify(diff.read_text(), levels)
    ctx.metrics.add("tokens", answer.tokens)
    return Result(
        2 if answer.label == levels[-1] else 0,
        outputs={"risk": answer.label, "reason": answer.reason},
    )
