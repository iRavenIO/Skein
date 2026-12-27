"""A failure in three parts: what happened, with its place and its code; why; what to do now. A
person reads what to do before the reason, or a command to run next as the last line."""

from __future__ import annotations

import contextlib
import os
import re
import sys
from collections.abc import Iterable

from skein.look.codes import CODES
from skein.look.say import below, next_in, result_word
from skein.look.screen import STATE, Screen, err
from skein.model.plan import Problem

PATTERNS = "Closest patterns: "  # how the hint of a line that no step fits begins
COMMANDS = "Closest commands: "  # the same for a command that `skein` does not have

NO_PLACE = "<project>:1:1"
UNKNOWN = "The command cannot go on with this."
AGAIN = "Correct it, then run the command again."

GONE = "there is no such file"
_GONE = re.compile(r"(?:FileNotFoundError: )?\[Errno 2\] No such file or directory:\s*'([^']*)'")
_OWN = re.compile(r"^skein(?: [a-z]+){0,2}: ")  # which command; the person knows it
_QUOTED = re.compile(r"""(?<!\w)('[^'\n]*'|"[^"\n]*")(?!\w)""")
_PATH = re.compile(r"(?<![\w:/.}-])/[^\s'\":;,()]*[^\s'\":;,().]")  # an absolute path


def failure(
    what: str,
    why: str,
    do: str,
    *,
    place: str = "",
    code: str = "",
    word: str = "failed",
    screen: Screen | None = None,
    ends: bool = True,
) -> None:
    """Write the three lines on the error stream. In a terminal the word of the state stands
    first; elsewhere the first line begins as it always did, with the place. `ends`: no result
    follows, so this is how the command ended, and its word is bold as that of a result."""
    on = screen or err()
    with contextlib.suppress(OSError, ValueError):
        sys.stdout.flush()  # what the command said before stands before
    on.gap()
    lines = failure_lines(on, what, why, do, place=place, code=code, word=word)
    if ends and word == "failed" and on.person:  # the command goes on after a warning
        lines[0] = result_word(on, word) + lines[0].removeprefix(on.state(word))
    on.write("\n".join(lines))
    on.end_group()


def failure_lines(
    screen: Screen,
    what: str,
    why: str,
    do: str,
    *,
    place: str = "",
    code: str = "",
    word: str = "failed",
) -> list[str]:
    if not screen.person:
        first = f"{place}: {what}" if place else what
        return [f"{first} ({code})" if code else first, f"  {why}", f"  {do}"]
    what, do = _said(_OWN.sub("", what)), _said(do)
    indent = " " * max(len(word) + 2, STATE)  # the column in which a run shows its lines
    where = near(place)
    head = "  ".join(part for part in (where, code) if part)
    lines = screen.wrap(f"{head}  {what}" if head else what, len(indent))
    if head and len(lines) > 1:  # the sentence begins below the place, and not beside it
        lines = screen.wrap(head, len(indent), wide=True)
        if len(lines) > 1:  # a long path; the code is not a part of it
            parts = [part for part in (where, code) if part]
            lines = [x for part in parts for x in screen.wrap(part, len(indent), wide=True)]
        lines += screen.wrap(what, len(indent))
    begins = len(where) if where and lines[0].startswith(where) else 0
    if code:
        _dim(screen, lines, code, begins)
    if begins:
        lines[0] = screen.paint(where, "name") + lines[0][begins:]
    elif where:  # a long path goes on in the next line
        at = _until(lines, where)
        lines[:at] = [screen.paint(line, "name") for line in lines[:at]]
    lines[0] = screen.state(word) + indent[len(word) :] + lines[0]
    lines[1:] = [indent + line for line in lines[1:]]
    reason = screen.under(why, len(indent)) if why else []
    do, _, then = do.partition("\n")
    if (command := next_in(do)) is not None:  # it stands last, as at the end of a run
        return lines + reason + below(screen, command, len(indent))
    last = below(screen, next_in(then) or then, len(indent)) if then else []
    return lines + _to_do(screen, do, indent) + reason + last


def _dim(screen: Screen, lines: list[str], code: str, begins: int) -> None:
    """The code is a name to look up, so it is dim. It may stand in the second line."""
    for number, line in enumerate(lines):
        at = line.find(code, 0 if number else begins)
        if at >= 0:
            lines[number] = line[:at] + screen.paint(code, "dim") + line[at + len(code) :]
            return


def _until(lines: list[str], where: str) -> int:
    """How many of the first lines are a part of the place."""
    found = 0
    for line in lines:
        if not line or not where.startswith(line):
            break
        where, found = where[len(line) :], found + 1
    return found


def _to_do(screen: Screen, do: str, indent: str) -> list[str]:
    """What to do now. The patterns or commands that come closest stand each on a line of its
    own."""
    title = next((one for one in (PATTERNS, COMMANDS) if do.startswith(one)), None)
    if title is None:
        return [indent + line for line in screen.wrap(do, len(indent))]
    lines = [indent + title.strip()]
    for pattern in do.removeprefix(title).split("; "):
        first, *rest = screen.wrap(pattern, len(indent) + 4)
        lines += [f"{indent}  {first}", *(f"{indent}    {line}" for line in rest)]
    return lines


def problem(found: Problem, word: str = "failed", screen: Screen | None = None) -> None:
    """A plan problem in three lines: the reason of its code, and its own hint."""
    _problem(found, word, screen, ends=False)


def only(found: Problem) -> None:
    """The one problem of a command: nothing follows it, so it is how the command ended."""
    _problem(found, "failed", None, ends=True)


def _problem(found: Problem, word: str, screen: Screen | None, ends: bool) -> None:
    on = screen or err()
    at = found.location
    why, do = CODES.get(found.code, (UNKNOWN, AGAIN))
    message, do = found.message, found.hint or do
    place = f"{at.file}:{at.line}:{at.column}" if at else NO_PLACE
    if on.person and at and found.code == "P005" and _GONE.search(message):
        message, place = GONE, at.file  # no line of a file that is not there
    failure(
        message,
        why,
        do,
        place=place,
        code=found.code,
        word=word,
        screen=on,
        ends=ends,
    )


def problems(found: Iterable[Problem], word: str = "failed", screen: Screen | None = None) -> None:
    for item in found:
        problem(item, word, screen)


def near(place: str) -> str:
    """The place as a person in this folder writes it, when that is shorter; the project itself
    has no place to show."""
    if place == NO_PLACE:
        return ""
    if not os.path.isabs(place):
        return place
    with contextlib.suppress(OSError, ValueError):
        short = os.path.relpath(place, os.getcwd())
        if len(short) < len(place):
            return short
    return place


def _said(text: str) -> str:
    """A text for a person: a missing file is said once, and each path is as `near` writes it."""
    if gone := _GONE.search(text):
        path = near(gone[1])
        said = text[: gone.start()].replace(gone[1], path)
        text = said + GONE + ("" if path in said else f": {path}") + text[gone.end() :]
    parts = _QUOTED.split(text)  # every second one is in quotes, and stays as it is
    parts[::2] = [_PATH.sub(lambda found: near(found[0]), one) for one in parts[::2]]
    return "".join(parts)
