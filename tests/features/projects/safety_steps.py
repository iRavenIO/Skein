from typing import Any

from skein import Result, then


@then("say something tricky", outputs={"text": str})
def say_tricky(ctx: Any) -> Result:
    """Return text that looks like a reference and a keyword."""
    return Result(0, outputs={"text": "{input.x}\nGO to [Main]"})


@then("repeat {words}", outputs={"words": str})
def repeat(ctx: Any, words: str) -> Result:
    """Return the words unchanged."""
    return Result(0, outputs={"words": words})
