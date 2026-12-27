"""skein lint: check a step or driver package against the interface (docs/18)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from skein.model.feature import Location
from skein.model.plan import Problem

TIMEOUT_S = 120


def lint_folder(folder: str | Path) -> list[Problem]:
    """The problems of one package folder (its `pyproject.toml` and `src/`).

    The package is imported in a child process with its own `src/` first on `sys.path`, so a
    broken package cannot break the caller and packages with the same module names can be
    linted one after the other."""
    path = Path(folder).resolve()
    try:
        done = subprocess.run(
            [sys.executable, "-m", "skein.lint.worker", str(path)],
            capture_output=True,
            text=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return [_failed(path, f"linting took longer than {TIMEOUT_S} s")]
    try:
        found = json.loads(done.stdout)
    except ValueError:
        tail = (done.stderr.strip().splitlines() or ["no output"])[-1]
        return [_failed(path, f"the lint process failed: {tail}")]
    return [
        Problem(item["code"], item["message"], Location(item["file"], item["line"]), item["hint"])
        for item in found
    ]


def _failed(path: Path, message: str) -> Problem:
    return Problem(
        "L003",
        f"cannot lint {path.name}: {message}",
        Location(str(path), 1),
        "Run the package's own tests and correct the import error first.",
    )


def lint(folders: Sequence[str | Path]) -> dict[str, list[Problem]]:
    """Lint several package folders. The keys are the folders as given."""
    return {str(folder): lint_folder(folder) for folder in folders}
