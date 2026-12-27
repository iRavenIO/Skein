"""Steps for a report on new orders."""

import csv
from datetime import datetime

from skein import File, Result, given, then


@given(
    "the orders of {orders:file} since {since}",
    outputs={"orders": list, "count": int},
)
def new_orders(ctx, orders: File, since: str):
    """Read the orders that came at `since` or later. Both times have a time zone."""
    start = datetime.fromisoformat(since)
    with orders.path.open(newline="") as file:
        found = [row for row in csv.DictReader(file) if datetime.fromisoformat(row["at"]) >= start]
    return Result(0, outputs={"orders": found, "count": len(found)})


@then("a report on {orders:list} is written", outputs={"file": File})
def report(ctx, orders: list):
    """Write one line for each order."""
    path = ctx.workdir / "report.md"
    lines = [f"- {order['id']}: {order['item']}" for order in orders] or ["No new orders."]
    path.write_text("\n".join(lines) + "\n")
    return Result(0, outputs={"file": File(path)})
