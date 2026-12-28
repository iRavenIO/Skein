"""The run controls of the CLI (docs/21): the `--pause` prompt, the stop messages, and the
commands `resume`, `rerun` and `show`. The terminal check is a parameter: `skein.cli`
passes its own `_is_terminal`, which tests replace."""

import argparse
import contextlib
import json
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from skein import look
from skein.api import Run, Skein
from skein.cli import views
from skein.cli.common import _problems, _root, absolute, most_severe, run_named, stopped_by
from skein.cli.reasons import refused
from skein.look.codes import FAILURES
from skein.look.failures import UNKNOWN
from skein.look.say import Next, below, done, ended
from skein.look.screen import emit, json_text
from skein.model.controls import Stop
from skein.model.plan import Problem
from skein.storage.journal import MAIN
from skein.storage.logs import Console
from skein.storage.show import Execution
from skein.storage.show import outputs_cell as _show_cell

LOG_LINES = 40  # of each log, without --log
PROMPT = "[Enter] next line · c continue to the end · s show the line · q quit (resume later)"
KEYS = (("Enter", "next line"), ("c", "to the end"), ("s", "show the line"), ("q", "quit"))


def _after_stop(
    sk: Skein,
    run: Run,
    stop: Stop | None,
    terminal: Callable[[], bool],
    ask: Callable[[str], str] | None = None,
    go_on: str = "skein resume",
) -> int:
    """What follows a run or a resume: with `--pause` in a terminal, ask at every stop and
    go on in this process (docs/21 · `skein run --pause`); otherwise the stop message. The
    terminal check and the input are parameters, so tests need no terminal."""
    is_terminal = terminal
    read = ask or input
    # A session started with --pause asks at every stop, also at the --to line after `c`.
    asking = stop is not None and stop.every
    asked = False
    while run.stopped is not None and stop is not None and asking and is_terminal():
        if not look.out().person:  # else the view of the run has the line
            emit(_line_row(run, run.stopped, sk))
        answer = _answer(read)
        while answer == "s":
            _show_line(run, run.stopped, sk)
            answer = _answer(read)
        if answer == "q":
            asked = True
            break
        assert run.id is not None
        if answer == "c":
            to = min(stop.lines) if stop.lines else None
            stop = Stop.to(to) if to is not None and to != run.stopped["line"] else None
        run = sk.resume(run.id, console=Console(failure_follows=True), stop=stop)
        if run.problems:
            stopped_by(run.problems)
    _stop_message(run, stop, asked, go_on)
    if run.id is not None and run.stopped is None and run.status == "paused":
        _waits(sk, run.id)
    run_failed(sk, run)
    return run.exit_status


def _waits(sk: Skein, run_id: str) -> None:
    """How to go on with a run that waits for something outside it."""
    try:
        waiting = sk.show(run_id).data.get("waiting") or {}
    except ValueError:
        return
    screen, go_on = look.out(), f"skein resume {run_id}"
    if screen.person:
        later = Next(views.GO_ON, go_on)
        screen.write("\n".join(below(screen, later)))
    elif "line" in waiting:
        screen.write(f"waiting at line {waiting['line']}; continue: {go_on}")


def run_failed(sk: Skein, run: Run, do: str = "", sentence: str = "") -> None:
    """A failed run in three lines: the line that failed first, why, and what to do now."""
    failure = run.failure
    if failure is None or run.status != "failed" or run.id is None:
        return
    place, line = "", None
    with contextlib.suppress(ValueError, OSError):
        shown = sk.show(run.id)
        place = str(absolute(Path(sk.root) / str(shown.data.get("feature"))))
        failed = [e for e in shown.executions if e.result == "failed" and not e.run_line]
        named = [e for e in failed if failure.step in (e.key, e.step)] or failed
        line = named[-1].line if named else None
        at = [b.line.location for b in shown.plan.lines if b.line.location.line == line]
        place += f":{line}:{at[0].column}" if at else ""
    if do:
        pass
    elif failure.reason == "interrupted":
        do = f"Go on with: skein resume {run.id}"
    elif line is None:
        do = f"See what it did: skein show {run.id}"
    else:
        do = f"Correct it, then run from this line: skein rerun {run.id} --from {line}"
    if sentence and look.err().person:  # the file of `step` is not one that a person wrote
        place = sentence
    message = failure.message or "no message"
    person = look.err().person and failure.reason == "failed"
    what = message if person else f"{failure.reason}: {message}"
    word = "" if look.out().person else "failed"  # for a person the result above it has the word
    why = FAILURES.get(failure.reason, UNKNOWN)
    look.failure(what, why, do, place=place, word=word, ends=False)


def question(screen: look.Screen) -> str:
    """The prompt. For a person each key is bold and its word dim, on one line; a new line begins
    between two choices where the terminal is too narrow."""
    if not screen.person:
        return PROMPT
    text, used = "", 0
    for key, does in KEYS:
        choice = f"{screen.paint(key, 'name')} {screen.paint(does, 'dim')}"
        taken = len(key) + 1 + len(does)
        if not text:
            text, used = choice, taken
        elif screen.width is None or used + 3 + taken < screen.width:
            text, used = f"{text}   {choice}", used + 3 + taken
        else:
            text, used = f"{text}\n{choice}", taken
    return text


