from typing import Any

from skein import Result, Wait


class WaitForApproval(Wait):
    """Ask a person to approve and wait for the answer."""

    pattern = "for approval from {user}"
    params = {"user": "the person who must approve"}
    examples = ["WAIT for approval from lead"]
    drivers = {"chat": ["ask_approval", "approval_state"]}
    outputs = {"approved_by": str}
    dry_outputs = {"approved_by": "sample-reviewer"}
    codes = {2: "rejected"}

    def begin(self, ctx: Any, user: str) -> None:
        ctx.drivers.chat.ask_approval(user, key=ctx.idempotency_key)

    def check(self, ctx: Any, user: str) -> Result | bool:
        state = ctx.drivers.chat.approval_state(key=ctx.idempotency_key)
        if state == "pending":
            return False
        return Result(0 if state == "approved" else 2, outputs={"approved_by": user})
