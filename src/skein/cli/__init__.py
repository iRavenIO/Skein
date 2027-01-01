"""`skein`: finds the command, and runs a flow."""

import argparse
import contextlib
import json
import os
import signal
import sys
import threading
import traceback
from collections.abc import Iterator, Sequence
from importlib.metadata import entry_points
from typing import Any

from skein import look
from skein.api import Skein
from skein.cli import listing, views
from skein.cli.arguments import first_words, parser_of
from skein.cli.check import given_text, position, print_problems, scope
from skein.cli.ci import console_for
from skein.cli.common import (
    NoProject,
    _problems,
    _root,
    absolute,
    most_severe,
    run_inputs,
    stopped_by,
    with_commands,
)
from skein.cli.controls import PROMPT as PROMPT
from skein.cli.controls import _after_stop as _after_stop
from skein.cli.controls import _answer as _answer
from skein.cli.controls import _export, _rerun, _resume, _show, export_passed, nowhere, run_failed
from skein.cli.controls import _line_row as _line_row
from skein.cli.controls import _line_text as _line_text
from skein.cli.controls import _stop_message as _stop_message
from skein.cli.migrate import extension, flow
from skein.cli.migrate_sublines import requires, with_binding
from skein.cli.part import part
from skein.cli.reasons import reasons, refused
from skein.cli.results import run_object
from skein.look.codes import CODES
from skein.look.command import started
from skein.look.failures import AGAIN, UNKNOWN
from skein.look.parser import color_in
from skein.look.say import done
from skein.look.screen import COLORS, emit, is_terminal, json_text, one_line, set_color
from skein.model.controls import Stop
from skein.model.plan import Problem
from skein.model.stores import StoreError
from skein.registry.catalog import catalog_json, catalog_markdown
from skein.sdk.command import GROUP as COMMANDS
from skein.sdk.command import Command
from skein.storage.export import check_target
from skein.storage.logs import Console
from skein.storage.segments import JournalError

MIGRATE = {"extension": extension, "flow": flow, "requires": requires, "with": with_binding}


@contextlib.contextmanager
def _sigterm_as_ctrl_c() -> Iterator[None]:
    """A run that is told to end stops its jobs and stays resumable (docs/15). Only the main
    thread may set a signal handler."""
    if threading.current_thread() is not threading.main_thread():
        yield
        return

    def end(*_: object) -> None:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # let it finish what it does about the first
        raise KeyboardInterrupt

    before = signal.signal(signal.SIGTERM, end)
    try:
        yield
    finally:
        signal.signal(signal.SIGTERM, before)


def _run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """`skein run`. With `--json`, everything for people goes to stderr and stdout gets one
    object at the end; a command that is refused before a flow is planned prints none."""
    if not args.json:
        return _run_flows(args, parser, [])
    done: list[dict[str, Any]] = []
    with contextlib.redirect_stdout(sys.stderr):
        status = _run_flows(args, parser, done)
    if done:
        data = {"exit_status": status, "runs": done} if args.all else done[0]
        print(json_text(data, indent=2, ensure_ascii=False))
    return status