def _answer(read: Callable[[str], str]) -> str:
    """Enter is "", then c, s or q; the end of input and Ctrl-C are q."""
    screen = look.out()
    screen.gap()
    while True:
        try:
            answer = read(question(screen) + " ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            emit()
            screen.end_group()
            return "q"
        screen.end_group()  # the question and its answer
        if answer in ("", "c", "s", "q"):
            return answer
        emit("answer with Enter, c, s or q")


def _line_row(run: Run, stopped: dict[str, Any], sk: Skein | None = None) -> str:
    """One line's summary: status, time and outputs, as one row of `skein show`."""
    if sk is not None and run.id is not None:
        try:
            shown = sk.show(run.id)
        except ValueError:
            shown = None
        row = (
            next((r for r in reversed(shown.rows) if _stopped_at(r, stopped)), None)
            if shown
            else None
        )
        if row is not None:
            key = (f" [{row.key}]" if row.key else "") + _branch(stopped)
            cell = _show_cell(row)
            return f"line {row.line}{key} {row.state} in {row.seconds:.1f} s" + (
                f" · {cell}" if cell else ""
            )
    line = stopped["line"]
    key = (f" [{stopped['key']}]" if stopped.get("key") else "") + _branch(stopped)
    execution = next((e for e in reversed(run.executions) if e["line"] == line), None)
    status, seconds, outputs = "passed", 0.0, ""
    if execution is not None:
        result = (execution["attempts"][-1]["result"] or {}) if execution["attempts"] else {}
        status = "failed" if result.get("code") == 1 else "passed"
        seconds = _seconds(execution.get("started"), execution.get("ended"))
        outputs = ", ".join(execution["outputs"] or {})
    if "passes" in stopped:
        outputs = f"{stopped['passes']} passes, {stopped['failed']} failed"
    tail = f" · {outputs}" if outputs else ""
    return f"line {line}{key} {status} in {seconds:.1f} s{tail}"


def _stopped_at(row: Execution, stopped: dict[str, Any]) -> bool:
    return (row.line, row.branch) == (stopped["line"], stopped.get("branch", MAIN))


def _branch(stopped: dict[str, Any]) -> str:
    return f" in branch {stopped['branch']}" if "branch" in stopped else ""


def _show_line(run: Run, stopped: dict[str, Any], sk: Skein) -> None:
    if look.out().person and run.id is not None:
        with contextlib.suppress(ValueError):
            views.show(sk.show(run.id, str(stopped["line"])), LOG_LINES)
            return
    emit(_line_text(run, stopped, sk))


def _line_text(run: Run, stopped: dict[str, Any], sk: Skein | None = None) -> str:
    """Everything about the stopped line: `skein show <run> <line>`."""
    if sk is not None and run.id is not None:
        try:
            return sk.show(run.id, str(stopped["line"])).text().rstrip("\n")
        except ValueError:
            pass
    found = [e for e in run.executions if e["line"] == stopped["line"]]
    return json.dumps(found, indent=2, ensure_ascii=False)


def _seconds(start: str | None, end: str | None) -> float:
    if not start or not end:
        return 0.0
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def _stop_message(
    run: Run, stop: Stop | None, asked: bool = False, go_on: str = "skein resume"
) -> None:
    """After a stop, how to go on; after a run that ended without reaching its stop line,
    which line did not run (docs/21 · `skein run --to`). `asked`: the person has quit, so the
    end of the run no longer stands above."""
    if run.stopped is not None:
        key = (f" [{run.stopped['key']}]" if run.stopped.get("key") else "") + _branch(run.stopped)
        screen = look.out()
        stopped, go_on = f"stopped after line {run.stopped['line']}{key}", f"{go_on} {run.id}"
        if not screen.person:
            screen.write(f"{stopped}; continue: {go_on}")
        elif asked:
            ended(screen, "paused", stopped, [Next("continue:", go_on)])
        else:
            screen.write("\n".join(below(screen, Next(f"{stopped}; continue:", go_on))))
    elif stop is not None and stop.lines and run.status in ("passed", "failed", "skipped"):
        ran = {execution["line"] for execution in run.executions}
        for line in sorted(stop.lines - ran):
            said = f"line {line} did not run"  # `skipped` is for a line that was reached
            if look.out().person:
                look.out().write(said)
            else:
                look.say("skipped", said)


def nowhere() -> bool:
    """In place of the test for a terminal: a run whose engine is elsewhere is not continued line
    by line from here."""
    return False


def _resume(
    args: argparse.Namespace, parser: argparse.ArgumentParser, terminal: Callable[[], bool]
) -> int:
    if bool(args.run_id) == args.paused:
        parser.error("give a run id or --paused")
    follow = args.wait == "follow"
    if follow and args.on is None:
        look.failure(
            "skein: --wait needs block or exit; alone it follows an engine started with --on",
            "Without --on the run goes on here, so there is nothing to follow.",
            "Add block or exit after --wait, or remove it.",
        )
        return 2
    wait = None if follow else args.wait
    sk = Skein(_root(None, args.root), env_file=args.env, wait=wait)
    try:
        if args.run_id == "last":
            args.run_id = sk.last_run()
            if args.run_id is None:
                refused(f"no runs in {sk.runs_dir()}")
                return 2
        ids = (
            [run_named(sk, args.run_id)]
            if args.run_id
            else [r["id"] for r in sk.list_runs("paused")]
        )
    except ValueError as error:
        refused(error)
        return 2
    worst = 0
    if args.paused and not ids and look.out().person:
        look.out().write("No run is paused.")
    if (args.to is not None or args.pause) and len(ids) != 1:
        look.failure(
            "skein: --to and --pause work on one run; give its run id",
            f"{len(ids)} runs are paused, and the line to stop at is a line of one run.",
            "See their ids with: skein runs --status paused",
        )
        return 2
    for run_id in ids:
        stop: Stop | None = None
        if args.to is not None:
            found = sk.resolve_stop(args.to, run_id=run_id)
            if isinstance(found, Problem):
                _problems([found])
                return 2
            stop = Stop.to(found[0])
        if args.pause:
            stop = Stop.pause(min(stop.lines) if stop is not None else None)
        run = sk.resume(
            run_id,
            console=Console(failure_follows=True),
            force=args.force,
            rerun_interrupted=args.rerun_interrupted,
            stop=stop,
            on=args.on,
            follow=follow,
        )
        if run.problems:
            _not_gone_on(run)
        asks = terminal if args.on is None else nowhere
        worst = most_severe(worst, _after_stop(sk, run, stop, asks))
    return worst


def _not_gone_on(run: Run) -> None:
    """What stopped `resume` or `rerun`. For a person an unknown run reads as `show` says it, and
    a start that is no line says what `rerun` needs."""
    if look.err().person and len(run.problems) == 1:
        (found,) = run.problems
        if found.code == "R001" and found.message.startswith("no run "):
            refused(found.message)
            return
        if found.code == "P033" and (at := found.location) is not None:
            look.failure(
                found.message,
                "A run starts again only from a line that it executes.",
                found.hint or "",
                place=f"{at.file}:{at.line}:{at.column}",
                code=found.code,
            )
            return
    stopped_by(run.problems)


def _show(args: argparse.Namespace) -> int:
    """`skein show [<run|last>] [<stop>] [--pass N] [--log] [--json]` (docs/21)."""
    sk = Skein(_root(None, args.root))
    try:
        shown = sk.show(run_named(sk, args.run_id), args.stop, args.pass_)
    except ValueError as error:
        refused(error, "skein show")
        return 2
    if shown.unreached:
        said = "the run store did not answer; this is what this computer has"
        emit(f"skein show: {said}", file=sys.stderr)
    if args.json:
        print(json_text(shown.json(), indent=2, ensure_ascii=False))
    elif look.out().person:
        views.show(shown, 0 if args.log else LOG_LINES)
    else:
        emit(shown.text(0 if args.log else LOG_LINES), end="")
    return 0


def _rerun(args: argparse.Namespace, terminal: Callable[[], bool]) -> int:
    """`skein rerun <run|last> --from <stop>` (docs/21)."""
    sk = Skein(_root(None, args.root), env_file=args.env, wait=args.wait)
    try:
        run_id = sk.last_run() if args.run_id == "last" else run_named(sk, args.run_id)
    except ValueError as error:
        refused(error)
        return 2
    if not run_id:
        refused(f"no runs in {sk.runs_dir()}")
        return 2
    stop: Stop | None = None
    if args.to is not None:
        found = sk.resolve_stop(args.to, run_id=run_id)
        if isinstance(found, Problem):
            _problems([found])
            return 2
        stop = Stop.to(found[0])
    if args.pause:
        stop = Stop.pause(min(stop.lines) if stop is not None else None)
    run = sk.rerun(
        run_id,
        args.frm,
        stop=stop,
        cache=False if args.no_cache else None,
        console=Console(failure_follows=True),
    )
    if run.problems:
        _not_gone_on(run)
    if run.status == "invalid":
        return run.exit_status
    return _after_stop(sk, run, stop, terminal)


def _export(args: argparse.Namespace) -> int:
    try:
        sk = Skein(_root(None, args.root))
        files = sk.export(
            run_named(sk, args.run_id),
            absolute(args.dir),
            args.include.split(","),
            args.archive,
            args.force,
        )
    except (OSError, ValueError) as error:
        refused(error)
        return 2
    _exported(files, args.dir)
    return 0


def export_passed(sk: Skein, run_id: str, folder: Path) -> int:
    """`run --export`: the returned values of a run that passed; nothing after a skip."""
    if sk.show(run_id).data.get("status") != "passed":
        return 0
    try:
        files = sk.export(run_id, folder)
    except (OSError, ValueError) as error:
        refused(error)
        return 2
    _exported(files, str(folder))
    return 0


def _exported(files: list[Path], folder: str) -> None:
    if not files:
        look.say("skipped", "nothing to export: the run returned no value")
        return
    done("ok", f"exported {len(files)} file{'s' if len(files) != 1 else ''} to {folder}")
