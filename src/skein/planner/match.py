"""Match a line to a step."""

import re
from collections.abc import Mapping
from difflib import get_close_matches
from pathlib import PurePath

from skein.model.definitions import DriverDef, StepDef
from skein.model.feature import Line
from skein.model.plan import Problem
from skein.planner.withs import choose
from skein.registry.sources import StepSources
from skein.sdk.patterns import compile_pattern

TWO_PACKAGES = "P052"
# The kinds of the steps that answer a line, in their order; any other line takes its own kind.
KINDS_OF = {"otherwise": ("otherwise", "task")}
ANOTHER = {"task": ("otherwise",), "otherwise": ("wait", "start", "watch")}


def _fixed_words(step: StepDef) -> list[str]:
    return re.sub(r"\{[^{}]*\}", " ", step.pattern).split()


def _extends(longer: list[str], shorter: list[str]) -> bool:
    """Whether one sentence is the other with more fixed words."""
    rest = iter(longer)
    return len(longer) > len(shorter) and all(word in rest for word in shorter)


def _fullest(matches: list[StepDef]) -> StepDef | None:
    """The step whose sentence has every fixed word of the others, in order, and more."""
    for step in matches:
        words = _fixed_words(step)
        if all(_extends(words, _fixed_words(other)) for other in matches if other is not step):
            return step
    return None


def _where(step: StepDef) -> str:
    """The sentence of a step, with its name and the end of the path of its file."""
    file = "/".join(PurePath(step.source_file).parts[-2:])
    return f"{step.pattern} ({', '.join(part for part in (step.name, file) if part)})"


def _one(line: Line, source: str, matches: list[StepDef]) -> StepDef | Problem:
    """The step of one source that fits, or the longest sentence of several."""
    found = matches[0] if len(matches) == 1 else _fullest(matches)
    return found or Problem(
        "P001",
        f"{line.written_keyword} {line.text!r} matches two or more steps in source {source!r}",
        line.location,
        "Make these patterns distinct: " + ", ".join(map(_where, matches)),
    )


def _of_packages(
    line: Line, found: list[tuple[str, StepDef]], contracts: Mapping[str, DriverDef]
) -> StepDef | Problem:
    """The step whose drivers take the bindings of the line's `WITH` lines, then the one with
    the longest sentence."""
    if len({source for source, _ in found}) > 1 and line.sublines.withs:
        fitting = [entry for entry in found if not choose(line, entry[1], contracts)[1]]
        found = fitting or found
    steps = [step for _, step in found]
    if len({source for source, _ in found}) == 1:
        return _one(line, found[0][0], steps)
    if (fullest := _fullest(steps)) is not None:
        return fullest
    asked = "; ".join(
        f"{source}: {', '.join(step.drivers) or 'no driver'}" for source, step in found
    )
    return Problem(
        TWO_PACKAGES,
        f"{line.written_keyword} {line.text!r} matches steps of several packages: "
        + ", ".join(f"{step.id} ({source})" for source, step in found),
        line.location,
        "Say which one with WITH [binding], a binding that only one of them takes "
        f"({asked}). Or let a step in the project's steps/ folder answer the line, or remove a "
        "package from [use] steps.",
    )


def match_line(
    line: Line, sources: StepSources, contracts: Mapping[str, DriverDef] | None = None
) -> StepDef | Problem:
    """The step of a line. The sources are asked in their order, and the first one with a step
    that fits answers. Packages are the exception: their order says nothing, so when steps of
    several packages fit, the line itself must say which one it means. `contracts` are those
    of the driver names, for its `WITH` lines. Under `OTHERWISE` the `@otherwise` steps of all
    sources go before the task steps."""
    patterns: list[str] = []
    for kind in KINDS_OF.get(line.kind, (line.kind,)):
        found = _of_kind(line, kind, sources, contracts or {}, patterns)
        if found is not None:
            return found
    if (other := _of_another_kind(line, sources)) is not None:
        return other
    closest = get_close_matches(line.text, list(dict.fromkeys(patterns)), n=3, cutoff=0)
    hint = (
        "Closest patterns: " + "; ".join(closest)
        if closest
        else f"Add a {line.written_keyword} step to a configured source."
    )
    return Problem(
        "P002", f"no {line.written_keyword} step matches {line.text!r}", line.location, hint
    )


def _of_another_kind(line: Line, sources: StepSources) -> Problem | None:
    """Between `OTHERWISE` and the other lines, a sentence that fits a step of a kind that
    cannot stand there has a message that says so."""
    for kind in ANOTHER.get(line.kind, ()):
        for _, candidates in sources.candidates(kind):
            for step in candidates:
                if compile_pattern(step.pattern).match(line.text) is None:
                    continue
                if kind == "otherwise":
                    text = f"the step {step.name} stands only under OTHERWISE"
                    hint = "Make it with @then to use it as a line of its own as well."
                else:
                    text = f"the step {step.name} is for {step.keyword.upper()} lines"
                    hint = "Under OTHERWISE stands a step for GIVEN, WHEN, THEN or OTHERWISE."
                return Problem(
                    "P002",
                    f"no {line.written_keyword} step matches {line.text!r}: {text}",
                    line.location,
                    hint,
                )
    return None


def _of_kind(
    line: Line,
    kind: str,
    sources: StepSources,
    contracts: Mapping[str, DriverDef],
    patterns: list[str],
) -> StepDef | Problem | None:
    """The step of this kind, or None. `patterns` gets those that were compared."""
    packaged: dict[str, tuple[str, StepDef]] = {}  # by id: a package may use a step of another
    for source, candidates in sources.candidates(kind):
        is_package = source in sources.packages
        if packaged and not is_package:
            continue
        matches = [
            step
            for step in candidates
            if compile_pattern(step.pattern).match(line.text) is not None
        ]
        patterns.extend(re.sub(r"\{(\w+):\w+\}", r"{\1}", step.pattern) for step in candidates)
        if is_package:
            for step in matches:
                packaged.setdefault(step.id, (source, step))
        elif matches:
            return _one(line, source, matches)
    if packaged:
        return _of_packages(line, list(packaged.values()), contracts)
    return None
