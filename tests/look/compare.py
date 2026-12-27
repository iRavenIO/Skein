"""What differs between the answer of before and that of today, and which row of `changes.md`
allows it."""

from __future__ import annotations

import difflib
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from skein.look.codes import FAILURES
from tests.look.capture import Answer

CHANGES = Path(__file__).parent / "changes.md"
ROW = re.compile(r"(?m)^\| `([a-z-]+)` \|")
CODE = r"(?: \([A-Z]\d{3}\))?"


def rows() -> list[str]:
    """The names of the rows of `changes.md`."""
    return ROW.findall(CHANGES.read_text(encoding="utf-8"))


@dataclass(frozen=True)
class Difference:
    """One line that went or came."""

    sign: str  # `-` or `+`
    stream: str  # `out` or `err`
    text: str

    def __str__(self) -> str:
        return f"{self.sign} {self.stream}: {self.text}"


def differences(before: Answer, now: Answer) -> Iterator[Difference]:
    for stream, old, new in (("out", before.out, now.out), ("err", before.err, now.err)):
        for line in difflib.ndiff(old.splitlines(), new.splitlines()):
            if line[0] in "-+":
                yield Difference(line[0], stream, line[2:])


def failures(text: str) -> list[tuple[str, str, str]]:
    """The failures in three lines: the last two are indented by two spaces."""
    lines = text.splitlines()
    return [
        (a, b, c)
        for a, b, c in zip(lines, lines[1:], lines[2:], strict=False)
        if a[:1].strip() and re.match(r"  \S", b) and re.match(r"  \S", c)
    ]


def _said(before: Answer) -> set[str]:
    return {line for line in (before.out + before.err).splitlines() if line.strip()}


def _failure(one: Difference, before: Answer, now: Answer) -> bool:
    """The sentence of today is in the first line, with its code, on the error stream."""
    said = _said(before)
    kept = [f for f in failures(now.err) if re.sub(CODE + "$", "", f[0]) in said or f[0] in said]
    if one.sign == "+":
        return one.stream == "err" and any(one.text in found for found in kept)
    text = one.text.strip()
    return any(
        re.fullmatch(re.escape(text) + CODE, found[0]) or text in found[1] or text == found[2][2:]
        for found in kept
    )


def _usage(one: Difference, before: Answer, now: Answer) -> bool:
    """The list of the options before a mistake in the arguments."""
    usage = before.err.partition(": error: ")[0].rpartition("\n")[0] if not before.out else ""
    return (
        one.sign == "-"
        and one.stream == "err"
        and before.err.startswith("usage: ")
        and one.text in usage.splitlines()
    )


def _help(one: Difference, before: Answer, now: Answer) -> bool:
    """A help has sentences now. Every option, choice and argument of before is still in it."""

    def of(text: str) -> set[str]:
        return set(re.findall(r"--[a-z-]+|[a-z]+(?=[,}\n])", text.partition("\n\n")[0]))

    helps = before.out.startswith("usage: ") and now.out.startswith("usage: ")
    return helps and of(before.out) <= set(re.findall(r"--[a-z-]+|[a-z]+", now.out))


def _command_added(one: Difference, before: Answer, now: Answer) -> bool:
    """The list of the commands in the refusal of a word has those that came since."""
    old, new = (re.findall(r"choose from ([^)]*)\)", answer.err) for answer in (before, now))
    if not (old and new and one.stream == "err"):
        return False
    return set(old[0].split(", ")) < set(new[0].split(", "))


def _bare(one: Difference, before: Answer, now: Answer) -> bool:
    """`skein` alone: the first commands in place of a mistake in the arguments."""
    return "arguments are required: command\n" in before.err and now.out == "" == before.out


def _new(first: str) -> Callable[[Difference, Answer, Answer], bool]:
    """A failure that had no sentence before."""

    def rule(one: Difference, before: Answer, now: Answer) -> bool:
        found = [f for f in failures(now.err) if re.match(first, f[0])]
        return one.sign == "+" and one.stream == "err" and any(one.text in f for f in found)

    return rule


def _added(line: str) -> Callable[[Difference, Answer, Answer], bool]:
    """A line for people that was not there before."""

    def rule(one: Difference, before: Answer, now: Answer) -> bool:
        # With `run --json` the lines for people are on the error stream.
        return one.sign == "+" and re.fullmatch(line, one.text) is not None

    return rule


def _said_as(old: str, new: str) -> Callable[[Difference, Answer, Answer], bool]:
    """A sentence of before in other words."""

    def rule(one: Difference, before: Answer, now: Answer) -> bool:
        text = one.text.strip()
        return re.fullmatch(old if one.sign == "-" else new, text) is not None

    return rule


RULES: dict[str, Callable[[Difference, Answer, Answer], bool]] = {
    "see-runs": _said_as(
        r"(Check the run with skein runs|See skein runs)\.", r"See the runs with: skein runs"
    ),
    "lint-flow": _said_as(
        r"(lint takes a package folder; to check a flow use: |Run: )skein check .+",
        r"lint takes a package folder, not a flow file|Check the flow with: skein check .+"
        r"|A package is a folder with a pyproject\.toml\.",
    ),
    "input-form": _said_as(
        r"skein(?: \w+)?: error: --input must be k=v( or k=@file)?",
        r"skein(?: \w+)?: error: --input must be name=value( or name=@file)?"
        r"|The text before the = is the name of the input\.|See what it takes: skein \w+ --help",
    ),
    "failure": _failure,
    "bare": _bare,
    "usage": _usage,
    "help": _help,
    "command-added": _command_added,
    "pages": _new(r"skein docs: .* differs from the package in \d+ pages?$"),
    "package-error": _new(r"skein \w+: \w+Error: "),
    "line-end": _added(
        r"line \d+: (ok|failed|skipped|otherwise|cached|once) in <n> s( \[[\d:]+\])?"
    ),
    "run-failed": _new(rf"<folder>/.+: ({'|'.join(FAILURES)}): "),
    "log-file": _added(r" +log file: <folder>/.+/step\.log"),
    "go-on": _added(r"waiting at line \d+; continue: skein resume <run \d+>"),
}


def named(before: Answer, now: Answer) -> tuple[set[str], list[str]]:
    """The rows that allow the differences, and the differences that no row allows."""
    used: set[str] = set()
    rest: list[str] = []
    for one in differences(before, now):
        row = next((name for name, rule in RULES.items() if rule(one, before, now)), None)
        if row is None:
            rest.append(str(one))
        else:
            used.add(row)
    return used, rest
