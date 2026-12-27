"""Step sources and their precedence."""

from collections.abc import Iterator
from dataclasses import dataclass, field

from skein.model.definitions import StepDef


@dataclass
class StepSources:
    sources: list[tuple[str, list[StepDef]]] = field(default_factory=list)
    packages: frozenset[str] = frozenset()  # the sources that are installed packages

    def candidates(self, kind: str) -> Iterator[tuple[str, list[StepDef]]]:
        for name, steps in self.sources:
            yield name, [step for step in steps if step.kind == kind]

    def all(self) -> list[StepDef]:
        return [step for _, steps in self.sources for step in steps]
