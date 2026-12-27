"""The docs process: python -m skein.wiki.worker <folder> prints the pages as JSON."""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

from skein.registry.package import contracts_of, load_package
from skein.wiki.pages import build


def main(argv: list[str] | None = None) -> int:
    folder = Path((argv if argv is not None else sys.argv[1:])[0])
    with contextlib.redirect_stdout(sys.stderr):  # what an import prints is not the answer
        package = load_package(folder)
        errors = [p.message for p in package.problems]
        result = build(package, contracts_of(package)) if not errors else {}
    print(json.dumps({"errors": errors, **result}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
