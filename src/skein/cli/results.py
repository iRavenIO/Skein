"""What a script reads: the JSON of `skein run --json`, and `skein runs summary`
(docs/11 · Runs from a script)."""

from __future__ import annotations

import argparse
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from skein import look
from skein.api import Run, Skein
from skein.cli import views
from skein.cli.common import _root, absolute, run_named
from skein.cli.reasons import refused
from skein.look.screen import emit, json_text
from skein.storage.paths import local_file


def run_object(sk: Skein, run: Run, feature: Path, status: int) -> dict[str, Any]:
    """One run as JSON; a flow that did not run has `run_id` null and its problems."""
    found: dict[str, Any] = {
        "run_id": run.id if run.dir is not None else None,
        "feature": _shown_feature(sk, str(feature)),
        "status": run.status,
        "exit_status": status,
        "folder": str(run.dir) if run.dir is not None else None,
        "returns": {},
        "totals": None,
        "failure": None,
        "settled": [{**entry, "flow": _shown_feature(sk, entry["flow"])} for entry in run.settled],
        "problems": [
            {
                "code": p.code,
                "message": p.message,
                "file": p.location.file if p.location else None,
                "line": p.location.line if p.location else None,
            }
            for p in run.problems
        ],
    }
    if run.failure is not None:
        found["failure"] = {"reason": run.failure.reason, "message": run.failure.message}
    if run.id is not None and run.dir is not None and (run.dir / "run.json").is_file():
        shown = sk.show(run.id)
        found["returns"] = plain(sk, run.id, shown.data.get("returned") or {})
        found["totals"] = shown.totals.json()
    return found


def plain(sk: Skein, run_id: str, value: Any) -> Any:
    """A returned value with every file and folder as its path."""
    if isinstance(value, list):
        return [plain(sk, run_id, item) for item in value]
    if not isinstance(value, dict):
        return value
    for key in ("$file", "$folder"):
        if key in value:
            if value.get("root") == "uri":
                return value[key]
            with sk.asking(run_id):
                store = sk.open_run(run_id)
                return str(local_file(value, Path(sk.root), store, key))
    return {name: plain(sk, run_id, item) for name, item in value.items()}


def _shown_feature(sk: Skein, feature: str) -> str:
    """The path relative to the project when the file is inside it."""
    path = Path(sk.root) / feature
    try:
        return path.resolve().relative_to(Path(sk.root).resolve()).as_posix()
    except ValueError:
        return str(path)


def summary(sk: Skein, ids: Iterable[str]) -> list[dict[str, Any]]:
    """One row per run."""
    rows = []
    for run_id in ids:
        shown = sk.show(run_id)
        totals = shown.totals
        rows.append(
            {
                "run_id": shown.run_id,
                "feature": _shown_feature(sk, str(shown.data.get("feature"))),
                "status": shown.data.get("status"),
                "exit_status": shown.data.get("exit_status"),
                "seconds": shown.seconds,
                "calls": totals.calls,
                "errors": totals.errors,
                "input_tokens": totals.input_tokens,
                "output_tokens": totals.output_tokens,
                "failed_passes": shown.data.get("failed_passes", 0),
            }
        )
    return rows


def runs_summary(args: argparse.Namespace) -> int:
    sk = Skein(_root(args.flow, args.root))
    if not args.ids and args.flow is None:
        look.failure(
            "skein: name the runs (ids or last), or a flow with --flow",
            "The summary has one row for each run that you name.",
            "See the ids with: skein runs",
        )
        return 2
    try:
        ids = [run_named(sk, given) for given in args.ids]
        if args.flow is not None:
            ids += [run["id"] for run in sk.runs_of(absolute(args.flow), args.status)]
        rows = summary(sk, dict.fromkeys(ids))
    except (OSError, ValueError) as error:
        refused(error)
        return 2
    if args.json:
        print(json_text(rows, indent=2, ensure_ascii=False))
        return 0
    if look.out().person:
        views.summary(rows)
        return 0
    names = ["run", "flow", "status", "exit", "time", "calls", "errors", "tokens", "failed"]
    table = [names]
    for row in rows:
        errors = ", ".join(f"{kind} {count}" for kind, count in sorted(row["errors"].items()))
        told = row["input_tokens"] is not None or row["output_tokens"] is not None
        table.append(
            [
                row["run_id"],
                row["feature"],
                str(row["status"]),
                "-" if row["exit_status"] is None else str(row["exit_status"]),
                f"{row['seconds']:.1f} s",
                str(row["calls"]),
                errors or "0",
                f"{row['input_tokens'] or 0} in, {row['output_tokens'] or 0} out" if told else "-",
                str(row["failed_passes"]),
            ]
        )
    widths = [max(len(cells[i]) for cells in table) for i in range(len(names))]
    for cells in table:
        emit("  ".join(c.ljust(w) for c, w in zip(cells, widths, strict=True)).rstrip())
    return 0
