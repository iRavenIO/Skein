from typing import Any

from skein import Result, then


@then(
    "assign {n:int} reviewers from {group}",
    params={"n": "how many reviewers to assign", "group": "the group the reviewers come from"},
    examples=["Then assign 2 reviewers from platform"],
    drivers={"gitlab": ["assign_reviewers"]},
    outputs={"reviewers": list[str]},
    dry_outputs={"reviewers": ["sample-reviewer"]},
)
def assign(ctx: Any, n: int, group: str) -> Result:
    """Assign generated sample reviewers to merge request 42."""
    if n < 0:
        return Result.fail("the reviewer count must not be negative")
    users = [f"{group}-reviewer-{index + 1}" for index in range(n)]
    return Result(0, outputs={"reviewers": ctx.drivers.gitlab.assign_reviewers(42, users)})
