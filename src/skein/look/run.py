"""The view of a run for a person: what is done, what goes on now, and what waits.

A line that has ended stays. Below it stand the lines that run or wait now; in a terminal they
are written over when something changes. The lines that a `RUN` line started stand under it: they
are written over too until that line has ended, so that its time can stand above them. Where
lines cannot be written over, each change is a line of its own."""

from __future__ import annotations

import re
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from skein.look.say import Below, ended, heading, say
from skein.look.screen import (
    STATE,
    WIDTH,
    Screen,
    at_end,
    columns_of,
    cut,
    cut_middle,
    fold,
    one_line,
    plain,
)
from skein.look.trace import HEAD, Raised, Where, where

GAP = "  "  # between two columns
TIME = 7  # columns of a time under 1000 seconds: `120.5 s`
FREE = 3  # columns at least between a sentence and the times
SHORT = 20  # columns of a sentence; with less it begins below its line
DEEPER = 2  # columns that a line which a RUN line started stands further in
ONCE = "try 1 failed: "  # how the note about the first try begins
INSTEAD = "failed, so this is done instead: "  # and that about an OTHERWISE
SAID = 3  # lines of a note; the log has the rest
TRIED = re.compile(r"try \d+ failed: ")  # how the note about a failed try begins
SHOWN = 8  # rows of lines that run or wait; the rest is a number


@dataclass(frozen=True)
class Row:
    """A line of the flow that runs. Two passes of one line have different keys: the first part is
    the frame, and that of a pass begins with the frame of its caller."""

    key: tuple[str, int]
    number: int
    scenario: str  # with the number of its pass; empty for the lines at the top of a flow
    text: str
    runs: bool = False  # a RUN line: it starts others
    typed: bool = False  # the line of `skein step`: nobody saw a file in which it has a number


@dataclass(eq=False)
class _Live:
    row: Row
    word: str = "running"
    notes: list[str] = field(default_factory=list)
    below: str = ""  # the dim line under it
    parent: _Live | None = None  # the RUN line that started it
    done: list[str] = field(default_factory=list)  # what it started and has ended, as lines
    stays: bool = False  # it had no room above its lines, so it was written as a line that stays
    raised: int | None = None  # the note at which the message of the last traceback begins

    @property
    def depth(self) -> int:
        return self.parent.depth + 1 if self.parent is not None else 0


