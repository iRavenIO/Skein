"""`python -m tests.look.pictures <folder>`: what a person sees of each command, in terminals of 40,
80 and 120 columns: `<command>-<width>.ansi` with its colours and `.txt` without."""

from __future__ import annotations

import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

from tests.look.capture import Case
from tests.look.cases import CASES
from tests.look.picture import plain, raw, screen_of
from tests.look.save import AT_ONCE

WIDTHS = (40, 80, 120)
GOES_ON = "run-now"  # the picture in the middle of a run
QUESTION = "\x1b[1mq\x1b[0m \x1b[2mquit\x1b[0m"  # a picture ends where the run asks the person


class View(NamedTuple):
    case: Case
    what: str  # it is, for the list in the README of the pictures


BY_NAME = {case.name: case for case in CASES}


def _long(name: str, flow: str) -> Case:
    """A run in `project/long/`, whose words are long. It has no answer in `before/`: the look
    before the new design had no pictures of it."""
    return Case(name, ("run", f"flows/{flow}.skein"), folder="long")


PAPER = "send-the-monthly-statement-of-account-to-every-customer-who-asked-for-it-on-paper"
PICTURES = {
    "skein": View(BY_NAME["bare"], "the command alone: the first things to do"),
    "help": View(BY_NAME["help"], "the help of `skein`"),
    "help-run": View(BY_NAME["help-run"], "the help of one command"),
    "arguments": View(BY_NAME["unknown-command"], "a word that is no command"),
    "run": View(BY_NAME["run-outline"], "a run that passed; one line ran for three names"),
    GOES_ON: View(BY_NAME["run-outline"], "the same run in its middle"),
    "run-parallel": View(BY_NAME["run-parallel"], "a run with passes that may run side by side"),
    "run-failed": View(BY_NAME["run-failed"], "a run that failed"),
    "run-otherwise": View(
        BY_NAME["run-otherwise"], "a run in which a line failed and `OTHERWISE` settled it"
    ),
    "run-waiting": View(BY_NAME["run-waiting"], "a run that waits for an answer"),
    "run-pause": View(
        BY_NAME["run-pause"], "a run that asks after each line; it ends where it asks"
    ),
    "run-problem": View(BY_NAME["run-problem"], "a flow with mistakes, which does not run"),
    "resume": View(BY_NAME["resume-last"], "a stopped run that goes on"),
    "rerun": View(BY_NAME["rerun-from"], "a run again from one line; the line before it is kept"),
    "show": View(BY_NAME["show-last"], "what a run did"),
    "show-failed": View(BY_NAME["show-failed"], "what a failed run did"),
    "show-waiting": View(BY_NAME["show-waiting"], "what a run did that waits"),
    "show-line": View(BY_NAME["show-line"], "all of one line of a run"),
    "runs": View(BY_NAME["runs"], "the runs of the project"),
    "runs-none": View(BY_NAME["runs-none"], "a project without a run"),
    "runs-summary": View(BY_NAME["runs-summary"], "the calls and errors of each run"),
    "export": View(BY_NAME["export"], "a run whose returned file is copied"),
    "plan": View(BY_NAME["plan"], "the step of each line, and an input that is missing"),
    "check": View(BY_NAME["check"], "flows without a problem"),
    "check-warning": View(BY_NAME["check-warning"], "a step with a warning"),
    "check-problem": View(BY_NAME["check-problem"], "a flow with two problems"),
    "scope": View(BY_NAME["scope"], "the names that a line can use"),
    "step": View(BY_NAME["step"], "one line that runs alone"),
    "list-steps": View(BY_NAME["list-steps"], "the steps of the project"),
    "list-drivers": View(BY_NAME["list-drivers"], "the drivers and their settings"),
    "describe": View(BY_NAME["describe"], "one step"),
    "catalog": View(BY_NAME["catalog"], "every step in full"),
    "config": View(BY_NAME["config"], "every setting and where it comes from"),
    "config-probe": View(BY_NAME["probe"], "what a service does for each mode"),
    "once-list": View(BY_NAME["once-list"], "the records of what is done only once"),
    "once-forget": View(BY_NAME["once-forget"], "the records that would go"),
    "cache": View(BY_NAME["cache-clear"], "the kept results are removed"),
    "lint": View(BY_NAME["lint"], "a package without a problem"),
    "docs": View(BY_NAME["docs"], "the pages of a package are written"),
    "migrate": View(BY_NAME["migrate-flow"], "an older project gets the words of today"),
    "long-run": View(_long("long-run", "thirty"), "a run of thirty lines"),
    "long-name": View(_long("long-name", PAPER), "a flow whose file has a very long name"),
    "long-sentence": View(
        _long("long-sentence", "sentence"), "a line whose sentence has 150 letters"
    ),
    "long-reason": View(
        _long("long-reason", "driver"), "a run that failed for a reason of three sentences"
    ),
}


def now(case: Case, folder: Path, width: int) -> str:
    """The screen in the middle of a run: the last moment with a line that runs below one that
    has ended."""
    text = raw(case, folder, width)
    moments = [found.start() for found in re.finditer(r"\x1b\[\d*A", text)]
    for end in reversed(moments):
        lines = screen_of(text[:end])
        words = [plain(line).split(" ")[0] for line in lines]
        if "running" in words and "ok" in words[: words.index("running")]:
            return shown(lines)
    raise ValueError(f"{case.name} has no moment with a line that runs")


def shown(lines: list[str]) -> str:
    return "\n".join(line.rstrip() for line in lines) + "\n"


def take(name: str, width: int) -> str:
    """The picture, with the times and the ids of its run, so that each column has its true
    width."""
    with tempfile.TemporaryDirectory(prefix="look-") as folder:
        root, case = Path(folder).resolve(), PICTURES[name].case
        if name == GOES_ON:
            text = now(case, root, width)
        else:
            text = raw(case, root, width)
            asked = text.find(QUESTION)
            text = shown(screen_of(text if asked < 0 else text[: asked + len(QUESTION)]))
        if str(root) in text:
            raise ValueError(f"{name} shows a folder of this computer")
        return text


def listed() -> list[str]:
    """The list of the README of the pictures: file name, what the view is, and what was typed."""
    found = []
    for name, (case, what) in PICTURES.items():
        typed = " ".join(
            ["skein", *(f'"{word}"' if " " in word else word for word in case.arguments)]
        )
        found.append(f"| `{name}` | {what} | `{typed}` |")
    return found


def main(target: Path) -> None:
    target.mkdir(parents=True, exist_ok=True)
    wanted = [(name, width) for name in PICTURES for width in WIDTHS]
    with ThreadPoolExecutor(AT_ONCE) as pool:
        texts = pool.map(lambda one: take(*one), wanted)
        for (name, width), text in zip(wanted, texts, strict=True):
            (target / f"{name}-{width}.ansi").write_text(text, encoding="utf-8")
            (target / f"{name}-{width}.txt").write_text(plain(text), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