def _run_flows(
    args: argparse.Namespace, parser: argparse.ArgumentParser, done: list[dict[str, Any]]
) -> int:
    drivers: dict[str, str] = {}
    for item in args.driver:
        name, sep, use = item.partition("=")
        if not sep or not name or not use:
            parser.error("--driver must be name=fake:FILE")
        drivers[name] = use
    target = absolute(args.flow)
    if target.is_dir() and not args.all:
        look.failure(
            f"{args.flow} is a folder; add --all to run every flow in it",
            "Without --all the command runs one flow.",
            f"Name a flow, or run: skein run {args.flow} --all",
        )
        return 2
    try:
        wait = None if args.wait == "follow" else args.wait
        sk = Skein(_root(args.flow, args.root), env_file=args.env, drivers=drivers, wait=wait)
    except ValueError as error:
        refused(error)
        return 2
    if args.wait == "follow" and args.on is None:
        look.failure(
            "skein: --wait needs block or exit; alone it follows a run started with --on",
            "Without --on the run is here, so there is nothing to follow.",
            "Add block or exit after --wait, or remove it.",
        )
        return 2
    if args.export is not None and args.on is not None and args.wait != "follow":
        look.failure(
            "skein: --export with --on needs --wait: the run is not over when it is submitted",
            "The returned values are there when the run has ended.",
            "Add --wait, or export later with: skein export last <folder>",
        )
        return 2
    for option in ("sample", "max_parallel"):
        number = getattr(args, option)
        if number is not None and number < 1:
            flag = f"--{option.replace('_', '-')}"
            look.failure(
                f"skein: {flag} needs a number of 1 or more",
                f"With {number} no pass of the run could start.",
                f"Give a higher number, or remove {flag}.",
            )
            return 2
    if (args.to is not None or args.pause) and args.all:
        flag = "--to" if args.to is not None else "--pause"
        look.failure(
            f"skein: {flag} works on one flow; it cannot be used with --all",
            "The line to stop at is a line of one flow.",
            "Name one flow, without --all.",
        )
        return 2
    if args.export is not None:
        if args.all or args.dry_run:
            flag = "--all" if args.all else "--dry-run"
            look.failure(
                f"skein: --export cannot be used with {flag}",
                "The values of several runs would write over each other."
                if args.all
                else "A dry run returns no values.",
                f"Remove --export or {flag}.",
            )
            return 2
        try:
            check_target(absolute(args.export), None, False)
        except ValueError as error:
            refused(str(error).split(";")[0])
            return 2
    inputs = run_inputs(args.input, parser)
    features = sk.flows(target) if target.is_dir() else [target]
    if not features:
        look.failure(
            f"no flow files found in {args.flow}",
            "A flow is a file that ends in .skein.",
            "Name another folder, or write a flow in this one.",
        )
        return 2
    stop: Stop | None = None
    if args.to is not None:
        found = sk.resolve_stop(args.to, flow=features[0], inputs=inputs)
        if isinstance(found, Problem):
            _problems([found])
            return 2
        stop = Stop.to(found[0])
    if args.pause:
        stop = Stop.pause(min(stop.lines) if stop is not None else None)
    worst = 0
    for feature in features:
        look.out().gap()
        try:
            run = sk.run(
                feature,
                inputs,
                console=console_for(args.ci_sections, os.environ),
                dry_run=args.dry_run,
                sample=args.sample,
                cache=False if args.no_cache else None,
                rehash=args.rehash,
                strict=args.strict,
                stop=stop,
                max_parallel=args.max_parallel,
                on=args.on,
                follow=args.wait == "follow",
            )
        except ValueError as error:
            refused(error)
            worst = most_severe(worst, 2)
            continue
        if run.problems:
            stopped_by(with_commands(run.problems))
        terminal = _terminal if args.on is None else nowhere
        status = _after_stop(sk, run, stop, terminal)
        if args.export is not None and run.id is not None and status in (0, 5):
            status = most_severe(status, export_passed(sk, run.id, absolute(args.export)))
        if args.json:
            done.append(run_object(sk, run, feature, status))
        worst = most_severe(worst, status)
    return worst


def _is_terminal() -> bool:
    return is_terminal(sys.stdin) and is_terminal(sys.stdout)


def _terminal() -> bool:
    """`_is_terminal`, looked up when called, so a test can replace it in this module."""
    return _is_terminal()


def _commands(builtins: set[str]) -> dict[str, Command]:
    """The commands of the entry point group `skein.commands` that can be added: not a
    built-in name, registered by one package only, loaded, and a `Command`. One warning
    per name that is not added, on stderr (docs/21 · Command packages)."""
    found: dict[str, list[tuple[str, Any]]] = {}
    for entry in entry_points(group=COMMANDS):
        dist = getattr(getattr(entry, "dist", None), "name", None) or "an unknown package"
        found.setdefault(entry.name, []).append((dist, entry))
    added: dict[str, Command] = {}
    for name, entries in found.items():
        dists = " and ".join(sorted(dist for dist, _ in entries))
        if name in builtins:
            _not_added(name, dists, "it is a built-in command", "A package cannot replace one.")
            continue
        if len(entries) > 1:
            why = "Skein cannot tell which one is meant."
            _not_added(name, dists, "more than one package registers it", why)
            continue
        try:
            command = entries[0][1].load()
        except Exception as error:
            reason = f"it cannot be loaded: {type(error).__name__}: {error}"
            _not_added(name, dists, reason, "The package is not complete, or not for this Skein.")
            continue
        if not isinstance(command, Command):
            reason = "it is not a skein.sdk.Command (help, arguments, run)"
            _not_added(name, dists, reason, "Skein can only add a command of this class.")
            continue
        added[name] = command
    return added


