"""The steps of the small jobs of `executor_contract`. They are part of the installed package, so
an image without a project can run them."""

from __future__ import annotations

import os
import time
from typing import Any

from skein.sdk.result import Result
from skein.sdk.step import File, Then


class Speak(Then):
    """Write to the output, read a file and make one."""

    pattern = "speak {text}"
    outputs = {"text": str, "file": File, "read": str}

    def run(self, ctx: Any, text: str) -> Result:
        print(text, flush=True)
        given = ctx.workdir / "given.txt"
        (ctx.workdir / "made.txt").write_text(text.upper(), encoding="utf-8")
        read = given.read_text(encoding="utf-8") if given.is_file() else ""
        return Result(
            0, outputs={"text": text, "file": File(ctx.workdir / "made.txt"), "read": read}
        )


class Fail(Then):
    """Fail in the way a step should."""

    pattern = "fail with {message}"

    def run(self, ctx: Any, message: str) -> Result:
        return Result.fail(message)


class Vanish(Then):
    """End the worker without a result."""

    pattern = "vanish"

    def run(self, ctx: Any) -> Result:
        os._exit(9)


class Sleep(Then):
    """Take some time."""

    pattern = "sleep {seconds:float}"
    outputs = {"slept": float}

    def run(self, ctx: Any, seconds: float) -> Result:
        time.sleep(seconds)
        return Result(0, outputs={"slept": seconds})


class Reveal(Then):
    """Say whether a variable is there, and print its value, which the log must hide."""

    pattern = "reveal {name}"
    outputs = {"length": int, "others": int}

    def run(self, ctx: Any, name: str) -> Result:
        value = ctx.env.get(name, "")
        print(f"value: {value}.", flush=True)
        return Result(0, outputs={"length": len(value), "others": len(ctx.env) - 1})
