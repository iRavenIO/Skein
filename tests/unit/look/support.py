"""Streams that say they are a terminal, and the text without its colours."""

import io
import re

from skein.look.screen import Screen

CODE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def plain(text: str) -> str:
    return CODE.sub("", text)


def screen(width: int | None = 80, color: bool = True) -> Screen:
    """A terminal of that width; a pipe for None."""
    if width is None:
        return Screen(io.StringIO())
    return Screen(Terminal(), color, True, True, width)
