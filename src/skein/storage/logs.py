"""The core log of a run, and what the console shows."""

from __future__ import annotations

import logging
import re
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from skein.look.failures import near
from skein.look.run import Row, RunView, time_of
from skein.look.say import told
from skein.look.screen import Screen, visible, write_codes
from skein.look.trace import HEAD, grouped
from skein.storage.store import RunStore

Mask = Callable[[str], str]
# Two lines of the summary in the words of the view, which has the name and the lines already.
SETTLED = re.compile(r"OTHERWISE settled (\d+) failed lines?(, .*)?")
PARALLEL = re.compile(r"parallel: .* \(line (\d+)\) (\d+ passes), at most (\d+ at once)")


def _same(text: str) -> str:
    return text


def append_log(store: RunStore, path: str, message: str, mask: Mask = _same) -> None:
    target = store.local_path(path)
    if target is None:
        raise OSError("the run log needs a run store with files on this machine")
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as stream:
        stream.write(f"{datetime.now(UTC).isoformat()} {mask(message.rstrip())}\n")


class _CoreHandler(logging.Handler):
    def __init__(self, store: RunStore, path: str, mask: Mask) -> None:
        super().__init__()
        self.store, self.path, self.mask = store, path, mask

    def emit(self, record: logging.LogRecord) -> None:
        append_log(self.store, self.path, f"{record.levelname} {record.getMessage()}", self.mask)


def core_logger(
    store: RunStore, path: str, level: str = "info", mask: Mask = _same
) -> logging.Logger:
    """`skein.log`: a Python logger whose lines are masked and appended to the run."""
    logger = logging.Logger(f"skein.run.{path}", level=level.upper())
    logger.addHandler(_CoreHandler(store, path, mask))
    return logger


Key = tuple[str, int]


@dataclass(frozen=True)
class Ending:
    """How a run ended, or why it is paused."""

    run_id: str
    status: str
    exit_status: int
    path: Sequence[str]
    executions: int
    retries: int
    metrics: Mapping[str, float]
    folder: str
    warnings: Sequence[str] = ()
    skip_reason: str | None = None
    dry_skipped: Sequence[str] | None = None
    notes: Sequence[str] = ()

    def lines(self) -> list[str]:
        return summary_lines(
            self.status,
            self.exit_status,
            self.path,
            self.executions,
            self.retries,
            self.metrics,
            self.folder,
            self.warnings,
            self.skip_reason,
            self.dry_skipped,
            self.notes,
        )


FAILED_PASSES = re.compile(r"passed with (\d+) failed passes(?: \(see (.*)\))?")


