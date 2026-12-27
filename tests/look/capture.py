"""Run one command of `skein` in a copy of `project/`, with no terminal or in a made-up one."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from skein.testing.services import free_port

HERE = Path(__file__).parent
PROJECT = HERE / "project"
SAMPLE = HERE.parents[1] / "examples/skein_sample"
BAD_PACKAGE = HERE.parents[1] / "tests/unit/lint/packages/l020"
PORT = "port = 18937"  # of the service in the settings of the project
# What the shell of the developer or a CI job may set, and what would change an output.
UNSET = (
    "CI", "GITHUB_ACTIONS", "GITLAB_CI", "NO_COLOR", "FORCE_COLOR", "CLICOLOR_FORCE", "TERM",
    "COLUMNS", "LINES", "SKEIN_TEST_STORE", "SKEIN_TEST_EXECUTOR", "PYTHON_COLORS",
    "UV_RUN_RECURSION_DEPTH",  # else each command to copy begins with `uv run`
)  # fmt: skip


@dataclass(frozen=True)
class Case:
    """A command, and the commands that run before it in the same project."""

    name: str
    arguments: tuple[str, ...]
    before: tuple[tuple[str, ...], ...] = ()
    env: Mapping[str, str] | None = None
    given: str = ""  # what a person types
    folder: str = "."  # where the command runs, from the project
    module: str = "skein.cli"


@dataclass(frozen=True)
class Answer:
    out: str
    err: str
    status: int

    def text(self) -> str:
        """The form of the files in `before/`."""
        return f"exit: {self.status}\n--- output\n{self.out}--- error stream\n{self.err}--- end\n"


def read(text: str) -> Answer:
    """An `Answer` from its text."""
    found = re.fullmatch(
        r"exit: (\d+)\n--- output\n(.*)--- error stream\n(.*)--- end\n", text, re.DOTALL
    )
    assert found is not None
    return Answer(found[2], found[3], int(found[1]))


def environment(case: Case, root: Path) -> dict[str, str]:
    env = {name: value for name, value in os.environ.items() if name not in UNSET}
    given = {name: value.replace("{root}", str(root)) for name, value in (case.env or {}).items()}
    return {**env, "TZ": "UTC", "PYTHONDONTWRITEBYTECODE": "1", **given}


def words(case: Case, root: Path) -> list[str]:
    """The arguments of the command; `{root}` stands for the folder of the project."""
    return [word.replace("{root}", str(root)) for word in case.arguments]


def command(arguments: Sequence[str], module: str = "skein.cli") -> list[str]:
    if module == "skein.cli":
        run = "import sys; from skein.cli import main; sys.exit(main())"
        return [sys.executable, "-c", run, *arguments]
    return [sys.executable, "-m", module, *arguments]


def prepare(case: Case, folder: Path) -> Path:
    """A copy of the project in which the earlier commands of the case have run."""
    root = folder / "shop"
    shutil.copytree(PROJECT, root)
    if "run" in {words[0] for words in (*case.before, case.arguments) if words}:
        alone(root / "skein.toml")
    shutil.copytree(SAMPLE, folder / "sample", ignore=shutil.ignore_patterns(".runs", "*.lock"))
    if BAD_PACKAGE.is_dir():
        shutil.copytree(BAD_PACKAGE, folder / "bad")
    for number, arguments in enumerate(case.before):
        if number:  # run ids have the second in them: two in one second have no order
            time.sleep(1.01 - time.time() % 1)
        subprocess.run(
            command(arguments),
            cwd=root,
            env=environment(case, root),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=120,
            check=False,
        )
    return root


def alone(settings: Path) -> None:
    """The service of the project as the pictures were made: on a port of its own, as the cases run
    side by side, and not ready before the flow has ended. No line waits for it. A slow computer
    would else reach the time at which it is ready, and one line more would stand in the answer."""
    text = settings.read_text(encoding="utf-8")
    assert text.count(PORT) == 1
    own = f"port = {free_port()}\nslow_s = 3600.0"
    settings.write_text(text.replace(PORT, own), encoding="utf-8")


def capture(case: Case, folder: Path) -> Answer:
    """The answer of the command with no terminal."""
    return answer(case, prepare(case, folder), folder)


def answer(case: Case, root: Path, folder: Path) -> Answer:
    """The answer in a project that `prepare` made."""
    done = subprocess.run(
        command(words(case, root), case.module),
        cwd=root / case.folder,
        env=environment(case, root),
        input=case.given,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    return Answer(settled(done.stdout, folder), settled(done.stderr, folder), done.returncode)


RUN_ID = re.compile(r"\b\d{8}-\d{6}-[0-9a-f]{4}\b")
CHANGES = (
    (re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(\+00:00|Z)?"), "<time>"),
    (re.compile(r"\b\d\d:\d\d:\d\d\.\d\b"), "<clock>"),
    (re.compile(r"\b\d+\.\d+( +)s\b"), r"<n>\1s"),
    (re.compile(r"\b\d+\.\d+ s\b"), "<n> s"),
    # From ten seconds on, a time has no point: a busy computer gets there.
    (re.compile(r"(?m)(?<= )\d{2,} s$|(?<= in )\d{2,} s\b"), "<n> s"),
    (re.compile(r'("(?:seconds|started|ended)": )\d+(\.\d+)?(e-\d+)?'), r"\1<n>"),
    (re.compile(r"\b\d+ s left"), "<n> s left"),
    (re.compile(r"next check in \d+ s"), "next check in <n> s"),
    (re.compile(r"section_(start|end):\d+"), r"section_\1:<unix time>"),
    (re.compile(r"(?<![0-9a-f])[0-9a-f]{64}\b"), "<hash>"),
    (re.compile(r"\b[0-9a-f]{32}\b"), "<hash>"),
    (re.compile(r'("(?:trace_id|span_id|parent_span_id)": )"[0-9a-f]+"'), r'\1"<hash>"'),
    (re.compile(r"(?m)^((?:would remove |removed )?)[0-9a-f]{12}(?= \| )"), r"\1<hash>"),
    (re.compile(r"\(\d+ bytes\)"), "(<n> bytes)"),
    (re.compile(r"\binterface \d+\)"), "interface <n>)"),
    (re.compile(r"\bskein \d+\.\d+\.\d+\b"), "skein <version>"),
)
# The frames of a traceback name lines of the code of Skein and differ between versions of Python.
FRAMES = re.compile(r"(?m)(^.*Traceback \(most recent call last\):\n)(?:^(?:\w+ \| )? +.*\n)+")
CHOICES = re.compile(r"\(choose from [^)]*\)")


def settled(text: str, folder: Path) -> str:
    """The text without what differs from run to run and from machine to machine."""
    for path in (folder.resolve(), folder):
        text = text.replace(str(path), "<folder>")
    seen: dict[str, str] = {}
    text = RUN_ID.sub(lambda m: seen.setdefault(m[0], f"<run {len(seen) + 1}>"), text)
    for pattern, new in CHANGES:
        text = pattern.sub(new, text)
    text = FRAMES.sub(r"\1", text)
    return CHOICES.sub(lambda m: m[0].replace("'", ""), text)
