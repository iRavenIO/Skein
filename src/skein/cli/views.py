"""What a person sees of the commands that show something (docs/11 · The look of the output): the
state first, columns under each other, dim second lines. The plain lines for programs are where
the commands are; a command asks `look.out().person` which of the two to write."""

from __future__ import annotations

import json
import re
import shlex
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from skein.api import PlanResult
from skein.api.parts import Part
from skein.engine.progress import title_of
from skein.look import Cell, Screen, say, table
from skein.look import out as output
from skein.look.failures import near
from skein.look.run import FREE, TIME, moment, time_of, with_time
from skein.look.say import Below, Next, Told, below, ended, heading, lower, sentence, told
from skein.look.screen import (
    STATE,
    at_end,
    columns_of,
    cut_middle,
    fold,
    one_line,
    plain,
)
from skein.look.table import READABLE
from skein.model.plan import BoundLine, every_line
from skein.planner.scope import Scope
from skein.sdk.driver import ProbeRow
from skein.storage import settled
from skein.storage.journal import MAIN
from skein.storage.show import LOG_FIELDS, Execution, Shown, outputs_of

Row = Sequence[str | Cell]
VALUE = 200  # letters of a value in `show`; `show <run> <line>` has all of it
RUN = re.compile(r"\d{8}-(\d{6}-[0-9a-f]+)")  # the id of a run; its first part is the date
HASH = 8  # letters of the hash of a record: enough to name it
GO_ON = "Nothing runs while it waits. Go on later with:"  # the same after a run and in `show`
LOOK = {  # a state that `show` knows, and the word of the view of a run
    "passed": "ok",
    "done": "ok",
    "otherwise": "settled",  # in this column only; the journal and JSON keep their word
}


def _indent(rows: Sequence[Row]) -> int:
    """The column in which what stands beside the first word of a row begins: that of the view of
    a run, or more when a word is longer."""
    return max([STATE, *(len(_text(row[0])) + 2 for row in rows)])


def _dim(text: str) -> Cell:
    return Cell(text, "dim")


def _when(text: str | None, short: bool = False) -> str:
    """A time of a record as a person writes it."""
    try:
        return moment(datetime.fromisoformat(text or ""), short)
    except ValueError:
        return text or ""


def _put(screen: Screen, rows: Sequence[Row], heads: Sequence[str] = (), **options: Any) -> None:
    """The rows as a table. Where the columns have no room beside the one that wraps, the first
    value of a row stands alone and the others below it, so that none is cut."""
    wraps, indent = options.get("wraps"), options.get("indent", 0)
    if wraps and screen.width is not None:
        widths = [
            max(columns_of(one_line(_text(cell))) for cell in column)
            for column in zip(heads or rows[0], *rows, strict=True)
        ]
        widths[wraps] = min(widths[wraps], READABLE)
        if indent + sum(widths) + 2 * (len(widths) - 1) > screen.width:
            for first, *others in rows:
                for line in screen.wrap(_text(first), indent):
                    screen.write(" " * indent + line)
                said = [f"{h} {_text(x)}" for h, x in zip(heads[1:], others, strict=True)]
                _under(screen, said, indent + 2)
            return
    for line in table(screen, rows, heads, **options):
        screen.write(line)