@dataclass
class RunView:
    screen: Screen
    live: dict[tuple[str, int], _Live] = field(default_factory=dict)
    digits: int = 1  # of the highest number of a line
    end_at: int = WIDTH  # the column at which the times end
    began: float = field(default_factory=time.monotonic)
    drawn: int = 0  # rows on the screen that are written over
    lines: set[int] = field(default_factory=set)  # the numbers of the lines that are done
    stays: bool = False  # whether something stays below the heading
    held: str = ""  # why the last line failed; the failure below the result may say the same
    root: Path = field(default_factory=Path.cwd)  # of the project
    place_above: bool = False  # the last note of no row is the place of a traceback

    def begin(
        self, title: str, facts: str, rows: Iterable[Row], before: Iterable[int] = ()
    ) -> None:
        """The heading, and what the columns of the rows need. `before`: the lines that were done
        in an earlier process of this run."""
        known = list(rows)
        self.lines |= set(before)
        self.digits = max((len(str(row.number)) for row in known), default=self.digits)
        # A pass has a number of its own behind its name, and stands further in.
        self.end_at = self.screen.measure
        if self.screen.width is None:
            longest = max(
                (columns_of(_whole(row)) + (6 if row.scenario else 0) for row in known), default=0
            )
            self.end_at = self._begins(0) + longest + len(GAP) + TIME
        self.began = time.monotonic()
        self.screen.gap()
        self._above([*heading(self.screen, title, facts), ""])

    def start(self, row: Row) -> None:
        self._goes_on()
        self.live[row.key] = self._of(row)
        self._changed(row.key)

    def keep(self, row: Row) -> None:
        """A line that is not run again: its result is that of an earlier process or run."""
        self.lines.add(row.number)
        rows = self._row(self._of(row), "kept", None, plain=True)
        self._above([self.screen.paint(line, "dim") for line in rows])

    def note(self, key: tuple[str, int] | None, text: str) -> None:
        """What a line says while it runs. It stands under the line when that has ended. The
        frames of a traceback are the place only."""
        if text.startswith(HEAD):
            place = where(text, self.root)
            if place is None:
                for line in text.split("\n"):
                    self._note_one(key, line)
                return
            text = place
        self._note_one(key, text)

    def _note_one(self, key: tuple[str, int] | None, text: str) -> None:
        found = self.live.get(key) if key is not None else None
        if found is None:  # of no row, such as the log of an engine that is a job
            named, self.place_above = self.place_above, isinstance(text, Where)
            self._above(self._note(Raised(text) if named else text))
            return
        if (tried := TRIED.match(text)) and found.raised is not None:
            self._said_once(found, text[tried.end() :])
        elif found.notes and isinstance(found.notes[-1], Where) and found.raised is not None:
            text = Raised(text)
        last = found.notes[-1] if found.notes else ""
        if text.startswith(INSTEAD):  # one fact in one sentence
            instead = text.removeprefix(INSTEAD)
            if last.startswith("try "):
                text = f"{found.notes.pop()}, so {instead}"
            else:
                text = f"failed, so {instead}"
        if text != last:  # said twice in a row, it stands once
            found.notes.append(text)
        if isinstance(text, Where):
            found.raised = len(found.notes)
        if self.screen.moves:
            found.below = text
            self._draw()

    def _said_once(self, found: _Live, message: str) -> None:
        """Take away the exception behind the last traceback when the note about the try, which
        comes next, has the same message. A traceback ends with an empty line."""
        said = found.notes[found.raised :]
        while said and not said[-1]:
            said.pop()
        if re.fullmatch(rf"[A-Za-z_][\w.]*: {re.escape(message)}", "\n".join(said)):
            del found.notes[found.raised :]
        found.raised = None

    def wait(self, row: Row, text: str) -> None:
        """The line waits; `text` says for how long."""
        self._goes_on()
        found = self.live.setdefault(row.key, self._of(row))
        new = found.word != "waiting"
        found.word, found.below = "waiting", text
        if self.screen.moves or new:
            self._changed(row.key)

    def end(self, row: Row, word: str, seconds: float | None) -> None:
        found = self.live.pop(row.key, None) or self._of(row)
        self.lines.add(row.number)
        notes, parent = list(found.notes), found.parent
        last = word == "failed" and notes and notes[-1].startswith(ONCE) and parent is None
        held = notes.pop() if last else ""
        lines = self._row(found, word, seconds)
        lines += [line for note in notes for line in self._note(note)]
        # What it started stands under it, unless it stands above already.
        lines += found.done
        if parent is not None and parent.row.key in self.live and self._holds(parent):
            parent.done += lines
            self._draw()
        else:
            self._above(lines)
        if held:
            self.held = held
            if self.screen.moves:
                self._draw()

    def close(self, failure: str = "") -> None:
        """The run has ended or waits: only a line that waits stays, and what is done below a RUN
        line that is not. `failure` is what the failure below the result says; a line that failed
        at its only try does not say it too."""
        if failure and failure.endswith(self.held.removeprefix(ONCE)):
            self.held = ""
        lines: list[str] = []
        for one in self.live.values():
            if one.done:  # the RUN line itself is not done, so it has no state
                lines += [*self._row(one, "", None), *one.done]
        waiting = self._waits(self.live.values(), above=bool(lines))
        self.live.clear()
        self._above([*lines, *waiting] if self.screen.moves else [])

    def say(self, word: str, text: str) -> None:
        """What a person must know beside the result."""
        say(word, text, screen=self.screen)

    def result(self, word: str, text: str, below: Sequence[Below] = ()) -> None:
        """How the run ended, and what belongs to it."""
        ended(self.screen, word, text, below)

    def _of(self, row: Row) -> _Live:
        """The row with the RUN line that started it: the nearest one whose frame it is in."""
        found = [
            one
            for one in self.live.values()
            if one.row.runs
            and one.row.key != row.key
            and f"{row.key[0]}/".startswith(f"{one.row.key[0]}/")
        ]
        nearest = max(reversed(found), key=lambda one: len(one.row.key[0]), default=None)
        return _Live(row, parent=nearest)

    def _holds(self, one: _Live) -> bool:
        """Whether what the line started can still be written over."""
        return self.screen.moves and not one.stays

    def _row(self, one: _Live, word: str, seconds: float | None, plain: bool = False) -> list[str]:
        """The state, the line, its sentence, which goes on under itself, and the time, whose column
        is free of all else. The name of the scenario stands behind the sentence, so that all
        sentences begin at one column. In a narrow terminal the sentence stands below the rest."""
        screen, row = self.screen, one.row
        begins = self._begins(one.depth)
        state = (word if plain else screen.state(word)) + " " * max(STATE - len(word), 1)
        number = f"line {row.number:>{self.digits}}{GAP}"
        deeper = " " * (DEEPER * one.depth)
        first = state + (" " * len(number) if row.typed else number) + deeper
        time = "" if seconds is None else time_of(seconds)
        if screen.width is None:
            name = GAP + screen.paint(row.scenario, "dim") if row.scenario else ""
            lines = [first + one_line(row.text) + name]
            return [at_end(lines[0], screen.paint(time, "dim"), self.end_at)] if time else lines
        # A line that runs leaves room for its time: its sentence does not change at the end.
        room = self.end_at - begins - FREE - max(TIME, len(time))
        if screen.narrow or room < SHORT:
            below = " " * STATE + deeper
            texts = self._sentence(row, max(self.end_at - len(below), 1), plain)
            return [with_time(screen, first.rstrip(), time), *(below + line for line in texts)]
        texts = self._sentence(row, room, plain)
        lines = [first + texts[0], *(" " * begins + line for line in texts[1:])]
        return [with_time(screen, lines[0], time), *lines[1:]]

    def _sentence(self, row: Row, room: int, plain: bool) -> list[str]:
        lines = fold(row.text, room)
        name = one_line(row.scenario)
        if not name:
            return lines
        dim = None if plain else "dim"
        if columns_of(lines[-1]) + len(GAP) + columns_of(name) <= room:
            return [*lines[:-1], lines[-1] + GAP + self.screen.paint(name, dim)]
        return [*lines, *(self.screen.paint(line, dim) for line in fold(name, room))]

    def _begins(self, depth: int) -> int:
        """The column in which the sentences begin."""
        return STATE + len("line ") + self.digits + len(GAP) + DEEPER * depth

    def _note(self, text: str) -> list[str]:
        """What a line said, in a few lines at most. Why it failed is always whole."""
        if isinstance(text, Where):
            return [self._below(text)]
        whole = isinstance(text, Raised) or text.startswith(("try ", "failed"))
        if self.screen.width is None or whole:
            return self.screen.under(text)
        room = self.screen.measure - STATE
        lines = fold(text, room)
        if len(lines) > SAID:
            lines = [*lines[: SAID - 1], cut(" ".join(lines[SAID - 1 :]), room)]
        return [" " * STATE + self.screen.paint(line, "dim") for line in lines]

    def _below(self, text: str) -> str:
        """The same while the line runs: one line, that of now."""
        width = self.screen.width
        if isinstance(text, Where) and width is not None:
            shown = cut_middle(one_line(text), width - STATE)
        else:
            shown = self.screen.fit(one_line(text), STATE)
        return " " * STATE + self.screen.paint(shown, "dim")

    def _changed(self, key: tuple[str, int]) -> None:
        if self.screen.moves:
            self._draw()
            return
        one = self.live[key]
        if one.word == "waiting":
            self.screen.gap()
        self.screen.write("\n".join(self._lines(one)))

    def _lines(self, one: _Live) -> list[str]:
        rows = self._row(one, one.word, None)
        if one.word == "waiting":  # the time at which it gives up is never cut
            return [*rows, *(self.screen.under(one.below) if one.below else [])]
        return [*rows, *([self._below(one.below)] * bool(one.below))]

    def _waits(self, rows: Iterable[_Live], above: bool = False) -> list[str]:
        """The lines that wait, after an empty line when something stands above them."""
        lines = [line for one in rows if one.word == "waiting" for line in self._lines(one)]
        return ["", *lines] if lines and (above or self.stays) else lines

    def _goes_on(self) -> None:
        """The run did not end with the line that failed: what that line said stays."""
        if self.held:
            self._above([])

    def _above(self, lines: Sequence[str]) -> None:
        """Write lines that stay, above those that run now."""
        self._erase()
        if self.held:
            lines, self.held = [*self._note(self.held), *lines], ""
        self._stay(lines)
        if self.screen.moves:
            self._draw()

    def _stay(self, lines: Sequence[str]) -> None:
        if lines:
            self.stays = lines[-1] != ""
            self.screen.write("\n".join(lines))

    def _erase(self) -> None:
        self.screen.erase(self.drawn, empty=not self.stays)
        self.drawn = 0

    def _draw(self) -> None:
        self._erase()
        room = max(self.screen.height - 2, 1)  # a terminal cannot write over what it scrolled away
        lines = self._now()
        if len(lines) > room:
            for one in self.live.values():
                if one.row.runs and one.word != "waiting" and (one.done or not one.stays):
                    above = [] if one.stays else self._row(one, one.word, None)
                    self._stay([*above, *one.done])
                    one.done, one.stays = [], True
            lines = self._now()[-room:]
        self.drawn = len(lines)
        if lines:
            self.screen.write("\n".join(lines))

    def _now(self) -> list[str]:
        """The lines that are written over: what runs, with what it started under it, then what
        waits."""
        lines = self._note(self.held) if self.held else []
        rows = [one for one in self.live.values() if not one.stays]
        started = [one for one in rows if one.row.runs]
        others = [one for one in rows if not one.row.runs]
        shown = others[-SHOWN:]

        def under(parent: _Live | None) -> None:
            for one in rows:
                above = one.parent if one.parent in rows else None
                if above is parent and one.word != "waiting" and (one in started or one in shown):
                    lines.extend([*self._lines(one), *one.done])
                    under(one)

        under(None)
        lines += self._waits(shown, above=bool(lines))
        if len(others) > SHOWN:
            lines.append(self._below(f"and {len(others) - SHOWN} more"))
        return lines


