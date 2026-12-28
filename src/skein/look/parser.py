"""The arguments of a command: a mistake in them is a failure in three lines."""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterator, Mapping, Sequence
from difflib import get_close_matches
from typing import Any, NoReturn

from skein.look.failures import COMMANDS, failure
from skein.look.say import lower
from skein.look.screen import COLORS, Screen, columns_of, err, out

# What the message of argparse has in it, and why that stops the command.
REASONS = (
    ("arguments are required", "The command cannot start without them."),
    ("one of the arguments", "The command cannot start without one of them."),
    ("invalid choice", "Only the words in the brackets have a meaning here."),
    ("unrecognized arguments", "The command has no argument or option of this name."),
    ("expected ", "The option needs a value after it."),
    ("invalid ", "The value has another form than the command reads."),
    ("ambiguous option", "More than one option starts like this."),
    ("must be name=", "The text before the = is the name of the input."),
    ("--driver must be", "The text before the = is the name of the driver."),
    ("cannot read", "The value of the input is the text of this file."),
    ("give a run id", "The command goes on with one run, or with every paused one."),
    ("give the position", "Lines and columns are counted from 1."),
)
HEADING = re.compile(r"^(usage:|[a-z ]+:$)")
OTHER = "The command cannot read its arguments."
NO_COMMAND = re.compile(r"argument command: invalid choice: '([^']*)'")
STACKED = 60  # columns; below it the text of an option stands under its name
WIDEST = 26  # columns of the names of a help; a longer one has its text below it


