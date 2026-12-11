"""Match a line to a step."""

import re
from difflib import get_close_matches

from skein.model.definitions import StepDef
from skein.model.feature import Line
from skein.model.plan import Problem
from skein.registry.sources import StepSources
from skein.sdk.patterns import compile_pattern


def match_line(line: Line, sources: StepSources) -> StepDef | Problem:
    patterns: list[str] = []
    for source, candidates in sources.candidates(line.kind):
        matches = [
            step
            for step in candidates
            if compile_pattern(step.pattern).match(line.text) is not None
        ]
        patterns.extend(re.sub(r"\{(\w+):\w+\}", r"{\1}", step.pattern) for step in candidates)
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            return Problem(
                "P001",
                f"{line.written_keyword} {line.text!r} matches two or more steps "
                f"in source {source!r}",
                line.location,
                "Make these patterns distinct: " + ", ".join(step.pattern for step in matches),
            )
    closest = get_close_matches(line.text, list(dict.fromkeys(patterns)), n=3, cutoff=0)
    hint = (
        "Closest patterns: " + "; ".join(closest)
        if closest
        else f"Add a {line.written_keyword} step to a configured source."
    )
    return Problem(
        "P002", f"no {line.written_keyword} step matches {line.text!r}", line.location, hint
    )
