"""The commands that show what is there: `runs`, `once`, `plan`, `list`, `config`, `lint` and
`docs`. Each writes JSON, plain lines for a program, or a view of `views.py` for a person."""

from __future__ import annotations

import argparse
import dataclasses
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from skein import look
from skein.api import PlanResult, Skein
from skein.api.placing import ENVIRONMENT
from skein.cli import config_view, views
from skein.cli.common import _count, _problems, _root
from skein.cli.reasons import reasons, refused
from skein.cli.results import runs_summary
from skein.lint import lint
from skein.look.say import done, ended
from skein.look.screen import emit, json_text
from skein.model.plan import BoundLine, Problem, every_line
from skein.registry.places import place_of
from skein.wiki import DocsError, build_pages, check_pages, write_pages


def list_runs(args: argparse.Namespace) -> int:
    """`skein runs`."""
    if args.action == "summary":
        return runs_summary(args)
    sk = Skein(_root(None, args.root))
    try:
        entries = sk.list_runs(args.status)
    except ValueError as error:
        refused(error)
        return 2
    if look.out().person:
        views.runs(entries, args.status)
        return 0
    for entry in entries:
        emit(
            f"{entry['id']} | {entry['feature']} | {entry['status']} | {entry['started']} | "
            f"{entry['waiting_for'] or '-'}"
        )
    return 0


def once(sk: Skein, args: argparse.Namespace) -> int:
    """`skein once list`, `skein once done` and `skein once forget`."""
    if problems := sk.store_problems():
        _problems(problems)
        return 2
    person = look.out().person
    if args.action == "list":
        found = sk.once_records(args.flow)
        if args.lost:
            found = [record for record in found if record.get("lost")]
        if args.json:
            print(json_text(found, ensure_ascii=False, indent=2))
        elif person:
            views.once(found, lost=args.lost)
        else:
            for record in found:
                emit(_once_line(record))
        return 0
    named = sk.forget_once(args.which, dry_run=True)
    if args.action == "done":
        found = sk.done_once(args.which, dry_run=not args.yes)
        if named and not found:
            if any(record["state"] != "done" for record in named):
                emit(
                    f"nothing is changed; a run may still work on what {args.which!r} names. To "
                    "set it to done all the same, give the start of its hash (skein once list)"
                )
            else:
                emit(f"nothing is changed; {args.which!r} names only what is done")
            return 0
    else:
        found = sk.forget_once(args.which, dry_run=not args.yes)
    if not found:
        look.failure(
            f"no record of ONCE has the hash or the key part {args.which!r}",
            "A record is found by the start of its hash, or by one part of its key.",
            "See the records with: skein once list",
        )
        return 2
    if person:
        views.once(found, change=args.action, made=args.yes, which=args.which)
        return 0
    did, would, nothing = {
        "done": ("set to done", "would set to done", "nothing is changed; add --yes to change"),
        "forget": ("removed", "would remove", "nothing is removed; add --yes to remove"),
    }[args.action]
    for record in found:
        emit(f"{did if args.yes else would} {_once_line(record)}")
    if not args.yes:
        emit(nothing)
    return 0


def _once_line(record: Mapping[str, Any]) -> str:
    key = " / ".join(record["key"])
    state = "lost" if record.get("lost") else record["state"]
    return f"{record['hash'][:12]} | {key} | {state} | {record['run']} | {record['at']}"


def _tags(bound: BoundLine) -> str:
    """The tags of a line, each with where it comes from: `gpu (flow, step)`."""
    found = [f"{tag} ({', '.join(bound.tag_origins.get(tag, ()))})" for tag in bound.tags]
    return ", ".join(found) or "-"


def show_plan(result: PlanResult) -> None:
    """`skein plan`: the lines, what each needs and where it runs."""
    if look.out().person:
        views.plan(result)
        return
    for bound in every_line(result.lines):
        line = bound.line
        emit(f"{line.location.line}: {line.keyword} {line.text} -> {bound.step_id or 'control'}")
    emit("Required inputs: " + (", ".join(result.required_inputs) or "none"))
    emit("Placement: line | step | executor instance | tags | settings")
    for bound in every_line(result.lines):
        emit(
            f"{bound.line.location.line} | {bound.ref_name or '-'} | "
            f"{bound.executor or '-'} | {_tags(bound)} | "
            f"{json.dumps(bound.settings, sort_keys=True)}"
        )
        if bound.not_enforced:
            emit("  Accepted, not enforced: " + ", ".join(bound.not_enforced))
    if result.plan is not None and result.plan.services:
        emit("Services: line | name | contract | executor instance | tags | settings")
        for service in result.plan.services:
            settings = json.dumps(service.settings, sort_keys=True)
            where = f"{service.executor or '-'} | {', '.join(service.tags) or '-'} | {settings}"
            emit(f"{service.location.line} | {service.name} | {service.contract} | {where}")
            if service.not_enforced:
                emit("  Accepted, not enforced: " + ", ".join(service.not_enforced))
    if result.staged:
        emit("Inputs to stage: path | bytes")
        for path, size in result.staged.items():
            emit(f"{path} | {size}")


