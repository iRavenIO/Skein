from typing import Any

from skein import Result, then


@then(
    "post the checklist on {mr:int}",
    params={"mr": "the merge request number"},
    examples=["THEN post the checklist on 42"],
    drivers={"gitlab": ["post_note"]},
    outputs={"items": int},
    dry_outputs={"items": 0},
)
def checklist(ctx: Any, mr: int, table: list[dict[str, Any]]) -> Result:
    """Post a checklist from a data table (columns item and state) on a merge request."""
    lines = [f"- [{'x' if row.get('state') == 'done' else ' '}] {row.get('item')}" for row in table]
    ctx.drivers.gitlab.post_note(mr, "\n".join(lines))
    return Result(0, outputs={"items": len(table)})
