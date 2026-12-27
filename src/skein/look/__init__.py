"""The look of what a command writes (docs/11 · The look of the output). Every command of the
core and of the command packages writes through it, so all of them look the same.

    from skein import look

    screen = look.out()
    for line in look.table(screen, [[look.Cell.state("ok"), "greet", "0.4 s"]]):
        screen.write(line)
    look.say("ok", "1 letter was written")
    look.command("skein show last")  # as the person can run it, such as with `uv run`
    look.failure("the file is gone", "It was read a moment ago.", "Write it again.")
"""

from skein.look.command import command
from skein.look.failures import failure, problem, problems
from skein.look.say import say
from skein.look.screen import Screen, err, out
from skein.look.table import Cell, table

__all__ = [
    "Cell",
    "Screen",
    "command",
    "err",
    "failure",
    "out",
    "problem",
    "problems",
    "say",
    "table",
]
