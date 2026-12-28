"""Where an output goes: whether it is a terminal, how wide it is, and whether it shows colour.

This is the only module with an escape code, and the only one that asks for a terminal. The
colours are named ones of the terminal, so each person sees them in their own scheme. The order is
quiet: bold for what matters, dim for the rest, colour only on the word of a state.

Much of what is shown comes from others: the error of a server, a file name, a value. `one_line`
takes the control characters out of such a text, and each function here and in `say` calls it.
`Screen.write` lets only the codes of `STYLES` through, whatever it is given. Where a program
reads, it writes a control character in a visible form; `write_codes` writes a text as it is. A
command writes with `emit` and `json_text` where it does not write on a `Screen`."""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import unicodedata
import weakref
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TextIO

from skein.look.command import command as as_started
from skein.look.command import in_ci

COLORS = ("auto", "always", "never")
STYLES = {
    "ok": "32",  # green
    "waiting": "33",  # yellow
    "failed": "31",  # red
    "heading": "1",  # bold, as all that matters
    "name": "1",  # the name of a flow, a command to type
    "look": "1",  # a word that a person must look at
    "head": "2",  # dim: the head of a table
    "dim": "2",
}
# The word of a state, and its style. Only these six words have a colour.
# Of the others, what a person must look at is bold; a word that is not here is as it is.
STATES = {
    "ok": "ok",
    "passed": "ok",
    "waiting": "waiting",
    "paused": "waiting",
    "warning": "waiting",
    "failed": "failed",
    **dict.fromkeys(("missing", "interrupted", "changed", "extra"), "look"),
    "skipped": "dim",
    "kept": "dim",
}
CODE = re.compile("\x1b\\[[0-9;]*m")  # what `paint` puts around a text
OWN = re.compile(f"(\x1b\\[(?:0|{'|'.join(sorted({*STYLES.values()}))})m)")  # just these
STATE = 9  # columns of the word of a state, with the gap after it
CLEAR = "\x1b[0K"  # the rest of the line; a GitLab section starts and ends with it
NARROWEST = 20  # columns; a terminal that says less is taken as this wide
WIDTH = 80  # of a terminal that does not say its width
HEIGHT = 24  # lines of a terminal that does not say its height
FARTHEST = 80  # the last column of a text and of a time: a longer line is hard to read
NARROW = 60  # columns; below it a row has its state and its time, and its texts stand under it

# A command in a sentence: behind a colon up to the end; elsewhere its first words and options. An
# option and its value belong together too.
# How a command to copy begins.
BEGINS = r"(?:skein [a-z<-]|uv (?:run|add|sync|lock)\b|python -m skein\.)"
COMMAND = re.compile(
    rf"(?<=: ){BEGINS}.*$"
    r"|\b(?:uv run )?skein(?: (?:list|once|config|image|runs|migrate|trigger))? [a-z]+"
    r"(?: (?:--[a-z-]+|<[^>]+>))*"
    r"|\buv (?:run|add|sync|lock)\b(?: (?:--[a-z-]+|\"[^\"]+\"|<[^>]+>))*"
    r"|--[a-z-]+ [\w<>.]+=\S+"
)
TIED = "\N{NO-BREAK SPACE}"  # `one_line` leaves none in a text
AT_END = re.compile(rf"(?<=: ){BEGINS}.*[^.]$")  # a command that ends a sentence, without a point
# What makes more of a line than one command, but for `<name>` and the `]>=` of a requirement.
SHELL = re.compile(r"^(?:<[\w -]+>(?= --|$)|\]>=|[^;|&$`()\\<>])*+[;|&$`()\\<>]")
BREAKS = "/_-.,:"  # a word that is longer than its line goes on behind one of these
# A word as a shell reads it: a space in quotes or behind a backslash does not end it.
WORD = r"""(?:\$'(?:\\.|[^'\\])*'|\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^ '"\\])+"""
# Words of some languages and joined emoji need these two, so they stay in a text.
JOINERS = "\u200c\u200d"
_TURNS = r"\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff"
# What moves the cursor, hides a text or turns its direction. A line end and a tab stay.
_HIDDEN = re.compile(rf"[\x00-\x08\x0b-\x1f\x7f-\x9f{_TURNS}]")
_IN_JSON = re.compile(rf"[\x7f-\x9f{_TURNS}]")  # what `json.dumps` leaves as it is

