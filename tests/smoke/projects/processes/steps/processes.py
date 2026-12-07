"""Steps for the smoke tests that need real worker processes."""

import os
import time

from skein import File, Result, Retry, Then, then


class SleepPastTimeout(Then):
    """Sleep longer than the timeout, then clean up."""

    pattern = "sleep past the timeout"
    timeout = "1s"
    retry = Retry(1, "100ms")

    def run(self, ctx):
        time.sleep(30)

    def cleanup(self, ctx):
        ctx.log.info("cleanup ran")


@then("crash the worker", retry=Retry(2, "100ms"))
def crash_worker(ctx):
    """End the worker process at once."""
    os._exit(9)


@then("list the variables", outputs={"names": str})
def list_variables(ctx):
    """Report the names of the variables the worker sees."""
    return Result(0, outputs={"names": ",".join(sorted(os.environ))})


@then("write a report", outputs={"report": File})
def write_report(ctx):
    """Write a small report file."""
    path = ctx.workdir / "report.txt"
    path.write_text("ready\nsteady\n")
    return Result(0, outputs={"report": File(path)})


@then("count the lines of {report:file}", outputs={"lines": int})
def count_lines(ctx, report):
    """Count the lines of a file."""
    return Result(0, outputs={"lines": len(report.read_text().splitlines())})


@then("log the token", env=["API_TOKEN:secret"])
def log_token(ctx):
    """Print the token and write it to the step log."""
    token = ctx.env["API_TOKEN"]
    print(f"stdout has {token}", flush=True)
    ctx.log.info("the log has %s", token)


@then("return the token", outputs={"echo": str}, env=["API_TOKEN:secret"])
def return_token(ctx):
    """Return the token in an output."""
    return Result(0, outputs={"echo": "token=" + ctx.env["API_TOKEN"]})