def _records(
    screen: Screen,
    rows: Sequence[Row],
    heads: Sequence[str],
    right: tuple[int, ...] = (),
    lead: int = 1,
    wraps: int | None = None,
    alone: tuple[int, ...] = (),
    notes: Sequence[Sequence[str]] = (),
) -> None:
    """A table that begins with a state or a number: its head, then each row with its `notes`
    below it. The column that leads says what the row is about: it goes on below itself, and no
    column is cut (`wraps`: another column does so). Where that has no room, the first value and
    the one that leads stand alone and the others below them, those in `alone` each on a line of
    its own, such as an id that a person copies; an empty line stands between two of them."""
    told, indent, wraps = (
        list(notes) or [()] * len(rows),
        _indent(rows),
        lead if wraps is None else wraps,
    )
    if _fit(screen, rows, heads, wraps):
        head, *lines = table(screen, rows, heads, right=right, least={0: STATE - 2}, wraps=wraps)
        screen.write(head)
        for line, note in zip(lines, told, strict=True):
            screen.write(line)
            _under(screen, note, indent)
        return
    for row, note in zip(rows, told, strict=True):
        screen.gap()
        name = row[lead]
        first, *rest = fold(_text(name), max((screen.width or 0) - indent, 10))
        style = name.style if isinstance(name, Cell) else None
        state = _text(row[0])
        screen.write(screen.state(state) + " " * (indent - len(state)) + screen.paint(first, style))
        for line in rest:
            screen.write(" " * indent + screen.paint(line, style))
        found = [
            (index in alone, f"{heads[index]} {_text(value)}")
            for index, value in enumerate(row)
            if index not in (0, lead) and _text(value) not in ("", "-")
        ]
        _under(screen, [text for own, text in found if own], indent)
        _under(screen, [", ".join(text for own, text in found if not own)], indent)
        _under(screen, note, indent)


def _fit(screen: Screen, rows: Sequence[Row], heads: Sequence[str], wraps: int) -> bool:
    """Whether the columns have room when only the one that `wraps` gives way."""
    if screen.width is None:
        return True
    if screen.narrow:
        return False
    widths = [
        max(columns_of(one_line(_text(row[index]))) for row in (heads, *rows))
        for index in range(len(heads))
    ]
    widths[0] = max(widths[0], STATE - 2)
    widths[wraps] = min(widths[wraps], READABLE)
    return sum(widths) + 2 * (len(widths) - 1) <= screen.width


def _headed(screen: Screen, title: str, facts: str | Sequence[str] = ()) -> None:
    screen.write("\n".join(heading(screen, title, facts)))


def _under(screen: Screen, lines: Iterable[str], indent: int = STATE) -> None:
    for text in filter(None, lines):
        screen.write("\n".join(screen.under(text, indent)))


def show(shown: Shown, log_lines: int) -> None:
    """`skein show`: the lines of a run, or one line in full."""
    screen = output()
    data = shown.data
    _headed(screen, title_of(shown.plan), [f"run {shown.run_id}", _when(data.get("started"))])
    screen.write()
    if shown.line is not None:
        _line(screen, shown, log_lines)
        return
    rows = shown.rows
    waiting = _waiting(shown)
    digits = max((len(str(row.line)) for row in rows), default=1)
    cells = [_execution(row, row is waiting, digits) for row in rows]
    indent = _indent(cells)
    times = ["" if row is waiting else time_of(row.seconds) for row in rows]
    lines = _timed(screen, cells, times)
    branch = ""
    for row, text in zip(rows, lines, strict=True):
        if len(shown.branches) > 1 and row.branch != branch:
            screen.gap()
            branch = row.branch
            screen.write(screen.paint(screen.fit(shown.branch_line(shown.branches[branch])), "dim"))
        if row is waiting:
            screen.gap()
        screen.write(text)
        _under(screen, _notes(row), indent)
        if found := shown.log_file(row):
            _log_file(screen, *found, indent)
        if row is waiting and (until := _when(data["waiting"].get("deadline"))):
            _under(screen, [f"until {until} at the latest"], indent)
    status = str(data.get("status"))
    first, *facts = shown.facts()
    more: list[Below] = [text for text in first.split(" · ") if text != "inputs: none"]
    more += map(told, facts)
    if totals := shown.totals:
        more.append(f"driver calls: {totals.line()}")
    # What to do next stands last, as at the end of a run.
    if (failure := data.get("failure")) and status == "failed":
        why, message = failure["reason"], failure.get("message") or "no message"
        more.insert(0, Told("because:", message if why == "failed" else f"{why}: {message}"))
        failed = [row.line for row in shown.executions if row.result == "failed"]
        if failed:
            more.append(Next("see all of it with:", f"skein show {shown.run_id} {failed[0]}"))
    if status == "paused":
        why = "continue:" if data.get("stopped") else GO_ON
        more.append(Next(why, f"skein resume {shown.run_id}"))
    # As the run said: the lines that are done, each once.
    count = len({row.line for row in shown.executions if row is not waiting})
    text = f"{count} line{'' if count == 1 else 's'} in {time_of(shown.seconds)}"
    text = ", ".join([text, *settled.fact(data.get("settled") or [])])
    ended(screen, status, text, more, indent)


