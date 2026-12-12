"""Parse command-line arguments."""

import argparse
import dataclasses
import json
import sys
import traceback
from collections.abc import Callable, Sequence
from datetime import datetime
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from skein import INTERFACE, __version__
from skein.api import PlanResult, Run, Skein
from skein.lint import lint
from skein.model.controls import Stop
from skein.model.plan import Problem
from skein.registry.catalog import catalog_json, catalog_markdown
from skein.sdk.command import GROUP as COMMANDS
from skein.sdk.command import Command
from skein.storage.logs import Console
from skein.storage.show import outputs_cell as _show_cell
from skein.wiki import DocsError, build_pages, check_pages, write_pages


def _root(path: str | None) -> Path:
    start = Path(path).resolve() if path else Path.cwd()
    if not start.is_dir():
        start = start.parent
    return next((p for p in (start, *start.parents) if (p / "skein.toml").is_file()), Path.cwd())


def _problems(problems: Sequence[Problem]) -> None:
    for problem in problems:
        at = problem.location
        prefix = f"{at.file}:{at.line}:{at.column}" if at else "<project>:1:1"
        print(f"{prefix}: {problem.message}")
        if problem.hint:
            print(f"  {problem.hint}")


def _plan(result: PlanResult) -> None:
    for bound in result.lines:
        line = bound.line
        print(f"{line.location.line}: {line.keyword} {line.text} -> {bound.step_id or 'control'}")
    print("Required inputs: " + (", ".join(result.required_inputs) or "none"))
    print("Placement: line | step | executor instance | tags | settings")
    for bound in result.lines:
        print(
            f"{bound.line.location.line} | {bound.ref_name or '-'} | "
            f"{bound.executor or '-'} | {', '.join(bound.tags) or '-'} | "
            f"{json.dumps(bound.settings, sort_keys=True)}"
        )
        if bound.not_enforced:
            print("  Accepted, not enforced: " + ", ".join(bound.not_enforced))


def _list(sk: Skein, category: str) -> list[dict[str, Any]]:
    if category == "steps":
        return sk.catalog()
    if category == "drivers":
        return [
            {
                "name": name,
                "contract": contract.name,
                "capabilities": [cap.name for cap in contract.capabilities],
                "source": source,
                "settings": [d.to_json() for d in sk.registry.settings.get(name, ())]
                if source == "skein.toml"
                else [],
            }
            for source, contracts in (
                ("skein.toml", sk.registry.contracts),
                ("installed", sk.registry.installed),
            )
            for name, contract in contracts.items()
        ]
    if category == "kinds":
        return [
            {"name": name, "keywords": list(kind.keywords)}
            for name, kind in sk.registry.kinds.items()
        ]
    return [
        {"name": name, "type": instance.type, "offers": list(instance.offers)}
        for name, instance in sk.config.executors.items()
    ]


def _setting_lines(settings: Sequence[dict[str, Any]], prefix: str = "") -> list[str]:
    """One indented line per setting of a driver: type, default or required, secret, doc."""
    lines: list[str] = []
    for item in settings:
        name = f"{prefix}{item['name']}"
        if item["type"] == "group":
            lines += _setting_lines(item["children"], name + ".")
            continue
        facts = [item["type"]]
        facts.append("required" if item["required"] else f"default {json.dumps(item['default'])}")
        if item["secret"]:
            facts.append("secret")
        lines.append(f"  {name}: {', '.join(facts)}" + (f": {item['doc']}" if item["doc"] else ""))
    return lines


def _config(sk: Skein, address: str | None, as_json: bool) -> int:
    try:
        report = sk.config_report(address)
    except ValueError as error:
        print(f"skein config: {error}", file=sys.stderr)
        return 2
    if as_json:
        data = {
            "settings": [dataclasses.asdict(entry) for entry in report.entries],
            "problems": [
                {
                    "code": p.code,
                    "message": p.message,
                    "file": p.location.file if p.location else None,
                    "line": p.location.line if p.location else None,
                    "hint": p.hint,
                }
                for p in report.problems
            ],
        }
        print(json.dumps(data, indent=2))
        return 2 if report.problems else 0
    for entry in report.entries:
        if entry.source == "missing":
            shown = "<missing>"
        else:
            shown = entry.value if isinstance(entry.value, str) else json.dumps(entry.value)
        print(f"{entry.address} = {shown} ({entry.source})")
    _problems(report.problems)
    return 2 if report.problems else 0


