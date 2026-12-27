"""A project for the tests of `OTHERWISE` (Stage 21). Each step notes its call in `calls.txt`."""

from __future__ import annotations

from pathlib import Path

from tests.support.v021 import project

STEPS = '''
import json
from pathlib import Path

from skein import Driver, Result, Skip, capability, given, otherwise, then, wait, watch, when


def note(ctx, *words):
    with Path("calls.txt").open("a") as stream:
        stream.write(" ".join([str(word) for word in words]) + chr(10))


OUT = {"text": str, "sure": bool}


@given("the ticket {how} is read", outputs=OUT)
def ticket(ctx, how):
    """Fail when it is told to."""
    note(ctx, "line", how)
    if how.startswith("bad"):
        return Result.fail(f"{how} input")
    return Result(0, outputs={"text": how, "sure": True})


@when("the model answers {how}", outputs=OUT, codes={4: "refused"})
def answers(ctx, how):
    """Fail, raise, refuse or answer."""
    note(ctx, "line", how)
    ctx.metrics.add("asked", 1)
    if how.startswith("bad"):
        return Result.fail(f"{how} answer")
    if how == "raises":
        raise RuntimeError("no model")
    return Result(4 if how == "refused" else 0, outputs={"text": how, "sure": True})


@wait("until {how} is over", outputs=OUT, poll="10ms", timeout="60ms")
def over(ctx, how):
    """Never, broken, or now."""
    note(ctx, "line", how)
    if how == "never":
        return False
    if how.startswith("bad"):
        return Result.fail(f"{how} wait")
    return Result(0, outputs={"text": how, "sure": True})


@otherwise("{how} is taken instead", outputs=OUT, codes={5: "odd"})
def instead(ctx, how):
    """Pass, skip, fail or give a code."""
    note(ctx, "instead", how)
    Path("failure.json").write_text(json.dumps({
        "step": ctx.failure.step, "reason": ctx.failure.reason, "message": ctx.failure.message,
        "unknown": ctx.failure.unknown, "attempts": ctx.failure.attempts,
    }))
    ctx.metrics.add("instead", 1)
    if how == "nothing":
        return Skip("nothing to do")
    if how.startswith("bad"):
        return Result.fail(f"{how} too")
    if how == "raises":
        raise RuntimeError("no luck")
    return Result(5 if how == "odd" else 0, outputs={"text": how, "sure": False})


@then("{text} is told", outputs={"value": str})
def told(ctx, text):
    """Say it."""
    note(ctx, "told", text)
    return Result(0, outputs={"value": str(text)})


@watch("every step", events=["step.before", "step.failed", "step.after"])
def every_step(ctx, event):
    """Note the events."""
    with Path("events.txt").open("a") as stream:
        ok = event.get("ok", event.get("reason", ""))
        stream.write(f"{event['name']} {event['step']} {ok}".rstrip() + chr(10))


@watch("no {name}", events=["step.before"], blocking=True)
def no(ctx, event, name):
    """Say no to one step."""
    if event["step"] == name:
        return Result.fail(f"no {name} today")


class Box(Driver):
    """A box."""

    @capability()
    def put(self, what: str) -> None: ...

    @capability(read_only=True)
    def look(self) -> str: ...


class RealBox(Box):
    def put(self, what: str) -> None:
        with Path("box.txt").open("a") as stream:
            stream.write(what + chr(10))

    def look(self) -> str:
        return "seen"


@otherwise("{what} is put into the box", drivers={"box": ["put"]}, outputs=OUT,
           dry_outputs={"text": "dry", "sure": False})
def put_into(ctx, what):
    """Change something."""
    ctx.drivers.box.put(what)
    return Result(0, outputs={"text": what, "sure": False})
'''
CONFIG = '[drivers.box]\nuse = "steps.extra:RealBox"\n'

# Each kind of line, with the name that its failure gets, and its first failure.
LINES = {
    "GIVEN": ("GIVEN the ticket bad is read", "failed", "bad input"),
    "WHEN": ("WHEN the model answers bad", "failed", "bad answer"),
    "THEN": ("THEN the model answers bad", "failed", "bad answer"),
    "WAIT": ("WAIT until bad is over", "failed", "bad wait"),
    "TIMEOUT": ("WAIT until never is over", "timeout", "the wait deadline passed"),
}


def otherwise_project(folder: Path, config: str = "") -> Path:
    return project(folder, STEPS, CONFIG + config)


def flow(line: str, instead: str, more: str = "") -> str:
    """A line with an `OTHERWISE`, and a line that reads its output."""
    return (
        f"  {line}\n    AS [answer]\n    OTHERWISE {instead}\n{more}"
        "  THEN {answer.text?} is told\n"
    )


def calls(root: Path) -> list[str]:
    file = root / "calls.txt"
    return file.read_text().splitlines() if file.exists() else []
