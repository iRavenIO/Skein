"""Steps that ask the trend model. They do not know that a service answers."""

from skein import File, Result, then


@then(
    "the next {count:int} months after {sales:file} are predicted",
    drivers={"trend": ["next"]},
    outputs={"values": list},
)
def predict(ctx, count: int, sales: File):
    """Predict the next months from a file with one number for each month."""
    history = [float(line) for line in sales.path.read_text().split()]
    return Result(0, outputs={"values": ctx.drivers.trend.next(history, count)})
