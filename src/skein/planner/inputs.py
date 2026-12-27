"""The paths a flow reads, checked before any job (docs/11 · Run inputs)."""

from __future__ import annotations

import os
from collections.abc import Collection, Iterator, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from skein.model.binding import Binding, Literal, Reference, Template
from skein.model.feature import Per, Run
from skein.model.plan import BoundLine, Plan, Problem, every_line
from skein.planner.dataflow import PlanInfo
from skein.planner.graph import CALL, RETURN, Graph, build_graph
from skein.planner.outline import known_value, outline_of
from skein.registry.remote import UNREADABLE, Remote
from skein.sdk.values import is_uri, source_kind, source_problem
from skein.storage.paths import file_value

OUTSIDE_ROOTS = ("input", "config")


def check_paths(
    graph: Graph,
    lines: Sequence[BoundLine],
    plan: PlanInfo,
    root: Path,
    remote: Remote | None = None,
) -> list[Problem]:
    """Every file a line reads from a path that is known now: an input, a config value, or a
    path outside the project that the flow writes itself. A path inside the project that
    the flow writes may be made by an earlier line, so a missing one is the worker's to
    report. Each path is checked once. The plugin of a URI's scheme says whether it is
    there, and gives its fingerprint."""
    problems: list[Problem] = []
    seen: set[Path] = set()
    remote_seen: set[tuple[str, bool]] = set()
    for bound in every_line(lines):
        for binding, folder in _file_bindings(graph, bound, plan):
            for text in _texts(binding, plan):
                if is_uri(text):
                    if (text, folder) not in remote_seen:
                        remote_seen.add((text, folder))
                        found = _remote_problems(text, folder, remote)
                        at = bound.line.location
                        problems += [p if p.location else replace(p, location=at) for p in found]
                    continue
                value = file_value(text, root)
                path = root / value["$file"]
                inside = value["root"] == "project"
                if path in seen or (inside and not isinstance(binding, Reference)):
                    continue
                seen.add(path)
                reason = unreadable(path, folder)
                if reason is None and remote is not None:
                    remote.paths.append(path)  # compared again when the run ends
                if reason is not None:
                    problems.append(
                        Problem(
                            UNREADABLE,
                            f"{path} {reason}",
                            bound.line.location,
                            "Check the path, or the permissions of the file or folder.",
                        )
                    )
    return problems


def cached_inputs(built: Plan, plan: PlanInfo, root: Path) -> list[Path]:
    """The files and folders that lines with a cached result read from a path that is known
    when the run starts, each once."""
    found: dict[Path, bool] = {}
    for bound in every_line(built.lines):
        step = plan.steps.get(bound.step_id or "")
        if step is None or not (step.cache and bound.safe):
            continue
        for binding, folder in _file_parameters(bound, plan):
            for text in _texts(binding, plan):
                if is_uri(text):
                    continue
                found[root / file_value(text, root)["$file"]] = folder
    return [path for path, folder in found.items() if unreadable(path, folder) is None]


def staged_inputs(
    built: Plan, plan: PlanInfo, root: Path, away: Collection[str], parts: bool = True
) -> dict[Path, bool]:
    """The local files and folders (True) whose path is known when the run starts, and which a
    line on an instance in `away` reads: its workers share no folder with the engine. What a
    pass gets from a list is known only when the pass starts. Without `parts`, the source of an
    outline with `IN CHUNKS OF` is left out."""
    graph = build_graph(built.feature, built.lines)
    found: dict[Path, bool] = {}
    for node, bound in enumerate(graph.lines):
        there = [line for line in every_line((bound,)) if line.executor in away]
        bindings = [found for line in there for found in _file_parameters(line, plan)]
        source, per = bound.params.get("source"), outline_of(graph, plan, bound)
        if source is not None and per is not None and _is_source(_known(plan, source), per):
            # A list file is read by the job of the RUN line, the parts of any other file by
            # the lines of the passes.
            readers = _called(graph, node) if per.chunk is not None else {node}
            wanted = parts or per.chunk is None
            reading = every_line(graph.lines[n] for n in readers)
            if wanted and any(line.executor in away for line in reading):
                bindings.append((source, False))
        for binding, folder in bindings:
            for text in _texts(binding, plan):
                if not is_uri(text):
                    path = root / file_value(text, root)["$file"]
                    if unreadable(path, folder) is None:
                        found[path] = folder
    return found


