"""The lint process: python -m skein.lint.worker <folder> prints the problems as JSON."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

from skein.lint.drivers import check_drivers
from skein.lint.package import check_package
from skein.lint.steps import check_steps
from skein.model.plan import Problem
from skein.registry.package import load_package


def run(folder: Path) -> list[Problem]:
    package = load_package(folder)
    return [*check_package(package), *check_steps(package), *check_drivers(package)]


def main(argv: list[str] | None = None) -> int:
    folder = Path((argv if argv is not None else sys.argv[1:])[0])
    with contextlib.redirect_stdout(sys.stderr):  # what an import prints is not the answer
        found = run(folder)
    print(
        json.dumps(
            [
                {
                    "code": p.code,
                    "message": p.message,
                    "file": p.location.file if p.location else str(folder),
                    "line": p.location.line if p.location else 1,
                    "hint": p.hint,
                }
                for p in found
            ]
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