def with_time(screen: Screen, line: str, time: str) -> str:
    """The first line of a row with its time at the end of the view, if there is room for it."""
    if not time or columns_of(plain(line)) + len(GAP) + columns_of(time) > screen.measure:
        return line
    return at_end(line, screen.paint(time, "dim"), screen.measure)


def _whole(row: Row) -> str:
    """The sentence and the name behind it."""
    return one_line(row.text) + (GAP + one_line(row.scenario) if row.scenario else "")


def time_of(seconds: float) -> str:
    """0.4 s, 12 s, 3 min 5 s, 2 h 4 min."""
    if seconds < 9.95:
        return f"{seconds:.1f} s"
    whole = round(seconds)
    if whole < 60:
        return f"{whole} s"
    if whole < 3600:
        return f"{whole // 60} min {whole % 60} s"
    return f"{whole // 3600} h {whole % 3600 // 60} min"


def moment(at: datetime, short: bool = False) -> str:
    """26 December, 10:42, in the time of this computer; with the year when it is another one.
    `short`: 26 Dec 10:42, for a column of a table."""
    here = at.astimezone()
    year = f" {here.year}" if here.year != datetime.now().astimezone().year else ""
    if short:
        return f"{here.day} {_MONTHS[here.month - 1][:3]}{year} {here:%H:%M}"
    return f"{here.day} {_MONTHS[here.month - 1]}{year}, {here:%H:%M}"


_MONTHS = (
    "January", "February", "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
)  # fmt: skip
