from skein import Result, then


@then("say something tricky", outputs={"text": str})
def say_tricky(ctx):
    """Return text that looks like a reference and a keyword."""
    return Result(0, outputs={"text": "{input.x}\nGo to: Main"})


@then("repeat {words}", outputs={"words": str})
def repeat(ctx, words):
    """Return the words unchanged."""
    return Result(0, outputs={"words": words})