def _log_file(screen: Screen, label: str, path: str, indent: int) -> None:
    """Never cut or wrapped, so that it can be copied."""
    lead, label, path = " " * indent, f"{label}:", near(path)
    if screen.width is None or indent + len(label) + len(path) < screen.width:
        screen.write(f"{lead}{screen.paint(label, 'dim')} {path}")
    else:
        screen.write(f"{lead}{screen.paint(label, 'dim')}\n{lead}{path}")


def _waiting(shown: Shown) -> Execution | None:
    """The line at which a paused run waits."""
    if shown.data.get("status") != "paused":
        return None
    line = (shown.data.get("waiting") or {}).get("line")
    return next((row for row in reversed(shown.rows) if row.line == line), None)


def _execution(row: Execution, waits: bool, digits: int) -> Row:
    word = "waiting" if waits else LOOK.get(row.state, row.state)
    name = row.key or row.step
    text, labels = "", []
    for label, value in outputs_of(row, VALUE):
        text += ", " if text else ""
        if label:
            labels.append((len(text), len(text) + len(label) + 1))
            text += f"{label}: "
        text += value
    # The labels are places in the text as it is shown, so its control characters go here.
    return [
        Cell.state(word),
        f"line {row.line:>{digits}}",
        name,
        Cell(one_line(text), labels=tuple(labels)),
    ]


def _timed(screen: Screen, rows: Sequence[Row], times: Sequence[str]) -> list[str]:
    """The rows as a table, and the time of each at one column, as in the view of a run. A value
    goes on below itself. Where it has no room, it stands below its row, and so does the name."""
    widths = [max(columns_of(_text(row[index])) for row in rows) for index in range(4)]
    indent, behind = _indent(rows), max([TIME, *map(len, times)])
    if screen.width is None:
        lines = table(screen, rows, least={0: STATE - 2})
        end = max(columns_of(plain(line)) for line in lines) + 2 + TIME
        return [
            at_end(line, screen.paint(time, "dim"), end) if time else line
            for line, time in zip(lines, times, strict=True)
        ]
    room = screen.measure - behind - FREE
    taken = indent + widths[1] + 2 + widths[2] + 2
    if screen.narrow or taken + min(widths[3], READABLE) > room:
        pairs = zip(rows, times, strict=True)
        return ["\n".join(_stacked(screen, row, time, indent)) for row, time in pairs]
    found = []
    for line, time in zip(
        table(replace(screen, width=room), rows, least={0: STATE - 2}, wraps=3), times, strict=True
    ):
        first, *rest = line.split("\n")
        found.append("\n".join([with_time(screen, first, time), *rest]))
    return found


def _stacked(screen: Screen, row: Row, time: str, indent: int) -> list[str]:
    """A line of a run where the columns have no room: its name and its value stand below it."""
    state, line, name, value = row
    word, space = _text(state), " " * indent
    first = screen.state(word) + " " * (indent - len(word)) + _text(line)
    texts = screen.wrap(one_line(_text(name)), indent)
    if text := _text(value):
        labels = value.labels if isinstance(value, Cell) else ()
        texts += screen.dim_parts(screen.wrap(text, indent), text, labels)
    return [with_time(screen, first, time), *(space + text for text in texts)]


def _notes(row: Execution) -> list[str]:
    """What the columns do not say."""
    found = []
    if row.shown_state != row.state:
        found.append(row.shown_state)
    if row.tries is not None and row.tries > 1:
        found.append(f"{row.tries} tries")
    if row.usage:
        found.append(f"driver calls: {row.usage.line()}")
    if row.cache_miss:
        found.append(f"cache miss: {row.cache_miss}")
    if row.dropped:
        found.append(f"settings not accepted: {', '.join(row.dropped)}")
    return found


