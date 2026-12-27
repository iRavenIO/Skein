"""Resolve environment variables: shell, then --env file, then [env]."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

Source = Literal["shell", "file", "defaults"]

_LINE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)")


@dataclass(frozen=True)
class ResolvedEnv(Mapping[str, str]):
    """Variable values with the source each one came from."""

    variables: dict[str, str] = field(default_factory=dict)
    sources: dict[str, Source] = field(default_factory=dict)

    def __getitem__(self, name: str) -> str:
        return self.variables[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self.variables)

    def __len__(self) -> int:
        return len(self.variables)

    def source(self, name: str) -> Source | None:
        return self.sources.get(name)

    def subset(self, names: Iterable[str]) -> dict[str, str]:
        return {name: self.variables[name] for name in names if name in self.variables}


def parse_env_file(text: str, where: str = ".env") -> dict[str, str]:
    """`NAME=value` lines, `#` comments, optional quotes, no interpolation."""
    values: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _LINE.fullmatch(line)
        if match is None:
            raise ValueError(f"{where}:{number}: expected NAME=value")
        name, value = match.groups()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[name] = value
    return values


def resolve_env(
    shell: Mapping[str, str], env_file: str | Path | None, defaults: Mapping[str, str]
) -> ResolvedEnv:
    values: dict[str, str] = {}
    sources: dict[str, Source] = {}
    layers: list[tuple[Source, Mapping[str, str]]] = [("defaults", defaults)]
    if env_file is not None:
        path = Path(env_file)
        if not path.is_file():
            raise ValueError(f"env file not found: {path}")
        layers.append(("file", parse_env_file(path.read_text(encoding="utf-8-sig"), str(path))))
    layers.append(("shell", shell))
    for source, layer in layers:
        for name, value in layer.items():
            values[name], sources[name] = value, source
    return ResolvedEnv(values, sources)
