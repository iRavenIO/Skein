"""Helpers every command of the CLI uses."""

from collections.abc import Sequence
from pathlib import Path

from skein.model.plan import Problem


def _root(path: str | None) -> Path:
    start = Path(path).resolve() if path else Path.cwd()
    if not start.is_dir():
        start = start.parent
    return next((p for p in (start, *start.parents) if (p / "skein.toml").is_file()), Path.cwd())


def _problems(problems: Sequence[Problem]) -> None:
    for problem in problems:
        at = problem.location
        prefix = f"{at.file}:{at.line}:{at.column}" if at else "<project>:1:1"
        print(f"{prefix}: {problem.message}")
        if problem.hint:
            print(f"  {problem.hint}")