def _line(screen: Screen, shown: Shown, log_lines: int) -> None:
    if not shown.shown:
        in_pass = f" in pass {shown.pass_}" if shown.pass_ is not None else ""
        screen.write(f"line {shown.line} did not run{in_pass}")
    waiting = _waiting(shown)
    digits = max((len(str(row.line)) for row in shown.executions), default=1)
    for row in shown.shown:
        screen.gap()
        cells = [_execution(row, row is waiting, digits)[:3]]
        (first,) = _timed(screen, [[*cells[0], ""]], [time_of(row.seconds)])
        screen.write(first)
        about = []
        if row.passes:
            about.append(
                Told("pass:", f"{row.passes[-1]}, item {json.dumps(row.item, ensure_ascii=False)}")
            )
        if row.branch != MAIN:
            about.append(Told("branch:", row.branch))
        if row.kept_from:
            about.append(Told("kept from run:", row.kept_from))
        for one in about:
            screen.write("\n".join(below(screen, one, STATE)))
        _details(screen, shown.details(row, log_lines))


_LABEL = re.compile(r"(\s*)([^:]+:) (.*)")
_LOG = re.compile(r"\s*step\.log \((\d+) lines(.*)\)")


def _details(screen: Screen, lines: Iterable[str]) -> None:
    """All of a line: each label dim, what it names plain. A log and the outputs stand as they
    are."""
    verbatim = ""  # the space before each line of a log or a value
    for line in lines:
        if verbatim and line.startswith(verbatim):
            for text in screen.wrap(line, STATE, wide=True):
                screen.write(" " * STATE + text)
            continue
        verbatim = ""
        label, _, path = line.partition(": ")
        if label in LOG_FIELDS:
            _log_file(screen, label, path, STATE)
        elif log := _LOG.fullmatch(line):
            count = f"{log[1]} line{'' if log[1] == '1' else 's'}{log[2]}"
            screen.write("\n".join(below(screen, Told("log:", count), STATE + 2)))
            verbatim = "    "
        elif line in ("outputs:", "files:"):
            screen.write(" " * STATE + screen.paint(line, "dim"))
            verbatim = "  "
        elif found := _LABEL.fullmatch(line):
            label, value = found[2], found[3]
            if label.startswith("attempt "):
                label, value = label.replace("attempt run ", "attempt "), value.replace(" · ", ", ")
            screen.write("\n".join(below(screen, Told(label, value), STATE + len(found[1]))))
        else:
            text = line.strip().replace(" · ", ", ")
            screen.write("\n".join(screen.under(text, STATE + len(line) - len(line.lstrip()))))


def runs(entries: Sequence[Mapping[str, Any]], status: str | None) -> None:
    """`skein runs`, the newest at the end."""
    screen = output()
    if not entries:
        screen.write(f"No run has the status {status}." if status else "There are no runs yet.")
        screen.write("\n".join(below(screen, Next("Start one with:", "skein run <flow>"), 0)))
        return
    rows: list[Row] = [
        [
            Cell.state(str(one["status"])),
            _dim(str(one["id"])),
            Cell(near(str(one["feature"])), "name"),
            _dim(_when(one["started"], short=True)),
        ]
        for one in entries
    ]
    notes = []
    for one in entries:
        until = f", until {_when(one['deadline'], short=True)}" if one.get("deadline") else ""
        notes.append([f"{one['waiting_for']}{until}"] if one["waiting_for"] else [])
    heads = ("state", "run", "flow", "started")
    _records(screen, rows, heads, lead=2, alone=(1,), notes=notes)


def summary(rows: Sequence[Mapping[str, Any]]) -> None:
    """`skein runs summary`: one row for each run."""
    shown: list[Row] = []
    failed = any(row["failed_passes"] for row in rows)  # else the column says nothing
    for row in rows:
        errors = ", ".join(f"{kind} {count}" for kind, count in sorted(row["errors"].items()))
        told = row["input_tokens"] is not None or row["output_tokens"] is not None
        shown.append(
            [
                Cell.state(str(row["status"])),
                _dim(row["run_id"]),
                Cell(row["feature"], "name"),
                str(row["calls"]),
                errors or "0",
                f"{row['input_tokens'] or 0} in, {row['output_tokens'] or 0} out" if told else "-",
                *([str(row["failed_passes"])] if failed else []),
                _dim(time_of(row["seconds"])),
            ]
        )
    passes = ["failed passes"] if failed else []
    heads = ("state", "run", "flow", "calls", "errors", "tokens", *passes, "time")
    numbers = tuple(range(3, len(heads)))
    _records(output(), shown, heads, right=numbers, lead=2, alone=(1,))