def show_list(sk: Skein, category: str, as_json: bool) -> None:
    """`skein list`."""
    data = _list(sk, category)
    if as_json and category == "steps":
        data = [{**entry, **place_of(entry["id"], sk.root)} for entry in data]
    if as_json:
        print(json_text(data, indent=2))
    elif look.out().person:
        views.listing(category, data)
    else:
        for entry in data:
            settings = entry.pop("settings", None)
            emit(" | ".join(f"{key}: {value}" for key, value in entry.items()))
            for line in _setting_lines(settings or []):
                emit(line)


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


def config(sk: Skein, address: str | None, as_json: bool) -> int:
    """`skein config`."""
    try:
        report = sk.config_report(address)
    except ValueError as error:
        refused(error, "skein config")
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
        print(json_text(data, indent=2))
        return 2 if report.problems else 0
    found: list[tuple[str, str | None, str]] = []
    for entry in report.entries:
        shown = entry.value if isinstance(entry.value, str) else json.dumps(entry.value)
        missing = entry.source == "missing" or (entry.source == ENVIRONMENT and entry.value is None)
        found.append((entry.address, None if missing else shown, entry.source))
    if look.out().person:
        config_view.config(found)
    else:
        for name, value, source in found:
            emit(f"{name} = {'<missing>' if value is None else value} ({source})")
    _problems(report.problems)
    return 2 if report.problems else 0


def probe(sk: Skein, address: str | None, as_json: bool) -> int:
    """`skein config --probe`."""
    if address is None:
        look.failure(
            "skein config: --probe needs an address: name one driver binding",
            "A probe makes real calls, so it tries one driver at a time.",
            "Name it: skein config drivers.<name> --probe",
        )
        return 2
    try:
        rows = sk.probe(address)
    except ValueError as error:
        refused(error, "skein config")
        return 2
    if as_json:
        print(json_text({"probe": [dataclasses.asdict(row) for row in rows]}, indent=2))
    elif look.out().person:
        views.probe(rows)
    else:
        table = [("MODE", "WORKS", "SECONDS", "ERROR", "DETAIL")]
        table += [
            (r.name, "yes" if r.works else "no", f"{r.seconds:.2f}", r.error_kind or "-", r.detail)
            for r in rows
        ]
        widths = [max(len(row[column]) for row in table) for column in range(4)]
        for row in table:
            cells = [cell.ljust(width) for cell, width in zip(row, widths, strict=False)]
            emit("  ".join([*cells, row[4]]).rstrip())
    return 0 if any(row.works for row in rows) else 1


def _package_folders(given: Sequence[str]) -> list[str]:
    """Without the README.md that `packages/*` gives when that folder has one."""
    return [path for path in given if Path(path).name != "README.md"] or list(given)


def lint_packages(folders: Sequence[str], as_json: bool) -> int:
    """`skein lint`."""
    folders = _package_folders(folders)
    for path in folders:
        if Path(path).is_file():
            look.failure(
                "lint takes a package folder, not a flow file",
                "A package is a folder with a pyproject.toml.",
                f"Check the flow with: skein check {path}",
            )
            return 2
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
        print(json_text(data, indent=2))
    else:
        person = look.out().person
        for folder, problems in results.items():
            if not problems:
                if person and len(results) > 1:
                    look.say("ok", f"no problems in {folder}")
                elif not person:
                    emit(f"{folder}: ok")
            for p in problems:
                at = f"{p.location.file}:{p.location.line}" if p.location else folder
                text = f"{p.code} {p.message}"
                why, do = reasons(text)
                single = sum(map(len, results.values())) == 1
                look.failure(text, why, p.hint or do, place=at, ends=person and single)
        if person:
            linted(results)
    return 2 if failed else 0


def linted(results: Mapping[str, Sequence[Problem]]) -> None:
    """How `skein lint` ended, for a person."""
    wrong = [folder for folder, problems in results.items() if problems]
    if sum(map(len, results.values())) == 1:
        return  # the problem above is how it ended
    where = wrong or list(results)
    place = f"in {where[0]}" if len(where) == 1 else f"in {len(where)} packages"
    count = _count(sum(map(len, results.values())), "problem") if wrong else "no problems"
    ended(look.out(), "failed" if wrong else "ok", f"{count} {place}")


def docs(folders: Sequence[str], out: str, check: bool) -> int:
    """`skein docs`."""
    try:
        pages = build_pages(_package_folders(folders))
    except DocsError as error:
        refused(error, "skein docs")
        return 2
    target = Path(out)
    if not check:
        try:
            write_pages(pages, target)
        except OSError as error:
            refused(error, "skein docs")
            return 2
        done("ok", f"wrote {len(pages)} pages to {out}")
        return 0
    found = check_pages(pages, target)
    person = look.out().person
    if person:
        views.pages(found)
    else:
        for line in found:
            emit(line)
    if found:
        pages_word = "page" if len(found) == 1 else "pages"
        look.failure(
            f"skein docs: {out} differs from the package in {len(found)} {pages_word}",
            "A step or a driver changed after the pages were written.",
            f"Write them again: skein docs {' '.join(folders)} --out {out}",
        )
    elif person:
        done("ok", f"{len(pages)} pages are as the package has them")
    return 1 if found else 0
