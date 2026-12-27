"""`python -m tests.look.save <folder>`: write the answer of every case to `<folder>/<case>.txt`.
`before/` was made this way before the first change of the look, and is never made again."""

from __future__ import annotations

import sys
import tempfile
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.look.capture import Answer, Case, capture
from tests.look.cases import CASES

AT_ONCE = 8


def answers(cases: Iterable[Case] = CASES) -> dict[str, Answer]:
    """The answer of each case, each in a folder of its own."""

    def one(case: Case) -> tuple[str, Answer]:
        with tempfile.TemporaryDirectory(prefix="look-") as folder:
            return case.name, capture(case, Path(folder).resolve())

    with ThreadPoolExecutor(AT_ONCE) as pool:
        return dict(pool.map(one, cases))


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(parents=True, exist_ok=True)
    chosen = [case for case in CASES if len(sys.argv) < 3 or case.name in sys.argv[2:]]
    for name, answer in answers(chosen).items():
        (target / f"{name}.txt").write_text(answer.text(), encoding="utf-8")
