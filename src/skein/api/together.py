"""`[ci] together` (docs/21 · The parts of a flow): the keys of lines that share a job."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from skein.env.config import key_line
from skein.model.feature import Location
from skein.model.plan import Plan, Problem, executes

if TYPE_CHECKING:
    from skein.api.planning import Planning


def job_lines(built: Plan) -> list[int]:
    """The lines that a part can stop after: those of the first scenario that run something."""
    root = built.feature.root or next(iter(built.feature.scenarios), None)
    ours = {id(line) for line in root.lines} if root is not None else set()
    return [
        node
        for node, bound in enumerate(built.lines)
        if id(bound.line) in ours and executes(built, bound)
    ]


def places(built: Plan, group: Sequence[str]) -> list[int]:
    """Where the lines of a group are among the job lines of a flow that has all its names; empty
    for a flow that has not."""
    keys = [built.lines[node].key for node in job_lines(built)]
    if not set(group) <= set(keys):
        return []  # the group of another flow
    return [position for position, key in enumerate(keys) if key in group]


def neighbours(found: Sequence[int]) -> bool:
    return list(found) == list(range(found[0], found[-1] + 1))


def together_problems(sk: Planning, plans: Iterable[Plan]) -> list[Problem]:
    """The groups that cannot be: a name that no flow of the project has, names that no flow has
    all of, and lines that are neighbours in no flow. `plans` are searched too: a flow can be
    given by a path outside the flows of the project."""
    if not sk.config.together:
        return []
    every = [sk.plan(flow).plan for flow in sk.flows()]
    searched = [built for built in (*every, *plans) if built is not None]
    keyed = [
        {str(built.lines[n].key) for n in job_lines(built) if built.lines[n].key is not None}
        for built in searched
    ]
    complete = None not in every  # a flow that cannot be read may have the names
    wrong: list[str] = []
    for group in sk.config.together:
        said = f"ci.together {list(group)}"
        unknown = [name for name in group if not any(name in keys for keys in keyed)]
        held = [found for built in searched if (found := places(built, group))]
        if unknown and complete:
            wrong.append(f"{said}: no flow has a line with the key {', '.join(unknown)}")
        elif complete and not held and not any(set(group) <= keys for keys in keyed):
            wrong.append(f"{said}: no flow has all of these lines")
        elif complete and held and not any(neighbours(found) for found in held):
            wrong.append(f"{said}: the lines are not neighbours")
    if not wrong:
        return []
    file = Path(sk.root) / "skein.toml"
    where = Location(str(file), key_line(file.read_text(encoding="utf-8"), "ci.together"))
    hint = "Name line keys of neighbouring lines of one flow."
    return [Problem("C002", message, where, hint) for message in wrong]


def apart(sk: Planning, built: Plan) -> tuple[str, ...]:
    """The groups that do not hold in this flow, though it has all their names."""
    return tuple(
        f"ci.together {list(group)} does not hold here: not neighbours"
        for group in sk.config.together
        if (found := places(built, group)) and not neighbours(found)
    )
