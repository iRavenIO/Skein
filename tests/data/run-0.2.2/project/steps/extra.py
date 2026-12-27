import os

from skein import Result, wait


@wait("until the flag is set", poll="1s")
def flag_is_set(ctx):
    """Wait until SKEIN_TEST_FLAG is 1."""
    return Result(0) if os.environ.get("SKEIN_TEST_FLAG") == "1" else False