def _lint(folders: Sequence[str], as_json: bool) -> int:
    results = lint(folders)
    failed = any(results.values())
    if as_json:
        data = [
            {
                "folder": folder,
                "problems": [
                    {
                        "code": p.code,
                        "message": p.message,
                        "file": p.location.file if p.location else None,
                        "line": p.location.line if p.location else None,
                        "hint": p.hint,
                    }
                    for p in problems
                ],
            }
            for folder, problems in results.items()
        ]
        print(json.dumps(data, indent=2))
    else:
        for folder, problems in results.items():
            if not problems:
                print(f"{folder}: ok")
            for p in problems:
                at = f"{p.location.file}:{p.location.line}" if p.location else folder
                print(f"{at}: {p.code} {p.message}")
                if p.hint:
                    print(f"  {p.hint}")
    return 2 if failed else 0


def _docs(folders: Sequence[str], out: str, check: bool) -> int:
    try:
        pages = build_pages(folders)
    except DocsError as error:
        print(f"skein docs: {error}", file=sys.stderr)
        return 2
    target = Path(out)
    if check:
        found = check_pages(pages, target)
        for line in found:
            print(line)
        return 1 if found else 0
    write_pages(pages, target)
    print(f"wrote {len(pages)} pages to {out}")
    return 0


def _run_inputs(items: Sequence[str], parser: argparse.ArgumentParser) -> dict[str, Any]:
    """`k=v` gives the text v; `k=@file` gives the text of the file. Binding converts types."""
    inputs: dict[str, Any] = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep or not key:
            parser.error("--input must be k=v or k=@file")
        if value.startswith("@"):
            try:
                value = Path(value[1:]).read_text().removesuffix("\n")
            except OSError as error:
                parser.error(f"--input {key}: cannot read {value[1:]}: {error}")
        inputs[key] = value
    return inputs


def _run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    drivers: dict[str, str] = {}
    for item in args.driver:
        name, sep, use = item.partition("=")
        if not sep or not name or not use:
            parser.error("--driver must be name=fake:FILE")
        drivers[name] = use
    target = Path(args.feature).resolve()
    if target.is_dir() and not args.all:
        print(f"{args.feature} is a folder; add --all to run every feature in it")
        return 2
    try:
        sk = Skein(_root(args.feature), env_file=args.env, drivers=drivers, wait=args.wait)
    except ValueError as error:
        print(f"skein: {error}")
        return 2
    if args.sample is not None and args.sample < 1:
        print("skein: --sample needs a number of 1 or more")
        return 2
    if (args.to is not None or args.pause) and args.all:
        flag = "--to" if args.to is not None else "--pause"
        print(f"skein: {flag} works on one feature; it cannot be used with --all")
        return 2
    inputs = _run_inputs(args.input, parser)
    features = sk.features(target) if target.is_dir() else [target]
    if not features:
        print(f"no feature files found in {args.feature}")
        return 2
    stop: Stop | None = None
    if args.to is not None:
        found = sk.resolve_stop(args.to, feature=features[0], inputs=inputs)
        if isinstance(found, Problem):
            _problems([found])
            return 2
        stop = Stop.to(found[0])
    if args.pause:
        stop = Stop.pause(min(stop.lines) if stop is not None else None)
    worst = 0
    for feature in features:
        try:
            run = sk.run(
                feature,
                inputs,
                console=Console(),
                dry_run=args.dry_run,
                sample=args.sample,
                cache=False if args.no_cache else None,
                stop=stop,
            )
        except ValueError as error:
            print(f"skein: {error}")
            worst = max(worst, 2)
            continue
        if run.problems:
            _problems(run.problems)
        worst = max(worst, _after_stop(sk, run, stop))
    return worst


def _is_terminal() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


PROMPT = "[Enter] next line · c continue to the end · s show the line · q quit (resume later)"


