from skein import Result, then
from steps.first import WORD


@then("say it again")
def again(ctx):
    """Say it again."""
    print(WORD)
    return Result(0)