def _not_added(name: str, dists: str, reason: str, why: str) -> None:
    look.failure(
        f'skein: command "{name}" of {dists} is not added: {reason}',
        why,
        f"Install a version of {dists} without this fault, or remove it; the rest works.",
        word="warning",
    )


def _run_command(command: Command, args: argparse.Namespace) -> int:
    """Call a command package's `run`; an exception is exit 4 with the traceback."""
    try:
        return int(command.run(args))
    except Exception as error:
        screen = look.err()
        text = traceback.format_exc().rstrip("\n")
        if screen.person:  # the error may have a text of others, with codes and line ends
            text = "\n".join(screen.paint(one_line(line), "dim") for line in text.split("\n"))
        screen.write(text)
        look.failure(
            f"skein {args.command}: {type(error).__name__}: {error}",
            "The command ended with an error in its own code.",
            "Send the lines above to the authors of its package.",
        )
        return 4


def main(argv: Sequence[str] | None = None) -> int:
    try:
        return _main(argv)
    except NoProject as error:
        look.failure(str(error), *reasons(str(error)))
        return 2
    except (StoreError, JournalError) as error:  # no secret in it (registry/stores.py)
        look.failure(
            f"skein: the run store failed: {error}",
            "The command could not go on without it.",
            "Check that the store can be reached, then run the command again.",
        )
        return 4


