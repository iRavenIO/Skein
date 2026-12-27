"""Steps for the smoke tests that need real worker processes."""

import os
import time
from pathlib import Path
from typing import Any, NoReturn

from skein import File, Result, Retry, Then, then


class SleepPastTimeout(Then):
    """Sleep longer than the timeout, then clean up."""

    pattern = "sleep past the timeout"
    timeout = "1s"
    retry = Retry(1, "100ms")

    def run(self, ctx: Any) -> None:
        time.sleep(30)

    def cleanup(self, ctx: Any) -> None:
        ctx.log.info("cleanup ran")


@then("crash the worker", retry=Retry(2, "100ms"))
def crash_worker(ctx: Any) -> NoReturn:
    """End the worker process at once."""
    os._exit(9)


@then("list the variables", outputs={"names": str})
def list_variables(ctx: Any) -> Result:
    """Report the names of the variables the worker sees."""
    return Result(0, outputs={"names": ",".join(sorted(os.environ))})


@then("write a report", outputs={"report": File})
def write_report(ctx: Any) -> Result:
    """Write a small report file."""
    path = ctx.workdir / "report.txt"
    path.write_text("ready\nsteady\n")
    return Result(0, outputs={"report": File(path)})


@then("count the lines of {report:file}", outputs={"lines": int})
def count_lines(ctx: Any, report: Path) -> Result:
    """Count the lines of a file."""
    return Result(0, outputs={"lines": len(report.read_text().splitlines())})


@then("log the token", env=["API_TOKEN:secret"])
def log_token(ctx: Any) -> None:
    """Print the token and write it to the step log."""
    token = ctx.env["API_TOKEN"]
    print(f"stdout has {token}", flush=True)
    ctx.log.info("the log has %s", token)


@then("return the token", outputs={"echo": str}, env=["API_TOKEN:secret"])
def return_token(ctx: Any) -> Result:
    """Return the token in an output."""
    return Result(0, outputs={"echo": "token=" + ctx.env["API_TOKEN"]})


@then("log the key", env=["KEY_PEM:secret"])
def log_key(ctx: Any) -> None:
    """Print a multi-line key one line at a time."""
    for line in ctx.env["KEY_PEM"].splitlines():
        print(f"stdout: {line}", flush=True)
        ctx.log.info("log: %s", line)