class Console:
    """What a run writes. For a person it is a view of the run (`skein.look.run`). Elsewhere it
    is one line for each change: step log lines prefixed with their reference name, and short
    engine messages. `failure_follows`: the caller writes the failure of the run below its
    result, so the view need not say the same above it."""

    def __init__(
        self, stream: TextIO | None = None, mask: Mask = _same, failure_follows: bool = False
    ) -> None:
        self.failure_follows = failure_follows
        self.handlers: list[str] = []  # which scenario ran because a line had failed
        self.screen = Screen.of(stream or sys.stdout)
        self.view = RunView(self.screen) if self.screen.person else None
        self.mask = mask
        self.kept: set[Key] = set()  # rows whose line has its result from before
        self.kept_from = ""  # the run they come from
        self.goes_on = False  # a pause is not an exit status of this command

    @property
    def color(self) -> bool:
        return self.screen.color

    def _write(self, text: str) -> None:
        self.screen.write(text)

    def _masked(self, row: Row) -> Row:
        return replace(row, scenario=self.mask(row.scenario), text=self.mask(row.text))

    def begin_run(
        self, title: str, facts: str, rows: Iterable[Row], before: Iterable[int] = ()
    ) -> None:
        """The heading of the view; `rows` are the lines that can come, `before` the numbers of
        those that are done already."""
        if self.view is not None:
            self.view.begin(self.mask(title), facts, map(self._masked, rows), before)

    def scenario(self, name: str) -> None:
        """A scenario starts. The view names it in each row."""
        if self.view is None:
            self.engine(f"scenario: {name}")

    def step_lines(
        self, ref: str, lines: Sequence[str], key: Key | None = None, root: Path | None = None
    ) -> None:
        """`root`: the folder of the project. A traceback is then one note of the view."""
        if self.view is not None and root is not None:
            self.view.root, lines = root, grouped(lines)
        raised = False
        for line in lines:
            if self.view is not None:
                self.view.note(key, self.mask(line))
            else:
                # A traceback has the message of an error, which may be that of a service. Where
                # its message ends nobody surely knows, so all that follows is made visible too.
                raised = raised or line.endswith(HEAD)
                line = self.mask(line)
                write_codes(self.screen, f"{ref} | {visible(line) if raised else line}")

    def engine(self, message: str, key: Key | None = None, person: str = "") -> None:
        """A message about the row `key`; `person`: other words for the view, which has the name
        of the line already."""
        if self.view is not None:
            self.view.note(key, self.mask(person or message))
        else:
            self._write(self.screen.paint(self.mask(message), "dim"))

    def begin_line(self, number: int, keyword: str, text: str, row: Row | None = None) -> None:
        """A line of the flow starts; without `row` it is one that the view does not show."""
        if self.view is None:
            self.engine(f"line {number}: {keyword} {text}")
        elif row is not None:
            self.view.start(self._masked(row))

    def resume_line(self, row: Row, message: str, shown: bool = True) -> None:
        """A line that started in an earlier process goes on."""
        if self.view is None:
            self.engine(f"line {row.number}: {message}")
        elif shown:
            self.view.start(self._masked(row))

    def keep_line(self, row: Row, message: str, shown: bool = True, run: str = "") -> None:
        """A line that is not run again. `run`: the earlier run that its result comes from."""
        if self.view is None:
            self.engine(f"line {row.number}: {message}")
            return
        self.kept.add(row.key)
        self.kept_from = run or self.kept_from
        if shown:
            self.view.keep(self._masked(row))

    def wait(self, row: Row, message: str, until: str) -> None:
        """The line waits. `message` is empty when the run stops here until a resume."""
        if self.view is not None:
            self.view.wait(self._masked(row), until)
        elif message:
            self.engine(message)

    def end_line(self, row: Row, word: str, seconds: float, label: str = "") -> None:
        if self.view is not None:
            kept = row.key in self.kept
            self.kept.discard(row.key)
            if not kept or word == "failed":
                word = "settled" if word == "otherwise" else word
                self.view.end(self._masked(row), word, seconds)
        else:
            self.engine(f"line {row.number}: {word} in {seconds:.1f} s{label}")

    def handled(self, line: int, scenario: str) -> None:
        """The engine went on with this scenario because the line had failed."""
        said = f"line {line} failed, so [{scenario}] ran"
        if said not in self.handlers:
            self.handlers.append(said)

    def ended(self, ending: Ending) -> None:
        """The run has ended or is paused."""
        if self.view is None:
            told_lines = ending.lines()
            if self.goes_on and ending.status == "paused":
                told_lines[0] = "Run paused"
            self.summary(told_lines)
            return
        passes = [found for text in ending.notes if (found := FAILED_PASSES.fullmatch(text))]
        follows = self.failure_follows and Screen.of(sys.stderr).person  # else it is in a file
        failures = [x for x in ending.notes if x.startswith("failure: ") and follows]
        self.view.close(self.mask(failures[0]) if failures else "")
        seconds = time_of(time.monotonic() - self.view.began)
        lines = len(self.view.lines)
        facts = [f"{lines} line{'' if lines == 1 else 's'} in {seconds}"]
        if ending.retries:
            facts.append(f"{ending.retries} tr{'y' if ending.retries == 1 else 'ies'} more")
        if ending.skip_reason:
            facts.append(self.mask(ending.skip_reason))
        settled = [found for text in ending.warnings if (found := SETTLED.fullmatch(text))]
        facts += [f"{found[1]} settled by OTHERWISE{found[2] or ''}" for found in settled]
        for found in passes:
            count = int(found[1])
            facts.append(f"{count} pass{'' if count == 1 else 'es'} failed")
        if ending.dry_skipped is not None:  # each row says what was not executed
            facts.append("dry run")
        # The failure comes after this, in three lines.
        below = [
            PARALLEL.sub(r"parallel: line \1, \2, \3", text)
            for text in ending.notes
            if not text.startswith("failure: ") and not FAILED_PASSES.fullmatch(text)
        ]
        for found in passes:
            files = [near(str(Path(ending.folder) / one)) for one in (found[2] or "").split(", ")]
            if found[2]:
                below.insert(0, f"failed passes: {', '.join(files)}")
        if ending.status == "passed":
            below[:0] = self.handlers
        if self.kept_from:
            below.insert(0, f"kept from run {self.kept_from}")
        if ending.metrics:
            totals = sorted(ending.metrics.items())
            below.append("metrics: " + ", ".join(f"{name} {value:g}" for name, value in totals))
        below.append(f"see it with: skein show {ending.run_id}")
        self.view.result(ending.status, ", ".join(facts), [told(self.mask(x)) for x in below])
        for number, text in enumerate(x for x in ending.warnings if not SETTLED.fullmatch(x)):
            if not number:
                self.screen.gap()
            self.view.say("warning", self.mask(text))

    def summary(self, lines: Iterable[str]) -> None:
        for line in lines:
            self._write(self.mask(line))


def summary_lines(
    status: str,
    exit_status: int,
    path: Iterable[str],
    executions: int,
    retries: int,
    metrics: Mapping[str, float],
    folder: str,
    warnings: Iterable[str] = (),
    skip_reason: str | None = None,
    dry_skipped: Iterable[str] | None = None,
    notes: Iterable[str] = (),
) -> list[str]:
    totals = ", ".join(f"{name} {value:g}" for name, value in sorted(metrics.items()))
    lines = [
        f"Run {status} (exit status {exit_status})",
        *([f"  skipped: {skip_reason}"] if skip_reason is not None else []),
        f"  path: {' > '.join(path) or '-'}",
        f"  executions: {executions}, retries: {retries}",
        f"  metrics: {totals or 'none'}",
        f"  folder: {folder}",
    ]
    lines += [f"  {entry}" for entry in notes]
    lines += [f"  warning: {warning}" for warning in warnings]
    if dry_skipped is not None:
        skipped = list(dry_skipped)
        lines.append(f"  dry run: {len(skipped)} line(s) not executed")
        lines += [f"    {entry}" for entry in skipped]
    return lines
