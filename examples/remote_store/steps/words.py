"""Steps that read a file and write one. None of them knows where it runs."""

from skein import File, Result, then


@then("find the longest line of {text:file}", outputs={"line": str})
def longest(ctx, text: File):
    """Return the longest line."""
    return Result(0, outputs={"line": max(text.path.read_text().splitlines(), key=len)})


@then("count the words of {text:file}", outputs={"count": int})
def count(ctx, text: File):
    """Count the words."""
    return Result(0, outputs={"count": len(text.path.read_text().split())})


@then("write a report on {count:int} words and {line}", outputs={"file": File})
def report(ctx, count: int, line: str):
    """Write the report. The file goes into the store with the run."""
    path = ctx.workdir / "report.md"
    path.write_text(f"{count} words. The longest line:\n\n> {line}\n")
    return Result(0, outputs={"file": File(path)})