def once(
    records: Sequence[Mapping[str, Any]],
    change: str = "",
    made: bool = False,
    lost: bool = False,
    which: str = "",
) -> None:
    """The records of `ONCE`. `change`: `once done` or `once forget` made it, or would do so.
    `lost`: only those whose answer was lost were asked for."""
    screen = output()
    if not records and lost:
        screen.write("No answer was lost.")
        return
    if not records:
        screen.write("There are no records of ONCE.")
        _under(screen, ["A line with ONCE writes one when it is done."], 0)
        return
    word = ("removed" if change == "forget" else change) if made or not change else "found"
    heads = ("state", "hash", "key", "run", "written")

    def rows(run: Callable[[str], str]) -> list[Row]:
        return [_record(one, word, run(str(one["run"]))) for one in records]

    # The day of a run stands in the last column too; without it the key gets more columns.
    shown = rows(lambda run: found[1] if (found := RUN.fullmatch(run)) else run)
    if screen.width is None or not _fit(screen, shown, heads, 2):
        shown = rows(str)
    _records(screen, shown, heads, lead=2, alone=(1, 3, 4))
    count = f"{len(records)} record{'' if len(records) == 1 else 's'}"
    if change and not made:
        done = change == "done"
        screen.gap()
        screen.write("Nothing is changed." if done else "Nothing is removed.")
        named = records[0]["hash"][:HASH] if len(records) == 1 else which
        doing = "set it to done with:" if done else "remove it with:"
        if len(records) > 1:
            doing = doing.replace(" it ", " them ")
        again = f"skein once {change} {shlex.quote(named)} --yes"
        screen.write("\n".join(below(screen, Next(doing, again), 0)))
    elif made:
        ended(screen, "ok", f"{count} set to done" if change == "done" else f"{count} removed")


def _record(one: Mapping[str, Any], word: str, run: str) -> Row:
    return [
        Cell.state(word or ("lost" if one.get("lost") else str(one["state"]))),
        _dim(one["hash"][:HASH]),
        " / ".join(one["key"]),
        _dim(run),
        _dim(_when(one["at"], short=True)),
    ]


def _text(cell: str | Cell) -> str:
    return cell.text if isinstance(cell, Cell) else cell


def probe(rows: Iterable[ProbeRow]) -> None:
    """`skein config --probe`: what the service did for each mode."""
    shown: list[Row] = [
        [
            Cell.state("ok" if row.works else "failed"),
            row.name,
            row.error_kind or "-",
            row.detail,
            _dim(time_of(row.seconds)),
        ]
        for row in rows
    ]
    heads = ("state", "mode", "error", "detail", "time")
    _records(output(), shown, heads, right=(4,), wraps=3)


def parts(found: Sequence[Part]) -> None:
    """`skein part list`: only the columns that say something."""
    heads = ("part", "lines", "requires", "secrets", "store")
    rows: list[Row] = [
        [
            Cell(f"line {one.line}", "name"),
            one.title,
            ", ".join(one.requires) or "-",
            ", ".join(one.secrets) or "-",
            "yes" if one.needs_store else "-",
        ]
        for one in found
    ]
    if not rows:
        return
    used = [i for i in range(len(heads)) if i < 2 or any(_text(row[i]) != "-" for row in rows)]
    shown: list[Row] = [[row[i] for i in used] for row in rows]
    _records(output(), shown, [heads[i] for i in used])