Part = tuple[int, int]  # where a part of a text begins and ends

_chosen = "auto"
# What a person sees above the next line of a stream: "" (nothing, or an empty line), "text", or
# "group": a group that has ended.
_last: weakref.WeakKeyDictionary[TextIO, str] = weakref.WeakKeyDictionary()


def _above(stream: TextIO) -> str:
    try:
        return _last.get(stream, "")
    except TypeError:  # a stream that cannot be a key
        return ""


def _stands(stream: TextIO, what: str) -> None:
    """The output and the error stream of a terminal are one page."""
    both = (sys.stdout, sys.stderr)
    for one in both if any(stream is each for each in both) else (stream,):
        with contextlib.suppress(TypeError):
            _last[one] = what


def set_color(choice: str = "auto", plain: bool = False) -> None:
    """What `--color` says, for every output of this process. `plain`: the command writes JSON,
    so `auto` shows no colour."""
    global _chosen
    if choice not in COLORS:
        raise ValueError(f"color is one of {', '.join(COLORS)}, not {choice!r}")
    _chosen = "never" if plain and choice == "auto" else choice


def is_terminal(stream: object) -> bool:
    """Whether a person sees the stream as it is written."""
    try:
        return bool(getattr(stream, "isatty", lambda: False)())
    except ValueError:  # it is closed
        return False


def height_of(stream: object) -> int:
    """The lines of a terminal."""
    try:
        return os.get_terminal_size(stream.fileno()).lines or HEIGHT  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return HEIGHT


def shows_color(terminal: bool, environ: Mapping[str, str], choice: str = "auto") -> bool:
    """`always` and `never` are what the person says. With `auto` a terminal shows colour, but
    not with `NO_COLOR` or `TERM=dumb`, and a CI job only when it says so with `FORCE_COLOR`."""
    if choice != "auto":
        return choice == "always"
    if "NO_COLOR" in environ or environ.get("TERM") == "dumb":
        return False
    if in_ci(environ):
        return environ.get("FORCE_COLOR", "").lower() not in ("", "0", "false")
    return terminal


def width_of(stream: object, environ: Mapping[str, str]) -> int:
    """The columns of a terminal: `COLUMNS`, else what the terminal says, else 80."""
    given = environ.get("COLUMNS", "")
    if given.isdigit() and int(given) > 0:
        return max(int(given), NARROWEST)
    try:
        columns = os.get_terminal_size(stream.fileno()).columns  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        columns = 0
    return max(columns, NARROWEST) if columns else WIDTH