class Parser(argparse.ArgumentParser):
    """The parser of `skein`, of its commands and of the worker."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.color = False  # Python 3.14 would write escape codes of its own
        self.command = self.prog  # whose help says what is right; `skein run` once it is known
        # What only a person sees in a help. The commands in groups, each with its sentence, and
        # for an option, by its first name, the word for its value and its sentence.
        self.groups: Sequence[tuple[str, Mapping[str, str]]] = ()
        self.told: Mapping[str, tuple[str, str]] = {}

    def _match_arguments_partial(
        self, actions: Sequence[argparse.Action], arg_strings_pattern: str
    ) -> list[int]:
        """How many words each argument takes. Before an option, one that would take none waits
        for the words after it, as Python 3.12.7 does: on 3.11 it would count as empty."""
        counts: list[int] = super()._match_arguments_partial(actions, arg_strings_pattern)
        if arg_strings_pattern[sum(counts) :].startswith("O"):
            while counts and not counts[-1]:
                counts.pop()
        return counts

    def parse_known_args(  # type: ignore[override]
        self, args: Sequence[str] | None = None, namespace: argparse.Namespace | None = None
    ) -> tuple[argparse.Namespace, list[str]]:
        """A list that an option splits gets the words after the option too."""
        found, extras = super().parse_known_args(args, namespace)
        named = [one for one in self._actions if not one.option_strings]
        if not extras or not named or named[-1].nargs not in ("*", "+"):
            return found, extras
        end = extras.index("--") if "--" in extras else len(extras)
        if any(word.startswith("-") for word in extras[:end]):
            return found, extras
        more: list[Any] = []
        try:
            for word in [*extras[:end], *extras[end + 1 :]]:
                more.append(self._get_value(named[-1], word))
                self._check_value(named[-1], more[-1])
        except argparse.ArgumentError as mistake:
            self.error(str(mistake))
        setattr(found, named[-1].dest, [*getattr(found, named[-1].dest), *more])
        return found, []

    def add_color(self, default: str = argparse.SUPPRESS) -> None:
        """`--color`, unless a command package has an option of this name."""
        if "--color" not in self._option_string_actions:
            self.add_argument(
                "--color",
                choices=COLORS,
                default=default,
                metavar="WHEN",
                help="show colour: auto (in a terminal), always or never",
            )

    def format_help(self) -> str:
        """The help. A program reads the text of `argparse`; a person sees groups with a bold
        head, one line of usage and one column of texts."""
        screen = out()
        if screen.person:
            return "\n".join(self._help(screen)) + "\n"
        lines = super().format_help().split("\n")
        return "\n".join(HEADING.sub(lambda m: screen.paint(m[0], "heading"), x) for x in lines)

    def _help(self, screen: Screen) -> list[str]:
        named = [one for one in self._actions if not one.option_strings]
        nested = [one for one in named if isinstance(one, argparse._SubParsersAction)]
        needed = [self._name(one) for one in self._actions if one.option_strings and one.required]
        words = [self._name(one) for one in named if one not in nested]
        usage = " ".join([self.prog, "[options]", *needed, *words, *["<command>"] * bool(nested)])
        first, *rest = screen.wrap(f"usage: {usage}", 0)
        lines = [screen.paint("usage:", "heading") + first.removeprefix("usage:"), *rest]
        if self.description:
            lines += ["", *screen.wrap(self.description, 0)]
        groups = [group for one in nested for group in self._commands(one)]
        groups.append(("arguments", [self._told(one) for one in named if one not in nested]))
        groups.append(("options", [self._told(one) for one in self._actions if one.option_strings]))
        groups = [(title, rows) for title, rows in groups if rows]
        widest = max(
            columns_of(name) for _, rows in groups for name, _ in rows if len(name) <= WIDEST
        )
        for title, rows in groups:
            lines += ["", screen.paint(title, "heading")]
            for name, text in rows:
                lines += _row(screen, name, text, widest + 4)
        if nested:
            command = screen.under(f"see what one takes: {self.prog} <command> --help", 0)
            lines += ["", *command]
        return lines

    def _commands(
        self, action: argparse._SubParsersAction[Any]
    ) -> Iterator[tuple[str, list[tuple[str, str]]]]:
        """The commands in the groups of this parser, then those that are in none."""
        said = {one.dest: one.help or "" for one in action._choices_actions}
        left = dict.fromkeys(action.choices)
        for title, known in self.groups:
            yield title, [(name, text) for name, text in known.items() if name in left]
            left = {name: None for name in left if name not in known}
        title = "commands of packages" if self.groups else "commands"
        yield title, [(name, _part(said.get(name, ""))) for name in left]

    def _name(self, action: argparse.Action) -> str:
        """`--input INPUT`, `--wait [MODE]`, `flow`: the names and the word for the value."""
        first = action.option_strings[0] if action.option_strings else ""
        value = self.told.get(first or action.dest, ("", ""))[0]
        value = value or (action.metavar if isinstance(action.metavar, str) else action.dest)
        if not first:
            return f"[{value}]" if action.nargs in ("?", "*") else value
        if action.nargs == 0:
            return ", ".join(action.option_strings)
        value = value if action.metavar or first in self.told else value.upper()
        return f"{', '.join(action.option_strings)} " + (
            f"[{value}]" if action.nargs == "?" else value
        )

    def _told(self, action: argparse.Action) -> tuple[str, str]:
        first = action.option_strings[0] if action.option_strings else action.dest
        text = self.told.get(first, ("", ""))[1] or _part(action.help or "")
        if action.dest == "help":
            text = "show this help"
        choices = [str(one) for one in action.choices or ()]
        if choices and not all(one in text for one in choices):
            *most, last = choices
            text += f": {', '.join(most)} or {last}" if most else f": {last}"
        name = self._name(action)
        return name if action.option_strings else name.strip("[]"), text

    def error(self, message: str) -> NoReturn:
        screen = err()
        if screen.person:  # the name of the command stands in what to do
            if found := NO_COMMAND.match(message):
                self._no_command(found[1], screen)
            what = message
        else:
            what = f"{self.prog}: error: {message}"
        why = next((reason for part, reason in REASONS if part in message), OTHER)
        failure(what, why, f"See what it takes: {self.command} --help")
        self.exit(2)

    def _no_command(self, word: str, screen: Screen) -> NoReturn:
        """A word that is no command: the ones that come closest, and where all of them are."""
        known = [
            name
            for one in self._actions
            if isinstance(one, argparse._SubParsersAction)
            for name in one.choices
        ]
        close = get_close_matches(word, known, 3)
        closest = f"{COMMANDS}{'; '.join(close)}\n" if close else ""
        do = f"{closest}See all of them with: {self.prog} --help"
        failure(f"{word!r} is not a command of {self.prog}", "", do, screen=screen)
        self.exit(2)


def _part(text: str) -> str:
    """A help as a part of a line: `Check every flow. Runs nothing.` has one end only."""
    return "; ".join(lower(one) for one in text.split(". "))


def _row(screen: Screen, name: str, text: str, indent: int) -> list[str]:
    if screen.width is not None and screen.width < STACKED:
        return [f"  {name}", *(f"    {line}" for line in screen.wrap(text, 4))]
    lines = screen.wrap(text, indent)
    if len(name) + 4 > indent:
        return [f"  {name}", *(" " * indent + line for line in lines)]
    return [f"  {name}".ljust(indent) + lines[0], *(" " * indent + line for line in lines[1:])]


def color_in(arguments: Sequence[str]) -> str:
    """What `--color` says, before the arguments are read: a mistake in them is shown with it."""
    chosen = "auto"
    for index, word in enumerate(arguments):
        if word == "--":
            break
        value = arguments[index + 1] if word == "--color" and index + 1 < len(arguments) else word
        value = value.removeprefix("--color=")
        if word.startswith("--color") and value in COLORS:
            chosen = value
    return chosen
