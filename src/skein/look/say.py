"""One sentence with its state: how a command ended, and what belongs to it."""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from skein.look.screen import BEGINS, STATE, STATES, Screen, columns_of, one_line, out

_NEXT = re.compile(rf"(?:(.*:) )?({BEGINS}(?:.*(?:[^.]| \.))?)")  # not a sentence with its point
_RETURNED = re.compile(r"(returned [^:]+:) (.*)", re.DOTALL)


@dataclass(frozen=True)
class Told:
    """A value that the person came for: its label is dim, the value is not."""

    label: str
    value: str


@dataclass(frozen=True)
class Next:
    """The command to run next, and what it is for: in every view the form of `Screen.next`."""

    why: str
    command: str


Below = str | Told | Next


def told(text: str) -> str | Told:
    """`returned total: 30` as a label and its value; another text as it is."""
    found = _RETURNED.fullmatch(text)
    return Told(found[1], found[2]) if found else text


def lower(text: str) -> str:
    """A sentence of the code as a part of a line: no capital at its start, no point at its end.
    A name in capitals stays."""
    first = text[:1] if text[1:2].isupper() else text[:1].lower()
    return first + text[1:].removesuffix(".")


def label(text: str) -> str:
    """What a command is for, as every view says it: one part of a line, in lower case."""
    return "; ".join(lower(one) for one in text.split(". "))


def next_in(text: str) -> Next | None:
    """The command with which the text ends, or which it is."""
    found = _NEXT.fullmatch(text)
    return Next(found[1] or "", found[2]) if found else None


def say(
    word: str,
    text: str,
    below: Sequence[str] = (),
    *,
    screen: Screen | None = None,
    indent: int = STATE,
) -> None:
    """`ok  exported 1 file to out`, with dim lines `below` it. Where nobody reads along it is
    the sentence alone, so its words must say how the command ended. `indent` is the column in
    which the rows above it begin, when a word of a state there is longer than usual."""
    on = screen or out()
    if on.person:
        on.write("\n".join(sentence(on, word, text, below, indent)))
    else:
        on.write("\n".join([text, *(f"  {line}" for line in below)]))


def done(word: str, text: str) -> None:
    """What the command did, when that is its one line or its last one: the result, so its word is
    bold. A program gets the sentence alone."""
    on = out()
    if on.person:
        ended(on, word, text)
    else:
        on.write(text)


def heading(
    screen: Screen, title: str, facts: str | Sequence[str] = (), group: bool = False
) -> list[str]:
    """A title and dim facts beside its last line, or below it when the terminal is too narrow.
    Several facts that have no room beside each other stand each on a line of its own. `group`: the
    title stands over others, so a dim rule goes below it."""
    lines = _title(screen, title, facts)
    return [*lines, screen.paint("─" * screen.measure, "dim")] if group else lines


def _title(screen: Screen, title: str, facts: str | Sequence[str]) -> list[str]:
    parts = [one_line(one) for one in ([facts] if isinstance(facts, str) else facts)]
    title, text = one_line(title), ", ".join(part for part in parts if part)
    *_, last = lines = screen.wrap(title, 0, wide=True)
    names = [screen.paint(line, "heading") for line in lines]
    if not text:
        return names
    if screen.width is None or columns_of(last) + 2 + columns_of(text) <= screen.width:
        return [*names[:-1], f"{names[-1]}  {screen.paint(text, 'dim')}"]
    if columns_of(text) > screen.width:
        text = ",\n".join(part for part in parts if part)
    return [*names, *(screen.paint(line, "dim") for line in screen.wrap(text, 0, wide=True))]


def sentence(
    screen: Screen, word: str, text: str, below: Sequence[str] = (), indent: int = STATE
) -> list[str]:
    """The state, the text beside it, and dim lines under it. Nothing is cut."""
    lines = _beside(screen, word, screen.state(word), text, indent)
    return lines + [line for one in below for line in screen.under(one, indent)]


def end_lines(
    screen: Screen, word: str, text: str, more: Sequence[Below] = (), indent: int = STATE
) -> list[str]:
    """How the whole ended: `sentence` with its word in bold. No other word of a state that has a
    colour is bold, so this is the line that a person sees first."""
    lines = _beside(screen, word, result_word(screen, word), text, indent)
    return lines + [line for one in more for line in below(screen, one, indent)]


def result_word(screen: Screen, word: str) -> str:
    """The word that says how the whole ended: bold, in its colour if it has one."""
    coloured = STATES.get(word) in ("ok", "waiting", "failed")
    return screen.paint(screen.state(word) if coloured else word, "look")


def ended(
    screen: Screen, word: str, text: str, more: Sequence[Below] = (), indent: int = STATE
) -> None:
    """Write `end_lines` for a person, as a group of its own."""
    screen.gap()
    screen.write("\n".join(end_lines(screen, word, text, more, indent)))


def below(screen: Screen, one: Below, indent: int = STATE) -> list[str]:
    """What stands under a sentence, in the column of its text."""
    space = " " * indent
    if isinstance(one, Next):
        return screen.next(label(one.why), one.command, indent)
    if isinstance(one, str):
        return screen.under(one, indent)
    lines, left = [], len(one.label)
    for line in screen.wrap(one_line(f"{one.label} {one.value}"), indent):
        dim = max(min(left, len(line)), 0)
        lines.append(space + screen.paint(line[:dim], "dim") + line[dim:])
        left -= len(line) + 1  # the space at which the line ended
    return lines


def _beside(screen: Screen, word: str, shown: str, text: str, indent: int) -> list[str]:
    first, *rest = screen.wrap(text, indent)
    space = " " * max(indent - len(word), 1)
    return [shown + space + first, *(" " * indent + line for line in rest)]