def plan(result: PlanResult) -> None:
    """`skein plan`: each line, its step and where it runs."""
    screen = output()
    lines = list(every_line(result.lines))
    if result.plan is not None:
        inputs = ", ".join(result.required_inputs) or "none"
        _headed(screen, near(str(result.path)), f"inputs: {inputs}")
        screen.write()
    services = result.plan.services if result.plan is not None else ()
    numbers = [one.line.location.line for one in lines] + [one.location.line for one in services]
    digits = max((len(str(number)) for number in numbers), default=1)
    # The name of a step is said only where the line has another one.
    steps = [step if (step := _step(one)) != one.ref_name else "" for one in lines]
    rows: list[Row] = [
        [
            f"line {bound.line.location.line:>{digits}}",
            f"{bound.line.written_keyword} {bound.line.text}",
            bound.ref_name or "-",
            *([_dim(step)] if any(steps) else []),
            bound.executor or "-",
        ]
        for bound, step in zip(lines, steps, strict=True)
    ]
    heads = ("line", "sentence", "name", *(["step"] if any(steps) else []), "runs on")
    notes = [_placing(one.tags, one.settings, one.not_enforced) for one in lines]
    if rows:  # a flow that could not be read has no line
        _records(screen, rows, heads, notes=notes)
    if services:
        screen.gap()
        given: list[Row] = [
            [
                f"line {one.location.line:>{digits}}",
                one.name,
                _dim(one.contract),
                one.executor or "-",
            ]
            for one in services
        ]
        notes = [_placing(one.tags, one.settings, one.not_enforced) for one in services]
        _records(screen, given, ("line", "service", "contract", "runs on"), wraps=2, notes=notes)
    if result.staged:
        screen.gap()
        sizes: list[Row] = [[path, str(size)] for path, size in result.staged.items()]
        _put(screen, sizes, ("input that goes to the store", "bytes"), right=(1,), wraps=0)
    if result.plan is not None and not result.problems:
        count = sum(bound.step_id is not None for bound in lines)
        text = f"{count} step{'' if count == 1 else 's'}, no problems"
        ended(screen, "ok", text, indent=_indent(rows))


def _step(bound: BoundLine) -> str:
    """The name of the step; its module has a made-up name when it is a file of the project."""
    return bound.step_id.rpartition(":")[2] if bound.step_id else ""


def _placing(
    tags: Sequence[str], settings: Mapping[str, Any], not_enforced: Sequence[str]
) -> list[str]:
    found = []
    if tags:
        found.append(f"tags: {', '.join(tags)}")
    if settings:
        found.append(f"settings: {json.dumps(settings, sort_keys=True)}")
    if not_enforced:
        found.append(f"accepted, not enforced: {', '.join(not_enforced)}")
    return found


def checked(warnings: int) -> None:
    """`skein check` found nothing that stops a flow; a program gets no line."""
    if output().person:
        count = f"{warnings} warning{'' if warnings == 1 else 's'}, " if warnings else ""
        ended(output(), "ok", f"{count}no problems")


def scope(found: Scope) -> None:
    """`skein scope`: what a line can name there."""
    screen = output()
    rows: list[Row] = [[f"{{{given}}}", _dim("input of the scenario")] for given in found.needs]
    for name in found.names:
        mark = "" if name.always else "?"
        rows += [[f"{{{name.name}.{o}{mark}}}", _dim(kind)] for o, kind in name.outputs.items()]
        rows += [[f"[{code}]", _dim(f"code of {name.name}")] for code in name.codes]
    for variable in found.loop_variables:
        rows.append([f"{{{variable.name}}}", _dim("PER variable")])
        rows += [[f"{{{variable.name}.{field}}}", ""] for field in variable.fields or ()]
    rows += [[f"{{input.{item}}}", _dim("input of the flow")] for item in found.inputs]
    rows += [[f"{{config.{key.name}}}", _dim(str(key.type))] for key in found.config]
    rows += [
        [f"[{one.name}]", _dim("outline" if one.outline else "scenario")] for one in found.scenarios
    ]
    if rows:
        _put(screen, rows, ("name", "what it is"), whole=(0,))
    else:
        screen.write("No name can be used here.")
    if found.partial_from is not None:
        text = f"not read from line {found.partial_from}: it has a syntax error"
        screen.gap()
        say("warning", text)


