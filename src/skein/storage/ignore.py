"""Which files of a folder `.gitignore` leaves out, by the rules of git."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

NAME = ".gitignore"


@dataclass(frozen=True)
class Rule:
    base: str  # the folder of its file, relative to the top: "" or "a/b/"
    pattern: re.Pattern[str]
    again: bool  # "!": what matches is not left out
    folders: bool  # a "/" at the end: folders only


def _regex(text: str) -> str:
    """A pattern without "!" and without its last "/", as a regular expression."""
    anchored = "/" in text
    text = text.removeprefix("/")
    found, at = "" if anchored else "(?:.*/)?", 0
    while at < len(text):
        if text.startswith("**/", at) and (at == 0 or text[at - 1] == "/"):
            found, at = found + "(?:.*/)?", at + 3
        elif text[at:] == "**" and at and text[at - 1] == "/":
            found, at = found + ".+", at + 2
        elif text[at] == "*":
            found, at = found + "[^/]*", at + 1
            while text[at : at + 1] == "*":
                at += 1
        elif text[at] == "?":
            found, at = found + "[^/]", at + 1
        elif text[at] == "[" and (end := text.find("]", at + 2)) > 0:
            inner = text[at + 1 : end].replace("\\", "\\\\").replace("[", "\\[")
            found += "(?!/)[" + ("^" + inner[1:] if inner[0] in "!^" else inner) + "]"
            at = end + 1
        else:
            at += text[at] == "\\" and at + 1 < len(text)
            found, at = found + re.escape(text[at]), at + 1
    return found


def rules_of(text: str, base: str) -> Iterator[Rule]:
    """The rules of one file, in their order."""
    for line in text.splitlines():
        line = re.sub(r"(?<!\\) +$", "", line)
        if not line or line.startswith("#"):
            continue
        again = line.startswith("!")
        line = line[1:] if again else line
        folders = line.endswith("/")
        line = line.rstrip("/") if folders else line
        if not line:
            continue
        try:
            yield Rule(base, re.compile(_regex(line), re.DOTALL), again, folders)
        except re.error:  # git matches nothing with a broken set
            continue


def _ignored(path: str, is_folder: bool, rules: list[Rule]) -> bool:
    for rule in reversed(rules):
        if not path.startswith(rule.base) or (rule.folders and not is_folder):
            continue
        if rule.pattern.fullmatch(path[len(rule.base) :]):
            return not rule.again
    return False


def _read(folder: Path, base: str) -> list[Rule]:
    try:
        text = (folder / NAME).read_text(encoding="utf-8", errors="surrogateescape")
    except OSError:
        return []
    return list(rules_of(text, base))


def files_of(root: Path, skip: Callable[[Path], bool] = lambda path: False) -> Iterator[Path]:
    """The files under `root` that git would not ignore, with those of the folders above it up
    to the top of its repository taken into account. `skip` leaves out more: a file, or a folder
    with all that is in it. A link is given as it is and never followed."""
    root = root.resolve()
    above = [root, *root.parents]
    top = next((folder for folder in above if (folder / ".git").exists()), root)
    rules: list[Rule] = []
    if top != root:
        for folder in reversed(above[1 : above.index(top) + 1]):
            base = "" if folder == top else folder.relative_to(top).as_posix() + "/"
            rules += _read(folder, base)
    yield from _walk(root, top, rules, skip)


def _walk(
    folder: Path, top: Path, rules: list[Rule], skip: Callable[[Path], bool]
) -> Iterator[Path]:
    base = "" if folder == top else folder.relative_to(top).as_posix() + "/"
    rules = [*rules, *_read(folder, base)]
    for path in sorted(folder.iterdir()):
        is_folder = path.is_dir() and not path.is_symlink()
        if skip(path) or _ignored(base + path.name, is_folder, rules):
            continue
        if is_folder:
            yield from _walk(path, top, rules, skip)
        elif path.is_symlink() or path.is_file():
            yield path
