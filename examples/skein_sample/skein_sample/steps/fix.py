from typing import Any

from skein import File, Result, then


@then(
    "fix the failing checks",
    examples=["Then fix the failing checks"],
    drivers={"model": ["propose_fix"]},
    outputs={"patch": File},
)
def fix(ctx: Any) -> Result:
    """Write the model's scripted sample fix."""
    patch = ctx.workdir / "fix.patch"
    patch.write_text(ctx.drivers.model.propose_fix([]))
    return Result(0, outputs={"patch": File(patch)})
