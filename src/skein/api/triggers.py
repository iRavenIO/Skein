"""The files that make a platform start the flows of a project (docs/18 · Trigger packages)."""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import replace
from pathlib import Path, PurePosixPath
from typing import Any

from skein.api.flow_secrets import declared_secrets, flow_secrets
from skein.api.last import start_params
from skein.api.planning import Planning
from skein.env.masking import Masker
from skein.model.plan import BoundLine, Problem
from skein.planner.checks import MISSING_INPUT
from skein.sdk.triggers import EVERY_ID, ProjectInfo, StartLine, load_triggers


class TriggerFiles(dict[str, str]):
    """Path from the project root -> content. `refused`: the `START` lines that no installed
    writer accepts. `problems`: those lines, and the writers and flows that could not be used.
    `accepted`: the lines that each writer took, of those that were asked and could say it.
    `starts`: all lines, so what is not in `accepted[name]` does not start with that writer."""

    refused: tuple[StartLine, ...]
    problems: tuple[Problem, ...]
    accepted: dict[str, tuple[StartLine, ...]]
    starts: tuple[StartLine, ...]

    def __init__(
        self,
        files: Mapping[str, str] | None = None,
        refused: tuple[StartLine, ...] = (),
        problems: tuple[Problem, ...] = (),
        accepted: Mapping[str, tuple[StartLine, ...]] | None = None,
        starts: tuple[StartLine, ...] = (),
    ) -> None:
        super().__init__(files or {})
        self.refused, self.problems = refused, problems
        self.accepted, self.starts = dict(accepted or {}), starts


def trigger_files(sk: Planning, names: Collection[str] | None = None) -> TriggerFiles:
    writers, broken = load_triggers()
    known = sorted({*writers, *broken})
    asked = known if names is None else list(dict.fromkeys(names))
    for name in asked:
        if name not in known:
            raise ValueError(
                f"no trigger writer is named {name!r}; installed: {', '.join(known) or 'none'}"
            )
    problems: list[Problem] = []
    starts = _starts(sk, problems)
    accepted: dict[str, tuple[StartLine, ...]] = {}
    for name, writer in writers.items():
        try:
            accepted[name] = tuple(start for start, _ in starts if writer.accepts(start))
        except Exception as error:
            broken[name] = f"{type(error).__name__}: {error}"
    refused = [
        (start, bound)
        for start, bound in starts
        if not any(start in taken for taken in accepted.values())
    ]
    problems += [_nobody(start, bound) for start, bound in refused]
    problems += [_unusable(name, broken[name]) for name in asked if name in broken]
    root = Path(sk.root).resolve()
    info = ProjectInfo(sk.config.name, root, sk.config.timezone)
    files: dict[str, str] = {}
    owner: dict[str, str] = {}
    for name in asked:
        if not accepted.get(name):
            continue
        try:
            given = dict(writers[name].write(list(accepted[name]), info))
        except Exception as error:
            problems.append(_unusable(name, f"{type(error).__name__}: {error}"))
            continue
        for path, content in given.items():
            fault = f"{owner[path]} writes it too" if path in owner else file_fault(path, content)
            if fault:
                problems.append(_unusable(name, f"{path}: {fault}"))
            else:
                files[path], owner[path] = content, name
    return TriggerFiles(
        dict(sorted(files.items())),
        tuple(start for start, _ in refused),
        tuple(_masked(sk, starts, problems)),
        {name: accepted[name] for name in asked if name in accepted},
        tuple(start for start, _ in starts),
    )


def _masked(
    sk: Planning, starts: list[tuple[StartLine, BoundLine]], problems: list[Problem]
) -> list[Problem]:
    """The problems without a secret in what a writer raised or gave."""
    if not problems:
        return problems
    environ = sk.environment
    known = declared_secrets(sk.registry, environ, sk.settings, sk.project_settings)
    known += [environ[name] for start, _ in starts for name in start.secrets if name in environ]
    mask = Masker(known).mask
    return [replace(problem, message=mask(problem.message)) for problem in problems]


def _starts(sk: Planning, problems: list[Problem]) -> list[tuple[StartLine, BoundLine]]:
    """The `START` lines of the flows. A flow whose line cannot be read gives its problems."""
    steps = {step.id: step for step in sk.registry.sources.all()}
    found = []
    for flow in sk.flows():
        planned = sk._plan(flow, None, sk.registry)
        built = planned.plan
        if built is not None and built.start is None:
            continue
        if built is None or built.start is None or built.start.step_id not in steps:
            problems += [p for p in planned.problems if p not in problems]
            continue
        line = built.start.line.location
        wrong = [p for p in planned.problems if p.code != MISSING_INPUT and p.location == line]
        if wrong:
            problems += wrong
            continue
        step = steps[built.start.step_id]
        where = flow.relative_to(sk.root) if flow.is_relative_to(sk.root) else flow
        params = start_params(built.start, sk.config.config)
        secrets = flow_secrets(sk, built, planned.remote)
        start = StartLine(where.as_posix(), step.name, params, step.id, secrets)
        found.append((start, built.start))
    return found


def file_fault(path: Any, content: Any) -> str:
    """Why a writer may not give this file; an empty text when it may."""
    if not isinstance(path, str) or not isinstance(content, str):
        return "its path or its content is no text"
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts or not pure.parts or "\\" in path:
        return "it is outside the project"
    return ""


def _unusable(name: str, reason: str) -> Problem:
    return Problem(
        "R012",
        f"the trigger writer {name!r} cannot be used: {reason}",
        hint="Correct or remove the package that registers it under skein.triggers.",
    )


def _nobody(start: StartLine, bound: BoundLine) -> Problem:
    hint = "Install a package with a writer for it (entry point group skein.triggers)."
    if start.step_id == EVERY_ID:
        hint = "Write an interval that divides an hour or a day, or 1 day or 7 days. " + hint
    return Problem(
        "R011",
        f"no installed trigger writer accepts `{bound.line.written_keyword} {bound.line.text}`",
        bound.line.location,
        hint,
    )