def _after_stop(
    sk: Skein,
    run: Run,
    stop: Stop | None,
    terminal: Callable[[], bool] | None = None,
    ask: Callable[[str], str] | None = None,
) -> int:
    """What follows a run or a resume: with `--pause` in a terminal, ask at every stop and
    go on in this process (docs/21 · `skein run --pause`); otherwise the stop message. The
    terminal check and the input are parameters, so tests need no terminal."""
    is_terminal = terminal or _is_terminal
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


def _resume(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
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
        worst = max(worst, _after_stop(sk, run, stop))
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


def _rerun(args: argparse.Namespace) -> int:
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
    return _after_stop(sk, run, stop)


def _runs(args: argparse.Namespace) -> int:
    sk = Skein(_root(None))
    for entry in sk.list_runs(args.status):
        print(
            f"{entry['id']} | {entry['feature']} | {entry['status']} | {entry['started']} | "
            f"{entry['waiting_for'] or '-'}"
        )
    return 0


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
            _not_added(name, dists, "it is a built-in command")
            continue
        if len(entries) > 1:
            _not_added(name, dists, "more than one package registers it")
            continue
        try:
            command = entries[0][1].load()
        except Exception as error:
            _not_added(name, dists, f"it cannot be loaded: {type(error).__name__}: {error}")
            continue
        if not isinstance(command, Command):
            _not_added(name, dists, "it is not a skein.sdk.Command (help, arguments, run)")
            continue
        added[name] = command
    return added


def _not_added(name: str, dists: str, reason: str) -> None:
    print(f'skein: command "{name}" of {dists} is not added: {reason}', file=sys.stderr)


def _run_command(command: Command, args: argparse.Namespace) -> int:
    """Call a command package's `run`; an exception is exit 4 with the traceback."""
    try:
        return int(command.run(args))
    except Exception:
        traceback.print_exc(file=sys.stderr)
        return 4


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(prog="skein")
    parser.add_argument(
        "--version", action="version", version=f"skein {__version__} (interface {INTERFACE})"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run")
    run.add_argument("feature")
    run.add_argument("--input", action="append", default=[])
    run.add_argument("--env")
    run.add_argument("--driver", action="append", default=[])
    run.add_argument("--wait", choices=("block", "exit"))
    run.add_argument("--all", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--sample", type=int, metavar="N")
    run.add_argument("--no-cache", action="store_true")
    run.add_argument("--to", metavar="STOP", help="pause after this line (number or key)")
    run.add_argument("--pause", action="store_true", help="pause after every line")
    resume = commands.add_parser("resume")
    resume.add_argument("run_id", nargs="?")
    resume.add_argument("--paused", action="store_true")
    resume.add_argument("--force", action="store_true")
    resume.add_argument("--rerun-interrupted", action="store_true")
    resume.add_argument("--env")
    resume.add_argument("--wait", choices=("block", "exit"))
    resume.add_argument("--to", metavar="STOP", help="pause after this line (number or key)")
    resume.add_argument("--pause", action="store_true", help="pause after every line")
    rerun = commands.add_parser("rerun")
    rerun.add_argument("run_id", metavar="run", help="a run id or last")
    rerun.add_argument("--from", dest="frm", required=True, metavar="STOP")
    rerun.add_argument("--to", metavar="STOP", help="pause after this line (number or key)")
    rerun.add_argument("--pause", action="store_true", help="pause after every line")
    rerun.add_argument("--no-cache", action="store_true")
    rerun.add_argument("--env")
    rerun.add_argument("--wait", choices=("block", "exit"))
    show = commands.add_parser("show")
    show.add_argument("run_id", metavar="run", nargs="?", default="last")
    show.add_argument("stop", nargs="?")
    show.add_argument("--pass", dest="pass_", type=int, metavar="N")
    show.add_argument("--log", action="store_true", help="all of each step.log")
    show.add_argument("--json", action="store_true")
    config = commands.add_parser("config")
    config.add_argument("address", nargs="?")
    config.add_argument("--env")
    config.add_argument("--json", action="store_true")
    lint_parser = commands.add_parser("lint")
    lint_parser.add_argument("folder", nargs="+")
    lint_parser.add_argument("--json", action="store_true")
    docs = commands.add_parser("docs")
    docs.add_argument("folder", nargs="+")
    docs.add_argument("--out", required=True)
    docs.add_argument("--check", action="store_true")
    cache = commands.add_parser("cache")
    cache.add_argument("action", choices=("clear",))
    runs = commands.add_parser("runs")
    runs.add_argument("--status", choices=("running", "passed", "failed", "skipped", "paused"))
    plan = commands.add_parser("plan")
    plan.add_argument("feature")
    plan.add_argument("--input", action="append", default=[])
    plan.add_argument("--env")
    plan.add_argument("--lock", action="store_true")
    check = commands.add_parser("check")
    check.add_argument("folder", nargs="?")
    check.add_argument("--env")
    check.add_argument("--strict", action="store_true")
    catalog = commands.add_parser("catalog")
    catalog.add_argument("--format", choices=("md", "json"), default="md")
    describe = commands.add_parser("describe")
    describe.add_argument("text")
    step = commands.add_parser("step")
    step.add_argument("line")
    step.add_argument("--input", action="append", default=[])
    step.add_argument("--env")
    listing = commands.add_parser("list")
    listing.add_argument("category", choices=("steps", "drivers", "kinds", "executors"))
    listing.add_argument("--json", action="store_true")
    # Command packages, after the built-in commands. Not for --version: it loads nothing.
    if arguments[:1] != ["--version"]:
        for name, command in _commands(set(commands.choices)).items():
            sub = commands.add_parser(name, help=command.help, description=command.help)
            command.arguments(sub)
            sub.set_defaults(_command=command)
    args = parser.parse_args(arguments)
    if getattr(args, "_command", None) is not None:
        return _run_command(args._command, args)
    path = args.folder if args.command == "check" else getattr(args, "feature", None)
    if args.command == "docs":
        return _docs(args.folder, args.out, args.check)
    if args.command == "lint":
        return _lint(args.folder, args.json)
    if args.command == "run":
        return _run(args, parser)
    if args.command == "resume":
        return _resume(args, parser)
    if args.command == "rerun":
        return _rerun(args)
    if args.command == "show":
        return _show(args)
    if args.command == "runs":
        return _runs(args)
    sk = Skein(_root(path), env_file=getattr(args, "env", None))
    if args.command == "cache":
        removed = sk.clear_cache()
        print(f"removed {removed}" if removed else "the result cache is empty")
        return 0
    if args.command == "config":
        return _config(sk, args.address, args.json)
    if args.command == "catalog":
        entries = sk.catalog()
        print(catalog_json(entries) if args.format == "json" else catalog_markdown(entries), end="")
        _problems(sk.problems)
        return 2 if sk.problems else 0
    if args.command == "describe":
        found = sk.describe(args.text)
        if found.step is None:
            _problems(found.problems)
            return 2
        print(found.markdown(), end="")
        return 0
    if args.command == "step":
        alone = sk.step(args.line, _run_inputs(args.input, parser), console=Console())
        if alone.problems:
            _problems(alone.problems)
        return alone.exit_status
    if args.command == "plan":
        inputs: dict[str, Any] = {}
        for item in args.input:
            key, sep, value = item.partition("=")
            if not sep or not key:
                parser.error("--input must be k=v")
            try:
                inputs[key] = json.loads(value)
            except json.JSONDecodeError:
                inputs[key] = value
        result = sk.plan(Path(args.feature).resolve(), inputs)
        _plan(result)
        _problems(result.problems)
        if result.problems:
            return 2
        if args.lock:
            try:
                print(f"Lock written: {sk.lock(result)}")
            except (OSError, ValueError) as error:
                _problems(
                    [
                        Problem(
                            "P023",
                            f"cannot write skein.lock: {error}",
                            hint="Correct skein.lock and check folder permissions.",
                        )
                    ]
                )
                return 2
        return 0
    if args.command == "check":
        problems = sk.check(Path(args.folder).resolve() if args.folder else None, args.strict)
        _problems(problems)
        return 2 if problems else 0
    data = _list(sk, args.category)
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        for entry in data:
            settings = entry.pop("settings", None)
            print(" | ".join(f"{key}: {value}" for key, value in entry.items()))
            for line in _setting_lines(settings or []):
                print(line)
    _problems(sk.problems)
    return 2 if sk.problems else 0
