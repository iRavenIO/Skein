"""Write and compare skein.lock."""

from __future__ import annotations

import hashlib
import json
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

from skein.model.definitions import StepDef
from skein.model.plan import BoundLine, Problem, every_line

LOCK_CHANGED = "P023"
LOCK_NAME = "skein.lock"

Entries = dict[str, dict[str, str]]  # line number -> {step, hash}
Lock = dict[str, Entries]  # flow path -> entries


def pattern_hash(step: StepDef) -> str:
    """Identifies the sentence a step answers, so a changed pattern is visible."""
    return hashlib.sha256(f"{step.keyword} {step.pattern}".encode()).hexdigest()[:16]


def entries_of(lines: Sequence[BoundLine], steps: Mapping[str, StepDef]) -> Entries:
    entries: Entries = {}
    for bound in every_line(lines):
        step = steps.get(bound.step_id or "")
        if step is not None:
            entries[str(bound.line.location.line)] = {"step": step.id, "hash": pattern_hash(step)}
    return entries


def read_lock(root: str | Path) -> Lock:
    path = Path(root) / LOCK_NAME
    if not path.is_file():
        return {}
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    return {
        feature: {
            number: {"step": str(entry.get("step", "")), "hash": str(entry.get("hash", ""))}
            for number, entry in entries.items()
            if isinstance(entry, dict)
        }
        for feature, entries in data.items()
        if isinstance(entries, dict)
    }


def write_lock(root: str | Path, feature: str, entries: Entries) -> Path:
    """Record which step answers each line of this flow, keeping the other flows."""
    lock = read_lock(root)
    lock[feature] = entries
    path = Path(root) / LOCK_NAME
    path.write_text(lock_text(lock), encoding="utf-8")
    return path


def lock_text(lock: Lock) -> str:
    lines = ["# Written by skein plan --lock. One entry per line of a flow."]
    for feature in sorted(lock):
        lines.append("")
        lines.append(f"[{json.dumps(feature)}]")
        for number in sorted(lock[feature], key=int):
            entry = lock[feature][number]
            step, digest = json.dumps(entry["step"]), json.dumps(entry["hash"])
            lines.append(f"{number} = {{ step = {step}, hash = {digest} }}")
    return "\n".join(lines) + "\n"


def check_lock(
    root: str | Path, feature: str, lines: Sequence[BoundLine], steps: Mapping[str, StepDef]
) -> list[Problem]:
    """Report every line whose step changed since the lock was written."""
    locked = read_lock(root).get(feature, {})
    if not locked:
        return []
    current = entries_of(lines, steps)
    problems = []
    for bound in every_line(lines):
        number = str(bound.line.location.line)
        was, now = locked.get(number), current.get(number)
        if was is None or now is None or was == now:
            continue
        what = "another step" if was["step"] != now["step"] else "a changed pattern"
        problems.append(
            Problem(
                LOCK_CHANGED,
                f"this line now resolves to {what}: {now['step']}, locked {was['step']}",
                bound.line.location,
                "Check the change, then accept it with skein plan --lock.",
            )
        )
    return problems