def listing(category: str, data: Sequence[Mapping[str, Any]]) -> None:
    """`skein list`."""
    screen = output()
    if not data:
        screen.write(f"This project has no {category}.")
    elif category == "steps":
        _steps(screen, data)
    elif category == "kinds":
        rows: list[Row] = [[one["name"], ", ".join(one["keywords"])] for one in data]
        _put(screen, rows, ("kind", "keywords"), wraps=1)
    elif category == "executors":
        rows = [[one["name"], one["type"], ", ".join(one["offers"]) or "-"] for one in data]
        _put(screen, rows, ("executor", "type", "offers"), wraps=2)
    else:
        known = [(one, list(_settings(one.get("settings") or []))) for one in data]
        wide = max(len(name) for _, facts in known for name, *_ in [("can",), *facts]) + 4
        for one, facts in known:
            screen.gap()
            _headed(screen, one["name"], f"{one['contract']}, from {one['source']}")
            _fact(screen, "can", "", ", ".join(one["capabilities"]) or "nothing", wide)
            for name, kind, does in facts:
                _fact(screen, name, kind, does, wide)


def _steps(screen: Screen, data: Sequence[Mapping[str, Any]]) -> None:
    """The sentence is what a person types, so it is never cut; what the step does may be, or it
    stands below when it has no room."""
    rows: list[Row] = [
        [str(one["keyword"]).upper(), one["pattern"], _dim(one["description"])] for one in data
    ]
    taken = sum(max(columns_of(_text(row[index])) for row in rows) + 2 for index in (0, 1))
    if screen.width is None or taken + READABLE <= screen.width:
        _put(screen, rows, ("keyword", "sentence", "what it does"), whole=(0, 1))
        return
    for keyword, text, does in (map(_text, row) for row in rows):
        more = [does] if does else []
        screen.write("\n".join(sentence(screen, keyword, text, more, _indent(rows))))


def _settings(
    items: Sequence[Mapping[str, Any]], prefix: str = ""
) -> Iterator[tuple[str, str, str]]:
    """The settings of a driver: name, type with its default, and what it is for."""
    for item in items:
        name = f"{prefix}{item['name']}"
        if item["type"] == "group":
            yield from _settings(item["children"], f"{name}.")
            continue
        facts = [item["type"]]
        facts.append("required" if item["required"] else f"default {json.dumps(item['default'])}")
        if item["secret"]:
            facts.append("secret")
        yield name, ", ".join(facts), lower(item["doc"] or "")


def _fact(screen: Screen, name: str, kind: str, text: str, wide: int) -> None:
    """A name and what it is, which goes on under itself; below the name in a narrow terminal."""
    indent = 4 if screen.narrow else wide
    if kind and text:
        lines = below(screen, Told(f"{kind}:", text), indent)
    elif kind:
        lines = screen.under(kind, indent)
    else:
        lines = [" " * indent + line for line in screen.wrap(text, indent)]
    if screen.narrow:
        lines = [f"  {name}", *lines]
    else:
        lines[0] = f"  {name}".ljust(wide) + lines[0][wide:]
    screen.write("\n".join(lines))


def catalog(entries: Sequence[Mapping[str, Any]]) -> None:
    """`skein catalog`: every step, by its kind."""
    screen = output()
    kinds = list(dict.fromkeys(entry["kind"] for entry in entries))
    for number, kind in enumerate(kinds):
        steps = [entry for entry in entries if entry["kind"] == kind]
        if number:
            screen.write("\n")
        count = f"{len(steps)} step{'' if len(steps) == 1 else 's'}"
        screen.write("\n".join(heading(screen, str(kind).capitalize(), count, group=True)))
        for entry in steps:
            screen.write()
            describe(entry, usual=False)