def _main(argv: Sequence[str] | None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    set_color(color_in(arguments))
    started()
    # Command packages, after the built-in commands. Not for --version: it loads nothing.
    alone = arguments[:1] == ["--version"]
    parser = parser_of((lambda builtins: {}) if alone else _commands)
    args = parser.parse_args(arguments)
    if args.command is None:
        first_words()
        return 2
    parser.command = f"skein {args.command}"
    writes_json = getattr(args, "json", False) or getattr(args, "format", None) == "json"
    chosen = args.color if args.color in COLORS else "auto"  # a package may have its own option
    set_color(chosen, plain=writes_json is True)
    if getattr(args, "_command", None) is None:  # a package may mean other things by these names
        started(args.__dict__.get("root"), args.__dict__.get("env"), arguments)
    if getattr(args, "_command", None) is not None:
        return _run_command(args._command, args)
    if args.command == "migrate":
        return MIGRATE[args.what](args.project or args.root)
    if args.command == "docs":
        return listing.docs(args.folder, args.out, args.check)
    if args.command == "lint":
        return listing.lint_packages(args.folder, args.json)
    if args.command == "part":
        with _sigterm_as_ctrl_c():
            return part(args, parser)
    if args.command in ("run", "resume", "rerun"):
        with _sigterm_as_ctrl_c():
            if args.command == "run":
                return _run(args, parser)
            if args.command == "resume":
                return _resume(args, parser, _terminal)
            return _rerun(args, _terminal)
    if args.command == "export":
        return _export(args)
    if args.command == "show":
        return _show(args)
    if args.command == "runs":
        return listing.list_runs(args)
    return _of_project(args, parser)


def _once(sk: Skein, args: argparse.Namespace) -> int:
    """`skein once`, and how many records of other projects it has left."""
    try:
        status = listing.once(sk, args)
        if args.action == "list" or sk.store_problems():
            return status
        if left := sk.once_of_others(args.which):
            what = (
                "1 record of another project is" if left == 1 else f"{left} records of others are"
            )
            look.err().write(f"{what} left as it is; name one by its hash (skein once list)")
    except ValueError as error:  # the store refuses a request
        refused(error)
        return 2
    return status


def _not_run(problems: Sequence[Problem], sentence: str) -> None:
    """What stopped `step`. Its line stands in a file of its own that nobody wrote, so a person
    reads the sentence in place of it."""
    if not look.err().person or len(problems) != 1 or problems[0].location is None:
        stopped_by(problems)
        return
    (found,) = problems
    why, do = CODES.get(found.code, (UNKNOWN, AGAIN))
    look.failure(found.message, why, found.hint or do, place=sentence, code=found.code)


def _of_project(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """The commands that read the project and start no run, and `step`."""
    path = args.folder if args.command == "check" else getattr(args, "flow", None)
    if args.command == "check":
        path = path or args.text
    given = args.root
    if args.command == "uses" and args.project is not None:
        given = args.project  # the folder of the project itself, as `--root` names it
    sk = Skein(_root(path, given), env_file=getattr(args, "env", None))
    if args.command == "cache":
        removed = sk.clear_cache()
        done("ok", f"removed {removed}" if removed else "the result cache is empty")
        return 0
    if args.command == "once":
        return _once(sk, args)
    if args.command == "config":
        show = listing.probe if args.probe else listing.config
        return show(sk, args.address, args.json)
    if args.command == "catalog":
        entries = sk.catalog()
        if args.format == "json":
            print(catalog_json(entries), end="")
        elif look.out().person:
            views.catalog(entries)
        else:
            emit(catalog_markdown(entries), end="")
        _problems(sk.problems)
        return 2 if sk.problems else 0
    if args.command == "describe":
        found = sk.describe(args.text)
        if found.step is None:
            _problems(found.problems)
            return 2
        if look.out().person:
            views.describe(found.step, found.bindings)
        else:
            emit(found.markdown(), end="")
        return 0
    if args.command == "step":
        console = Console(failure_follows=True)
        alone = sk.step(args.line, run_inputs(args.input, parser), console=console)
        if alone.problems:
            _not_run(alone.problems, args.line)
        run_failed(sk, alone, AGAIN, sentence=args.line)
        return alone.exit_status
    if args.command == "plan":
        return _plan(sk, args, parser)
    if args.command == "check":
        text = given_text(sk, args.text, parser) if args.text else None
        problems, warnings = sk.check_all(
            absolute(args.folder) if args.folder else None, args.strict, text=text
        )
        if args.json:
            print_problems(problems, warnings, not problems, text)
            return 2 if problems else 0
        stopped_by(problems, warnings)
        if not problems:
            views.checked(len(warnings))
        return 2 if problems else 0
    if args.command == "uses":
        return _uses(sk, args.strict)
    if args.command == "scope":
        try:
            at = position(args.position)
        except ValueError:
            parser.error("give the position as <line> or <line>:<column>")
        text = given_text(sk, args.flow, parser) if args.text else None
        try:
            scope(sk, args.flow, *at, args.json, text[1] if text else None)
        except (OSError, UnicodeError) as error:
            look.failure(
                f"skein: cannot read {args.flow}: {error}",
                "The names in scope come from the text of the flow.",
                "Give the path of a UTF-8 flow file.",
            )
            return 2
        return 0
    listing.show_list(sk, args.category, args.json)
    _problems(sk.problems)
    return 2 if sk.problems else 0


def _uses(sk: Skein, strict: bool) -> int:
    """`skein uses`: the document on the output. Status 2 when a flow cannot be read, and with
    `--strict` when something cannot be known before a run."""
    found = sk.uses()
    if found.document is None:
        stopped_by(found.problems)
        return 2
    print(json_text(found.document, indent=2, ensure_ascii=False))
    unknown = len(found.document["unknown"])
    if strict and unknown:
        look.failure(
            f"skein: {unknown} of what the project uses cannot be known before a run",
            "A host or a value is built while a flow runs, or a driver does not name its hosts.",
            "Read the list under unknown. Write the value in the flow or in a setting.",
        )
        return 2
    return 0


def _plan(sk: Skein, args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    inputs: dict[str, Any] = {}
    for item in args.input:
        key, sep, value = item.partition("=")
        if not sep or not key:
            parser.error("--input must be name=value")
        try:
            inputs[key] = json.loads(value)
        except json.JSONDecodeError:
            inputs[key] = value
    result = sk.plan(absolute(args.flow), inputs)
    if args.json:
        print_problems(result.problems, result.warnings, not result.problems)
    else:
        listing.show_plan(result)
        stopped_by(with_commands(result.problems), result.warnings)
    if result.problems:
        return 2
    if args.lock:
        try:
            written = f"Lock written: {sk.lock(result)}"
        except (OSError, ValueError) as error:
            hint = "Correct skein.lock and check folder permissions."
            _problems([Problem("P023", f"cannot write skein.lock: {error}", hint=hint)])
            return 2
        if args.json:
            emit(written, file=sys.stderr)
        else:
            done("ok", written)
    return 0