@dataclass(frozen=True)
class Screen:
    """A stream, and how to write on it. `width` is None when it is not a terminal: nothing is
    cut or wrapped there. `person`: the layout for a person, with the state first and lined-up
    columns; else a program may read the lines, and they are those of every version."""

    stream: TextIO
    color: bool = False
    person: bool = False
    moves: bool = False  # whether lines may be written over
    width: int | None = None
    height: int = HEIGHT

    @classmethod
    def of(cls, stream: TextIO, environ: Mapping[str, str] | None = None) -> Screen:
        env = os.environ if environ is None else environ
        terminal = is_terminal(stream) and not in_ci(env)
        color = shows_color(terminal, env, _chosen)
        return cls(
            stream,
            color,
            terminal or color,
            terminal and env.get("TERM") != "dumb",
            width_of(stream, env) if terminal else None,
            height_of(stream) if terminal else HEIGHT,
        )

    @property
    def measure(self) -> int:
        """The column at which a text and the times of a view end: the last one, or that at 80."""
        return min(WIDTH if self.width is None else self.width, FARTHEST)

    @property
    def narrow(self) -> bool:
        return self.width is not None and self.width < NARROW

    def paint(self, text: str, style: str | None) -> str:
        """The text in one of `STYLES`; as it is without colour or without a style."""
        if not self.color or not style or not text:
            return text
        return f"\x1b[{STYLES[style]}m{text}\x1b[0m"

    def state(self, word: str) -> str:
        """A state is always its word; the colour stands beside it."""
        return self.paint(word, STATES.get(word))

    def write(self, text: str = "") -> None:
        """One line, or several. For a person only with the codes of `STYLES`; for a program
        with each control character in a visible form."""
        write_codes(self, only_styles(text) if self.person else visible(text))

    def gap(self) -> None:
        """For a person: one empty line before the next group, unless it is there already or
        nothing stands above."""
        if self.person and _above(self.stream):
            self.write()

    def end_group(self) -> None:
        """What was written last is a group of its own: what comes next begins another one."""
        if self.person:
            _stands(self.stream, "group")

    def fit(self, text: str, used: int = 0) -> str:
        """The text on one line, cut with an ellipsis at the width of the terminal. `used` columns
        are taken by what stands before it."""
        if self.width is None:
            return one_line(text) if self.person else text
        return cut_words(one_line(text), self.width - used)

    def wrap(self, text: str, indent: int = STATE, wide: bool = False) -> list[str]:
        """The text, going on in the next line at the width of the terminal and at column 80 at
        most: nothing is cut. `wide`: a path or a log, which has all of the terminal. The lines
        come without the indent, for which they leave room. A command that a person copies stays
        whole, on a line of its own when it does not fit behind its sentence."""
        if self.width is None:
            return [one_line(text)]
        room = max((self.width if wide else self.measure) - indent, 10)
        return [line for part in text.split("\n") for line in fold(part, room)]

    def under(self, text: str, indent: int = STATE) -> list[str]:
        """A second line: dim, below what stands beside the state. A command that ends it is what
        a person copies, so it is not dim."""
        said, text = text, one_line(text)  # of the same length
        found = AT_END.search(text)
        if found is None or SHELL.search(found[0]):  # an error of others is no command to copy
            return [" " * indent + self.paint(line, "dim") for line in self.wrap(text, indent)]
        return self.next(text[: found.start()].rstrip(), said[found.start() :], indent)

    def next(self, why: str, command: str, indent: int = STATE) -> list[str]:
        """The one form of a command to run next: what it is for, dim, and the command behind it,
        plain; the command stands on a line of its own only when it does not fit."""
        why, command = one_line(why), one_line(_visible(self._copied(command)))
        if not why:
            return self.command(command, indent)
        *_, last = said = self.wrap(why, indent)
        lines = [" " * indent + self.paint(line, "dim") for line in said]
        if self.width is None or indent + columns_of(f"{last} {command}") <= self.width:
            lines[-1] += f" {command}"
            return lines
        return [*lines, *self.command(command, indent)]

    def _copied(self, command: str) -> str:
        """For a person the command as it was started; a program reads it as it is."""
        return as_started(command) if self.person else command

    def command(self, text: str, indent: int = STATE) -> list[str]:
        """A command to copy, alone on its line. Without room in the column of the text it stands
        at the first column, below an empty line; without room there too, it goes on in the next
        line behind a `\\` that a shell reads: before an option, and before any other word only when
        a line is still too wide. It is never broken inside quotes."""
        text = one_line(_visible(self._copied(text)))
        if self.width is None or indent + columns_of(text) <= self.width:
            return [" " * indent + text]
        return ["", *_broken(text, self.width)]

    def dim_parts(self, lines: Sequence[str], text: str, parts: Sequence[Part]) -> list[str]:
        """The lines into which `text` was folded, with these parts of the text dim."""
        found, at = [], 0
        for line in lines:
            begins = text.index(line, at)
            at = begins + len(line)
            shown = line
            for start, end in reversed(parts):
                first, last = max(start - begins, 0), min(end - begins, len(line))
                if first < last:
                    shown = shown[:first] + self.paint(line[first:last], "dim") + shown[last:]
            found.append(shown)
        return found

    def erase(self, lines: int, empty: bool = False) -> None:
        """Take away the last lines, to write others in their place. Only when `moves`. `empty`:
        an empty line stands above them."""
        if self.moves and lines:
            self.stream.write(f"\x1b[{lines}A\r\x1b[0J")
            self.stream.flush()
            _stands(self.stream, "" if empty else "text")


def _visible(command: str) -> str:
    """The command with each word that has a tab, a line end or another control character in
    quotes written as `$'...'`: a space in its place would change what is copied."""
    if command.isprintable():
        return command
    return re.sub(r"""(?:\\.|'[^']*'|"(?:\\.|[^"\\])*"|[^\s'"\\])+""", _escaped, command)


