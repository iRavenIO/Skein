"""`skein part` (docs/21 · A run in parts): a run that goes on from job to job. `start`, `next`
and `end` finish with one line of JSON, for the platform; `list` shows the parts of a flow."""

import argparse
import json
import os
import sys
from collections.abc import Iterator
from dataclasses import asdict, replace
from pathlib import Path

from skein import look
from skein.api import Run, Skein
from skein.api.standing import standing, stands_past
from skein.cli import views
from skein.cli.ci import console_for
from skein.cli.common import (
    NoProject,
    _problems,
    _root,
    absolute,
    run_inputs,
    run_named,
    stopped_by,
    with_commands,
)
from skein.cli.controls import _after_stop, nowhere, run_failed
from skein.cli.reasons import reasons, refused
from skein.look.command import in_ci
from skein.look.say import done
from skein.look.screen import is_terminal
from skein.model.controls import Stop
from skein.model.plan import Problem
from skein.storage.logs import Console

OVER = ("passed", "failed", "skipped")
NEXT = "skein part next"


def part(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.action == "list":
        return _list(args)
    run = Run(None, None, "invalid", 2)
    status = 2
    for target in _targets(args):
        if not _writable(target):
            look.failure(
                f"skein part {args.action}: cannot write {target}",
                "The platform reads the answer of the part from this file.",
                "Name a file that can be written, in a folder that exists.",
            )
            args.dotenv = None
            return _told(args, run, "failed", 2, 2, write=False)
    try:
        if args.action == "start":
            run = _start(args, parser)
        elif args.action == "next":
            run, status = _next(args)
            return _told(args, run, *_state(run), status)
        else:
            run, state, code = _end(args)
            return _told(args, run, state, code, code)
    except NoProject as error:
        look.failure(str(error), *reasons(str(error)))
    except ValueError as error:
        refused(error)
    state, code = _state(run)
    return _told(args, run, state, code, code if state == "failed" else 0)


def _list(args: argparse.Namespace) -> int:
    """`skein part list`: the parts of a flow. It runs nothing."""
    try:
        found = Skein(_root(args.flow, args.root), env_file=args.env).parts(absolute(args.flow))
    except ValueError as error:
        refused(error)
        return 2
    if args.json:
        data = {
            "parts": [asdict(one) for one in found.parts],
            "whole": list(found.whole),
            "apart": list(found.apart),
        }
        print(json.dumps(data, indent=2, ensure_ascii=False))
    elif look.out().person:
        views.parts(found.parts)
        for reason in (*(f"one job: {one}" for one in found.whole), *found.apart):
            look.out().write("\n".join(look.out().wrap(reason, 0)))
    else:
        screen = look.out()
        rows = [
            (
                look.Cell(f"line {one.line}", "name"),
                one.title,
                ", ".join(one.requires) or "-",
                ", ".join(one.secrets) or "-",
                "yes" if one.needs_store else "-",
            )
            for one in found.parts
        ]
        heads = ("part", "lines", "requires", "secrets", "store")
        if rows:
            screen.write("\n".join(look.table(screen, rows, heads=heads, wraps=1)))
        for reason in found.whole:
            screen.write(f"one job: {reason}")
        for reason in found.apart:
            screen.write(reason)
    if found.problems:
        stopped_by(found.problems)
    return 2 if found.problems else 0


def _state(run: Run) -> tuple[str, int]:
    """What the platform is told: the state, and the exit status that the run has ended with."""
    if run.status == "passed" and run.exit_status == 5:
        return "problems", 5
    if run.status in ("passed", "skipped", "paused"):
        return run.status, 0
    return "failed", run.exit_status or 2


def _targets(args: argparse.Namespace) -> Iterator[Path]:
    """The files that the platform reads the answer from."""
    if where := os.environ.get("GITHUB_OUTPUT"):
        yield Path(where)
    if args.dotenv is not None:
        yield absolute(args.dotenv)


def _writable(target: Path) -> bool:
    if target.exists():
        return not target.is_dir() and os.access(target, os.W_OK)
    return target.parent.is_dir() and os.access(target.parent, os.W_OK)


def _told(
    args: argparse.Namespace,
    run: Run,
    state: str,
    code: int,
    status: int,
    write: bool = True,
) -> int:
    """Write the answer where the platform reads it; the JSON is the last line of the output. A
    person in a terminal has read the result in words, so there is no JSON without `--json`."""
    values = {"run": run.id or "", "state": state, "exit": str(code)}
    values = {name: " ".join(value.splitlines()) for name, value in values.items() if value}
    if write:
        try:
            _write(args, values)
        except OSError as error:
            look.failure(
                f"skein part {args.action}: cannot write the answer",
                str(error),
                "Take the answer from the last line of this output."
                if _json_line(args)
                else "Correct it, then run the command again.",
            )
            status = 2
    stopped = run.stopped["line"] if run.stopped is not None else None
    answer = {"run": run.id, "state": state, "exit": code, "stopped": stopped}
    if _json_line(args):
        print(json.dumps(answer), flush=True)
    return status


def _json_line(args: argparse.Namespace) -> bool:
    """Whether the answer is written as JSON too."""
    return args.json or not is_terminal(sys.stdout) or in_ci(os.environ)


def _write(args: argparse.Namespace, values: dict[str, str]) -> None:
    if where := os.environ.get("GITHUB_OUTPUT"):
        with open(where, "a", encoding="utf-8") as stream:
            stream.writelines(f"{name}={value}\n" for name, value in values.items())
    if args.dotenv is not None:
        text = "".join(f"SKEIN_{name.upper()}={value}\n" for name, value in values.items())
        absolute(args.dotenv).write_text(text, encoding="utf-8")


def _project(args: argparse.Namespace, path: str | None) -> Skein:
    # A `WAIT` line waits inside the job of its part.
    return Skein(_root(path, args.root), env_file=args.env, wait="block")


def _console(args: argparse.Namespace) -> Console:
    console = console_for(args.ci_sections, os.environ)
    console.goes_on = True  # a pause ends this command with status 0
    return console


def _refused(problem: Problem, run_id: str | None = None) -> Run:
    _problems([problem])
    return Run(run_id, None, "invalid", 2)


def _start(args: argparse.Namespace, parser: argparse.ArgumentParser) -> Run:
    sk = _project(args, args.flow)
    flow, inputs = absolute(args.flow), run_inputs(args.input, parser)
    stop = None
    if args.to is not None:
        found = sk.resolve_stop(args.to, flow=flow, inputs=inputs)
        if isinstance(found, Problem):
            return _refused(found)
        stop = Stop.to(found[0])
    return _ran(sk, sk.run(flow, inputs, console=_console(args), stop=stop), stop)


def _ran(sk: Skein, run: Run, stop: Stop | None) -> Run:
    if run.problems:
        stopped_by(with_commands(run.problems))
    _after_stop(sk, run, stop, nowhere, go_on=NEXT)
    return run


def _asked(args: argparse.Namespace) -> tuple[Skein, str, Run]:
    sk = _project(args, None)
    run_id = args.run_id
    if run_id == "last":
        run_id = sk.last_run() or run_id
    run_id = run_named(sk, run_id)
    found = standing(sk, run_id)
    if found.problems:
        stopped_by(found.problems)
    return sk, run_id, found


def _next(args: argparse.Namespace) -> tuple[Run, int]:
    sk, run_id, found = _asked(args)
    if found.problems:
        return found, 2
    if found.status in OVER:
        state, code = _state(found)
        failed = state == "failed"  # a job that is done again must not turn green
        done("failed" if failed else "ok", f"run {run_id} is over ({state}); nothing to do")
        return found, code if failed else 0
    stop = None
    if args.to is not None:
        at = sk.resolve_stop(args.to, run_id=run_id)
        if isinstance(at, Problem):
            return _refused(at, run_id), 2
        if stands_past(found, at[0]):
            done("ok", f"run {run_id} is at line {at[0]} or past it; nothing to do")
            return replace(found, status="paused"), 0
        stop = Stop.to(at[0])
    run = _ran(sk, sk.resume(run_id, console=_console(args), stop=stop), stop)
    state, code = _state(run)
    return run, code if state == "failed" else 0


def _end(args: argparse.Namespace) -> tuple[Run, str, int]:
    sk, run_id, found = _asked(args)
    if found.problems:
        return found, "failed", 2
    if found.status not in OVER:
        paused = found.status == "paused"
        look.failure(
            f"skein part end: run {run_id} {'is still paused' if paused else 'has not ended'}",
            "Only a run that is over has an exit status.",
            f"Go on with: {NEXT} {run_id}",
        )
        return found, "paused" if paused else "failed", 2
    state = _state(found)[0]
    if look.out().person and state in ("passed", "failed", "skipped"):
        done(state, f"run {run_id}")
    else:
        done("ok" if found.exit_status == 0 else "failed", f"run {run_id}: {state}")
    run_failed(sk, found)
    return found, state, found.exit_status
