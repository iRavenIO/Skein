"""What the console is told about a run: each line that starts, waits and ends."""

from __future__ import annotations

import re
import time
from datetime import datetime
from pathlib import PurePath
from typing import TYPE_CHECKING

from skein.look.failures import near
from skein.look.run import Row, moment
from skein.model.feature import ROOT, Run, scenarios_of
from skein.model.plan import BoundLine, Plan
from skein.model.protocols import FrameView
from skein.model.result import FrameRequest, Outcome
from skein.storage.logs import Console

if TYPE_CHECKING:
    from skein.engine.runtime import EngineRuntime

_PASSES = re.compile(r"\.(\d+)(?=/|$)")
_SENTENCES = ("GIVEN", "WHEN", "THEN", "AND", "BUT")  # a sentence says enough without its keyword


ALONE = ".steps"  # the folder of the flows that `skein step` writes, in the run store


def text_of(line: BoundLine) -> str:
    keyword, text = line.line.written_keyword, line.line.text
    return text if keyword in _SENTENCES else f"{keyword} {text}"


def row_of(line: BoundLine, frame: FrameView) -> Row:
    """The line, and which pass of its scenario it is in."""
    passes = ".".join(_PASSES.findall(frame.frame_id))
    scenario = "" if frame.scenario == ROOT else f"{frame.scenario} {passes}".rstrip()
    number = line.line.location.line
    key = (frame.frame_id, number)
    return Row(key, number, scenario, text_of(line), _runs(line), _typed(line))


def _runs(line: BoundLine) -> bool:
    return isinstance(line.line.control, Run)


def _typed(line: BoundLine) -> bool:
    """Whether it is the line of `skein step`."""
    return PurePath(line.line.location.file).parent.name == ALONE


def rows_of(plan: Plan) -> list[Row]:
    """Every line that can get a row, to know how wide the columns are."""
    rows: list[Row] = []
    position = 0
    for scenario in scenarios_of(plan.feature):
        name = "" if scenario.name == ROOT else scenario.name
        for line in plan.lines[position : position + len(scenario.lines)]:
            if shown(line):
                number = line.line.location.line
                rows.append(Row((name, number), number, name, text_of(line)))
        position += len(scenario.lines)
    return rows


def shown(line: BoundLine) -> bool:
    """Whether its end is worth a row: a step or a RUN line, not a RETURN or a GO."""
    return line.step_id is not None or _runs(line)


def title_of(plan: Plan) -> str:
    """The flow as a person writes its path; the sentence of a `skein step`, whose flow has a name
    that nobody typed."""
    file = plan.feature.location.file
    if plan.lines and _typed(plan.lines[0]):
        return f"{plan.lines[0].line.written_keyword} {plan.lines[0].line.text}"
    return near(file)


def facts_of(plan: Plan) -> str:
    """3 scenarios, 9 lines: the lines that get a row, as the result of the run counts them."""
    lines = len({row.number for row in rows_of(plan)})
    scenarios = len(plan.feature.scenarios)
    found = [(scenarios, "scenario")] if scenarios else []
    return ", ".join(f"{n} {word}{'' if n == 1 else 's'}" for n, word in [*found, (lines, "line")])


class Progress:
    """Tells the console, if there is one, how the lines go."""

    def __init__(self, rt: EngineRuntime, console: Console | None) -> None:
        self.rt, self.console = rt, console
        self.begun: dict[tuple[str, int], float] = {}
        self.dry: set[tuple[str, int]] = set()
        self.instead: set[tuple[str, int]] = set()  # lines that their OTHERWISE settled

    def handled(self, line: int, scenario: str) -> None:
        if self.console is not None:
            self.console.handled(line, scenario)

    def open(self) -> None:
        if self.console is not None:
            plan = self.rt.plan
            rows = rows_of(plan)
            before = {row.number for row in rows} & self.rt.ran
            self.console.begin_run(title_of(plan), facts_of(plan), rows, before)

    @property
    def key(self) -> tuple[str, int] | None:
        """The row of the line the engine works on, also while its OTHERWISE runs."""
        at = self.rt.branch.at or self.rt.line.current
        return row_of(*at).key if at is not None else None

    def say(self, plain: str, person: str = "") -> None:
        if self.console is not None:
            self.console.engine(plain, self.key, person)

    def start(self, line: BoundLine, frame: FrameView, resumed: bool = False) -> None:
        row = row_of(line, frame)
        self.begun[row.key] = time.monotonic()
        if self.console is None:
            return
        source = line.line
        keyword = source.written_keyword
        if resumed:
            self.console.resume_line(row, f"resumed {keyword} {source.text}", shown(line))
            return
        text = self.rt.labelled(source.text)
        self.console.begin_line(row.number, keyword, text, row if shown(line) else None)

    def keep(self, line: BoundLine, frame: FrameView, message: str, run: str = "") -> None:
        """The line has its result already, from an earlier process or from the earlier `run`."""
        row = row_of(line, frame)
        if not run:  # its end is told, as that of every line
            self.begun[row.key] = time.monotonic()
        if self.console is not None:
            self.console.keep_line(row, message, shown(line), run)

    def end(self, line: BoundLine, outcome: Outcome, frame: FrameView) -> None:
        """Once for each line that started here; a RUN line ends when its call has ended."""
        action = outcome.action
        if outcome.is_ok and isinstance(action, FrameRequest) and action.kind in ("call", "each"):
            return
        row = row_of(line, frame)
        since = self.begun.pop(row.key, None)
        if since is None or self.console is None or not (shown(line) or outcome.is_failed):
            return
        label = self.rt.labelled("")
        self.console.end_line(row, self._word(row, outcome), time.monotonic() - since, label)

    def _word(self, row: Row, outcome: Outcome) -> str:
        result = outcome.result
        settled = row.key in self.instead
        self.instead.discard(row.key)
        if outcome.is_failed:
            return "failed"
        if row.key in self.dry or (result is not None and result.skipped):
            self.dry.discard(row.key)
            return "skipped"
        if settled:
            return "otherwise"
        if result is not None and result.cached:
            return "cached"
        return "once" if result is not None and result.once else "ok"

    def settled(self, line: BoundLine, frame: FrameView) -> None:
        """The line has failed, and its OTHERWISE took its place."""
        self.instead.add(row_of(line, frame).key)

    def wait(self, plain: str, deadline: datetime | None, seconds: float | None) -> None:
        """The line waits: until its next check, or with `seconds` None until a resume."""
        at = self.rt.branch.at or self.rt.line.current
        if self.console is None or at is None:
            return
        until = f"until {moment(deadline)} at the latest" if deadline is not None else ""
        if seconds is not None:
            until = f"next check in {seconds:.0f} s" + (f", {until}" if until else "")
        self.console.wait(row_of(*at), plain, until)