def _escaped(found: re.Match[str]) -> str:
    word = found[0]
    if word.isprintable() or not ("'" in word or '"' in word):
        return word
    value = ""
    for single, double, behind, bare in re.findall(
        r"""'([^']*)'|"((?:\\.|[^"\\])*)"|\\(.)|([^'"\\]+)""", word
    ):
        value += single + re.sub(r'\\([$`"\\])', r"\1", double) + behind + bare
    return f"$'{''.join(map(_escape, value))}'"


def _escape(char: str) -> str:
    if named := {"\\": "\\\\", "'": "\\'", "\t": "\\t", "\n": "\\n", "\r": "\\r"}.get(char):
        return named
    if char.isprintable():
        return char
    return f"\\x{ord(char):02x}" if ord(char) < 128 else f"\\U{ord(char):08x}"


def _broken(text: str, width: int) -> list[str]:
    """The lines of a command of at most `width` columns. A word that is wider stays behind the
    word before it: a line of its own would not hold it either. A text with a quote that is not
    closed is not broken: nobody knows where its words end."""
    if not re.fullmatch(rf" *(?:{WORD}(?: +|$))*", text):
        return [text]
    groups: list[list[str]] = []
    for word in re.findall(WORD, text):
        if not groups or re.match("--[a-z]", word):  # an option and what belongs to it
            groups.append([])
        groups[-1].append(word)
    lines: list[str] = []
    line = ""
    for number, group in enumerate(groups, 1):
        behind = 2 if number < len(groups) else 0  # a `\\` may have to stand there
        whole = " ".join(group)
        fits = columns_of(whole) + (2 if number > 1 else 0) + behind <= width
        parts = [whole] if fits else group
        if not fits and line:  # it begins its own line, then goes on between its words
            lines.append(f"{line} \\")
            line = ""
        for at, part in enumerate(parts, 1):
            after = behind if at == len(parts) else 2
            if not line:
                line = f"  {part}" if lines else part
            elif columns_of(f"{line} {part}") + after <= width or columns_of(part) + 2 > width:
                line += f" {part}"
            else:
                lines.append(f"{line} \\")
                line = f"  {part}"
    return [*lines, line]


def out() -> Screen:
    """The output, as `sys.stdout` is now."""
    return Screen.of(sys.stdout)


def err() -> Screen:
    """The error stream, as `sys.stderr` is now."""
    return Screen.of(sys.stderr)


def write_codes(screen: Screen, text: str) -> None:
    """Write a text as it is. Only for text of the core itself, such as the mark of a section,
    and for what a step prints where a program reads it."""
    if screen.person:
        if text and _above(screen.stream) == "group":
            screen.stream.write("\n")
        _stands(screen.stream, "text" if text and not text.endswith("\n") else "")
    screen.stream.write(text + "\n")
    screen.stream.flush()


def only_styles(text: str) -> str:
    """The text with its line ends and the codes of `paint`, and with no other control
    character."""
    parts = OWN.split(text)  # each second one is a code
    parts[::2] = ["\n".join(map(one_line, part.split("\n"))) for part in parts[::2]]
    return "".join(parts)


def columns_of(text: str) -> int:
    """How many columns a text takes: a wide character takes two, a combining one none."""
    if text.isascii():
        return len(text)
    return sum(
        0
        if unicodedata.combining(c) or c in JOINERS
        else 2
        if unicodedata.east_asian_width(c) in "WF"
        else 1
        for c in text
    )


def one_line(text: str) -> str:
    """The text without line ends and other control characters: a value cannot move the cursor."""
    return "".join(c if c.isprintable() or c in JOINERS else " " for c in text)


def visible(text: str) -> str:
    """The text with its lines, and with each other control character as `\\x1b` or `\\u202e`."""

    def written(found: re.Match[str]) -> str:
        char, code = found[0], ord(found[0])
        named = {"\r": "\\r"}.get(char)
        return named or (f"\\x{code:02x}" if code < 256 else f"\\u{code:04x}")

    return _HIDDEN.sub(written, text.replace("\r\n", "\n"))