def describe(
    entry: Mapping[str, Any], bindings: Mapping[str, str] | None = None, usual: bool = True
) -> None:
    """One step, as `skein describe` shows it: its name, its sentence, what it does, its values.
    `bindings`: what each parameter is in the line that was asked for. `usual`: also what is the
    same for most steps; `skein catalog` leaves it out."""
    screen = output()
    _headed(screen, entry["name"])
    for text in entry["examples"] or [f"{entry['keyword'].upper()} {entry['pattern']}"]:
        _plain(screen, text)
    for text in (entry["description"], entry.get("details")):
        for part in (text or "").splitlines():
            _plain(screen, part)
    params, given = entry["params"], bindings or {}
    values = [(one["name"], one["type"], lower(one["description"]), one["rules"]) for one in params]
    rules = entry.get("output_rules") or {}
    outputs = [(name, kind, "", rules.get(name, "")) for name, kind in entry["outputs"].items()]
    # The columns of both stand under each other.
    least = {
        at: max((columns_of(one[at]) for one in (*values, *outputs)), default=0) for at in (0, 1)
    }
    least[0] = max(least[0], columns_of("parameter" if params else "output"))
    _values(screen, ("parameter", "type", "what it is"), values, least)
    if params and outputs:
        screen.write()
    _values(screen, ("output", "type", ""), outputs, least)
    if given:
        bound: list[Row] = [[name, value] for name, value in given.items()]
        _put(screen, bound, ("parameter", "in this line"), indent=2, wraps=1)
    codes = ", ".join(f"{code} {name}" for code, name in sorted(entry["codes"].items()))
    drivers = "; ".join(
        f"{name} ({', '.join(can)}{', optional' * (name in entry['optional_drivers'])})"
        for name, can in entry["drivers"].items()
    )
    facts = [
        f"codes: 0 ok, 1 failed{', ' + codes if codes else ''}" if codes or usual else "",
        f"drivers: {drivers or 'none'}" if drivers or usual else "",
        f"with a binding for each: WITH {entry['using']}" if entry["using"] else "",
        f"key of a bare ONCE: {entry['once']}" if entry["once"] else "",
        f"safe: {'yes' if entry['safe'] else 'no'}" if usual or not entry["safe"] else "",
        "takes a data table: yes" if entry.get("table") else "",
    ]
    _under(screen, facts, 2)
    name = str(entry["id"])  # that of a step of the project has 64 letters of a hash in it
    if screen.width is not None:
        name = cut_middle(name, screen.measure - len("  id: "))
    screen.write(f"  {screen.paint(f'id: {name}', 'dim')}")


def _plain(screen: Screen, text: str) -> None:
    for line in screen.wrap(text, 2):
        screen.write(f"  {line}".rstrip())


def _values(
    screen: Screen,
    heads: tuple[str, str, str],
    values: Sequence[tuple[str, str, str, str]],
    least: Mapping[int, int],
) -> None:
    """The parameters or the outputs of a step: name, type, what it is; its rules below it."""
    if not values:
        _under(screen, [f"{heads[0]}s: none"], 2)
        return
    said = any(text for _, _, text, _ in values)
    rows: list[Row] = [
        [name, _dim(kind), *([text] if said else [])] for name, kind, text, _ in values
    ]
    names = heads if said else heads[:2]
    taken = sum(max(least[at], columns_of(heads[at])) + 2 for at in (0, 1))
    if screen.width is None or 2 + taken + READABLE * said <= screen.width:
        wraps = 2 if said else None
        head, *lines = table(screen, rows, names, indent=2, least=least, wraps=wraps)
    else:  # no room for a third column: the text stands below its name
        head, *lines = table(screen, [row[:2] for row in rows], names[:2], indent=2, least=least)
        below_it = ["".join(f"\n    {x}" for x in screen.wrap(text, 4)) for *_, text, _ in values]
        lines = [
            line + (more if more.strip() else "")
            for line, more in zip(lines, below_it, strict=True)
        ]
    screen.write(head)
    for line, (*_, rules) in zip(lines, values, strict=True):
        screen.write(line)
        if rules:
            _under(screen, [f"rules: {rules}"], 4)


def pages(found: Iterable[str]) -> None:
    """The pages of `skein docs --check` that are not as the package has them."""
    rows: list[Row] = []
    for line in found:
        word, _, page = line.partition(": ")
        rows.append([Cell.state(word), page])
    _put(output(), rows, least={0: STATE - 2})
