from skein import Result, then

WORD = "yes"


@then("say yes")
def say_yes(ctx):
    """Say yes."""
    return Result(0)