def listed_files(built: Plan, plan: PlanInfo, root: Path) -> list[Path]:
    """The local files in a list that is known when the run starts, when a pass over that list
    gives its item to a `file` or `files` parameter."""
    graph = build_graph(built.feature, built.lines)
    found: dict[Path, None] = {}
    for node, bound in enumerate(graph.lines):
        source, per = bound.params.get("source"), outline_of(graph, plan, bound)
        items = _known(plan, source) if source is not None and per is not None else None
        if not isinstance(items, list) or not any(
            isinstance(binding, Reference) and binding.namespace == "each"
            for reader in every_line(graph.lines[n] for n in _called(graph, node))
            for binding, _ in _file_parameters(reader, plan)
        ):
            continue
        for item in items:
            for text in item.values() if isinstance(item, dict) else [item]:
                if isinstance(text, str) and text and not is_uri(text):
                    path = root / file_value(text, root)["$file"]
                    if unreadable(path) is None:
                        found[path] = None
    return list(found)


def _known(plan: PlanInfo, binding: Binding) -> Any:
    return known_value(plan, binding) if isinstance(binding, Reference) else None


def _called(graph: Graph, node: int) -> set[int]:
    """The lines that can run because of the call of a `RUN` line."""
    queue = [edge.target for edge in graph.out_edges(node) if edge.kind == CALL]
    seen: set[int] = set()
    while queue:
        following = queue.pop()
        if following not in seen:
            seen.add(following)
            queue += [e.target for e in graph.out_edges(following) if e.kind != RETURN]
    return seen


def _remote_problems(uri: str, folder: bool, remote: Remote | None) -> list[Problem]:
    if folder:
        return [
            Problem(
                UNREADABLE,
                f"{uri}: folders on remote storage are not supported yet",
                None,
                "Name the files, or copy the folder to a local path first.",
            )
        ]
    return remote.check(uri) if remote is not None else []


def unreadable(path: Path, folder: bool = False) -> str | None:
    """Why this file, or folder, cannot be read, or None."""
    if not path.exists():
        return "does not exist"
    if folder and not path.is_dir():
        return "is not a folder"
    if not folder and not path.is_file():
        return "is not a file"
    return None if os.access(path, os.R_OK) else "cannot be read"


def _file_bindings(
    graph: Graph, bound: BoundLine, plan: PlanInfo
) -> Iterator[tuple[Binding, bool]]:
    yield from _file_parameters(bound, plan)
    source = bound.params.get("source")
    if (
        isinstance(bound.line.control, Run)
        and isinstance(source, Reference)
        and _is_source(known_value(plan, source), outline_of(graph, plan, bound))
    ):
        yield source, False


def _file_parameters(bound: BoundLine, plan: PlanInfo) -> Iterator[tuple[Binding, bool]]:
    """The bindings of the file and folder parameters, and whether each is a folder."""
    step = plan.steps.get(bound.step_id or "")
    for param in step.params if step else ():
        if param.type in ("file", "files", "folder") and param.name in bound.params:
            yield bound.params[param.name], param.type == "folder"


def _is_source(value: Any, per: Per | None) -> bool:
    """Whether this value is a path the outline can read; any other has its own problem."""
    if per is None or source_kind(value) != "file":
        return False
    path = value if isinstance(value, str) else None
    return source_problem("file", per.batch, per.chunk, path) is None


def _texts(binding: Binding, plan: PlanInfo) -> list[str]:
    value: Any = None
    if isinstance(binding, Literal):
        value = binding.value
    elif isinstance(binding, Reference):
        value = known_value(plan, binding) if binding.namespace in OUTSIDE_ROOTS else None
    elif isinstance(binding, Template):
        parts = [
            part if isinstance(part, str) else known_value(plan, part) for part in binding.parts
        ]
        value = None if None in parts else "".join(str(part) for part in parts)
    values = value if isinstance(value, list) else [value]
    return [item for item in values if isinstance(item, str) and item]