def emit(text: str = "", *, end: str = "\n", file: TextIO | None = None) -> None:
    """`print` for a line of a command: a text of others cannot reach the terminal in it."""
    print(visible(text), end=end, file=file)


def json_text(data: Any, **options: Any) -> str:
    """`json.dumps` that also escapes what it would leave: DEL, C1, U+2028, U+2029, the signs of
    direction and half a surrogate pair. They stand in strings only, so no value changes."""
    return _IN_JSON.sub(lambda found: f"\\u{ord(found[0]):04x}", json.dumps(data, **options))


def fold(text: str, room: int) -> list[str]:
    """The text in lines of at most `room` columns. It goes on between two words, and the last line
    has two at least when the one before it can spare one. A longer word goes on behind a mark such
    as `/`. Only a command stays whole."""
    whole = COMMAND.sub(lambda found: found[0].replace(" ", TIED), one_line(text))
    lines: list[str] = []
    line, gap, broken = "", "", False  # the space before the line; whether it begins inside a word
    for word in re.findall(" *[^ ]+", whole):
        if columns_of(line + word) > room and line:
            lines.append(line)
            gap = " " * (len(word) - len(word.lstrip(" ")))
            line, word, broken = "", word.lstrip(" "), False
        while columns_of(word) > room and TIED not in word:
            head = _head(word, room)
            lines.append(head)
            word, broken = word[len(head) :], True
        line += word
    if lines and not broken and " " not in line:
        lines[-1], line = _spare(lines[-1], gap, line, room)
    return [one.replace(TIED, " ") for one in (*lines, line)]


def _spare(before: str, gap: str, last: str, room: int) -> tuple[str, str]:
    """The last two lines of a text: a word that is alone in the last one gets another one from
    the line before, which keeps two or more. A command moves nothing and is not moved."""
    kept, _, word = before.rpartition(" ")
    kept, both = kept.rstrip(" "), f"{word}{gap}{last}"
    if TIED in both or " " not in kept.lstrip(" ") or columns_of(both) > room:
        return before, last
    return kept, both


def _head(word: str, columns: int) -> str:
    """The part of a long word that has room, up to a mark in its second half if there is one."""
    end = taken = 0
    for char in word:
        taken += columns_of(char)
        if taken > columns:
            break
        end += 1
    end = max(end, 1)
    marks = [at + 1 for at in range(end // 2, end) if word[at] in BREAKS]
    return word[: marks[-1] if marks else end]


def cut_middle(text: str, columns: int) -> str:
    """The text in at most that many columns, without its middle: both ends say what it is."""
    if columns_of(text) <= columns or columns < 3:
        return cut(text, columns)
    tail = ""
    for char in reversed(text):
        if columns_of(char + tail) > columns // 2:
            break
        tail = char + tail
    head, room = "", columns - columns_of(tail) - 1
    for char in text:
        if columns_of(head + char) > room:
            break
        head += char
    return f"{head}…{tail}"


def cut(text: str, columns: int) -> str:
    """The text in at most that many columns; what is cut ends with an ellipsis."""
    if columns_of(text) <= columns:
        return text
    if columns < 1:
        return ""
    if columns_of(text.rstrip()) <= columns:  # only the space behind it is too much
        return text.rstrip()
    kept = ""
    taken = 0
    for char in text:
        taken += columns_of(char)
        if taken > columns - 1:
            break
        kept += char
    return kept.rstrip() + "…"


def cut_words(text: str, columns: int) -> str:
    """`cut`, between two words. A word that is most of what is left is cut itself."""
    shown = cut(text, columns)
    kept = shown[:-1]
    if shown == text.rstrip() or not kept or text[len(kept)] == " ":
        return shown
    whole = kept.rpartition(" ")[0].rstrip()
    return whole + "…" if columns_of(whole) * 2 >= columns_of(kept) else shown


def plain(text: str) -> str:
    """The text without what `paint` put around its parts."""
    return CODE.sub("", text)


def at_end(line: str, text: str, end: int) -> str:
    """A line, which may have colours, and `text` behind it, ending at the column `end`."""
    taken = columns_of(plain(line)) + columns_of(plain(text))
    return line + " " * max(end - taken, 2) + text
