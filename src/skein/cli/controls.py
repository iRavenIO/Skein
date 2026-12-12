"""The run controls of the CLI (docs/21): the `--pause` prompt, the stop messages, and the
commands `resume`, `rerun` and `show`. The terminal check is a parameter: `skein.cli`
passes its own `_is_terminal`, which tests replace."""

import argparse
import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from skein.api import Run, Skein
from skein.cli.common import _problems, _root
from skein.model.controls import Stop
from skein.model.plan import Problem
from skein.storage.logs import Console
from skein.storage.show import outputs_cell as _show_cell

PROMPT = "[Enter] next line · c continue to the end · s show the line · q quit (resume later)"


def _after_stop(
    sk: Skein,
    run: Run,
    stop: Stop | None,
    terminal: Callable[[], bool],
    ask: Callable[[str], str] | None = None,
) -> int:
    """What follows a run or a resume: with `--pause` in a terminal, ask at every stop and
    go on in this process (docs/21 · `skein run --pause`); otherwise the stop message. The
    terminal check and the input are parameters, so tests need no terminal."""
    is_terminal = terminal
    read = ask or input
    # A session started with --pause asks at every stop, also at the --to line after `c`.
    asking = stop is not None and stop.every
    while run.stopped is not None and stop is not None and asking and is_terminal():
        print(_line_row(run, run.stopped, sk))
        answer = _answer(read)
        while answer == "s":
            print(_line_text(run, run.stopped, sk))
            answer = _answer(read)
        if answer == "q":
            break
        assert run.id is not None
        if answer == "c":
            to = min(stop.lines) if stop.lines else None
            stop = Stop.to(to) if to is not None and to != run.stopped["line"] else None
        run = sk.resume(run.id, console=Console(), stop=stop)
        if run.problems:
            _problems(run.problems)
    _stop_message(run, stop)
    return run.exit_status


def _answer(read: Callable[[str], str]) -> str:
    """Enter is "", then c, s or q; the end of input and Ctrl-C are q."""
    while True:
        try:
            answer = read(PROMPT + " ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return "q"
        if answer in ("", "c", "s", "q"):
            return answer
        print("answer with Enter, c, s or q")


def _line_row(run: Run, stopped: dict[str, Any], sk: Skein | None = None) -> str:
    """One line's summary: status, time and outputs, as one row of `skein show`."""
    if sk is not None and run.id is not None:
        try:
            shown = sk.show(run.id)
        except ValueError:
            shown = None
        row = (
            next((r for r in reversed(shown.rows) if r.line == stopped["line"]), None)
            if shown
            else None
        )
        if row is not None:
            key = f" [{row.key}]" if row.key else ""
            cell = _show_cell(row)
            return f"line {row.line}{key} {row.state} in {row.seconds:.1f} s" + (
                f" · {cell}" if cell else ""
            )
    line = stopped["line"]
    key = f" [{stopped['key']}]" if stopped.get("key") else ""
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


def _stop_message(run: Run, stop: Stop | None) -> None:
    """After a stop, how to go on; after a run that ended without reaching its stop line,
    which line did not run (docs/21 · `skein run --to`)."""
    if run.stopped is not None:
        key = f" [{run.stopped['key']}]" if run.stopped.get("key") else ""
        print(f"stopped after line {run.stopped['line']}{key}; continue: skein resume {run.id}")
    elif stop is not None and stop.lines and run.status in ("passed", "failed", "skipped"):
        ran = {execution["line"] for execution in run.executions}
        for line in sorted(stop.lines - ran):
            print(f"line {line} did not run")


def _resume(
    args: argparse.Namespace, parser: argparse.ArgumentParser, terminal: Callable[[], bool]
) -> int:
    if bool(args.run_id) == args.paused:
        parser.error("give a run id or --paused")
    sk = Skein(_root(None), env_file=args.env, wait=args.wait)
    if args.run_id == "last":
        args.run_id = sk.last_run()
        if args.run_id is None:
            print(f"skein: no runs in {sk.runs_dir()}")
            return 2
    ids = [args.run_id] if args.run_id else [r["id"] for r in sk.list_runs("paused")]
    worst = 0
    if (args.to is not None or args.pause) and len(ids) != 1:
        print("skein: --to and --pause work on one run; give its run id")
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
            console=Console(),
            force=args.force,
            rerun_interrupted=args.rerun_interrupted,
            stop=stop,
        )
        if run.problems:
            _problems(run.problems)
        worst = max(worst, _after_stop(sk, run, stop, terminal))
    return worst


def _show(args: argparse.Namespace) -> int:
    """`skein show [<run|last>] [<stop>] [--pass N] [--log] [--json]` (docs/21)."""
    sk = Skein(_root(None))
    try:
        shown = sk.show(args.run_id, args.stop, args.pass_)
    except ValueError as error:
        print(f"skein show: {error}")
        return 2
    if args.json:
        print(json.dumps(shown.json(), indent=2, ensure_ascii=False))
    else:
        print(shown.text(0 if args.log else 40), end="")
    return 0


def _rerun(args: argparse.Namespace, terminal: Callable[[], bool]) -> int:
    """`skein rerun <run|last> --from <stop>` (docs/21)."""
    sk = Skein(_root(None), env_file=args.env, wait=args.wait)
    run_id = sk.last_run() if args.run_id == "last" else args.run_id
    if not run_id:
        print(f"skein: no runs in {sk.runs_dir()}")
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
        console=Console(),
    )
    if run.problems:
        _problems(run.problems)
    if run.status == "invalid":
        return run.exit_status
    return _after_stop(sk, run, stop, terminal)
