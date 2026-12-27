"""What a person sees: the output of a command in a made-up terminal of a given width.

A small screen reads what the command writes, also when it writes over its own lines, and gives
the lines that stand there at the end, with their colours."""

from __future__ import annotations

import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import termios
from collections.abc import Mapping, Sequence
from pathlib import Path

from tests.look.capture import Case, command, environment, prepare, settled, words

SILENT_S = 120
COLOR = re.compile(r"\x1b\[[0-9;]*m")
_CODE = re.compile(r"\x1b\[([0-9;]*)([A-Za-z])")


def screen_of(text: str) -> list[str]:
    """The lines on the screen after `text`: colours, line ends, going up and clearing."""
    lines, at = [""], 0
    fresh = True  # what is written now replaces the line
    position = 0
    while position < len(text):
        code = _CODE.match(text, position)
        char = text[position]
        if code is not None and code[2] == "A":
            at, fresh = max(at - int(code[1] or 1), 0), True
        elif code is not None and code[2] == "J":
            lines[at:] = [""]
        elif code is not None and code[2] == "m":
            lines[at] = ("" if fresh else lines[at]) + code[0]
            fresh = False
        elif code is None and char == "\n":
            at, fresh = at + 1, True
            if at == len(lines):
                lines.append("")
        elif code is None and char == "\r":
            fresh = text[position + 1 : position + 2] not in ("\n", "\r")
        elif code is None:
            lines[at] = ("" if fresh else lines[at]) + char
            fresh = False
        position += len(code[0]) if code is not None else 1
    return lines[:-1] if not lines[-1] else lines


def raw(case: Case, folder: Path, width: int) -> str:
    """All that the command of the case writes, both streams, in a terminal of that width."""
    root = prepare(case, folder)
    arguments = command(words(case, root), case.module)
    return written(arguments, root / case.folder, environment(case, root), width, case.given)


def written(
    arguments: Sequence[str], folder: Path, env: Mapping[str, str], width: int, given: str = ""
) -> str:
    """All that a command writes, both streams, in a terminal of that width."""
    ours, theirs = pty.openpty()
    fcntl.ioctl(theirs, termios.TIOCSWINSZ, struct.pack("HHHH", 40, width, 0, 0))
    typed = termios.tcgetattr(theirs)
    typed[3] &= ~termios.ECHO  # what is typed is not on the screen
    termios.tcsetattr(theirs, termios.TCSANOW, typed)
    process = subprocess.Popen(
        [*arguments],
        cwd=folder,
        env={**env, "TERM": "xterm-256color"},
        stdin=theirs,
        stdout=theirs,
        stderr=theirs,
        close_fds=True,
    )
    os.close(theirs)
    # A command that asks gets "go on", then the end of the input.
    os.write(ours, (given or "c\n").encode() + b"\x04")
    parts = []
    while True:
        if not select.select([ours], [], [], SILENT_S)[0]:
            process.kill()
            raise TimeoutError(f"{' '.join(arguments)} wrote nothing for {SILENT_S} s")
        try:
            part = os.read(ours, 65536)
        except OSError:  # Linux: the other end is closed
            break
        if not part:
            break
        parts.append(part)
    process.wait(timeout=120)
    os.close(ours)
    return b"".join(parts).decode(errors="replace")


def picture(case: Case, folder: Path, width: int) -> str:
    """The screen when the command has ended, without its colours."""
    return screen(raw(case, folder, width), folder)


def screen(text: str, folder: Path) -> str:
    """What stands on the screen after `text`, without colours, ids and times."""
    lines = screen_of(plain(text))
    return settled("\n".join(line.rstrip() for line in lines) + "\n", folder)


def plain(text: str) -> str:
    return COLOR.sub("", text)
