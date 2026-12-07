"""Parse command-line arguments."""

import argparse
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from skein import __version__
from skein.api import PlanResult, Skein
from skein.model.plan import Problem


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
            }
            for name, contract in sk.registry.contracts.items()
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="skein")
    parser.add_argument("--version", action="version", version=f"skein {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("feature")
    plan.add_argument("--input", action="append", default=[])
    plan.add_argument("--lock", action="store_true")
    check = commands.add_parser("check")
    check.add_argument("folder", nargs="?")
    check.add_argument("--strict", action="store_true")
    listing = commands.add_parser("list")
    listing.add_argument("category", choices=("steps", "drivers", "kinds", "executors"))
    listing.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    path = (
        args.feature if args.command == "plan" else args.folder if args.command == "check" else None
    )
    sk = Skein(_root(path))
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
            print(" | ".join(f"{key}: {value}" for key, value in entry.items()))
    _problems(sk.problems)
    return 2 if sk.problems else 0
