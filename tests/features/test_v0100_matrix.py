"""The matrix of `OTHERWISE`: each kind of line, whether the step passes, skips or fails,
in the same run, in a later run and after a resume, with and without `ONCE`."""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.support.otherwise import LINES, calls, flow, otherwise_project
from tests.support.resume import cut, resume
from tests.support.v021 import journal, skein, write

ENDS = {"passes": "help", "skips": "nothing", "fails": "bad"}
SCENARIO = (
    "  RUN [Reply]\n    AS [answer]\n{under}  THEN {{answer.text?}} is told\n"
    "  SCENARIO: Reply\n{once}    WHEN the model answers bad\n      AS [asked]\n"
    "    RETURN {{asked.text}} AS [text] AND {{asked.sure}} AS [sure]\n{end}"
)
ONCE = "    ONCE {input.key}\n"
# `WAIT` and `RUN` lines take no `ONCE`; that of a call stands under the title of its scenario.
CASES = [
    (kind, once)
    for kind in (*LINES, "RUN", "SCENARIO")
    for once in (False, True)
    if not (once and LINES.get(kind, ("",))[0].startswith("WAIT"))
]


def body(kind: str, once: bool, how: str) -> str:
    instead = f"    OTHERWISE {how} is taken instead\n"
    if kind in LINES:
        text = flow(LINES[kind][0], f"{how} is taken instead")
        return text.replace("    OTHERWISE", f"{ONCE}    OTHERWISE") if once else text
    under, end = (instead, "") if kind == "RUN" else ("", instead)
    return SCENARIO.format(under=under, end=end, once=ONCE if once else "")


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return otherwise_project(tmp_path)


def counts(root: Path) -> tuple[int, int]:
    """How often the line ran, and the step of its OTHERWISE."""
    words = [call.split()[0] for call in calls(root)]
    return words.count("line"), words.count("instead")


def check(done: Any, end: str, reason: str) -> None:
    assert done.status == ("failed" if end == "fails" else "passed"), done.explain()
    if end == "fails":
        assert done.failure.reason == reason  # the first failure, not that of the step
    else:
        given = {"text": "help", "sure": False} if end == "passes" else {}
        assert done.outputs("answer") == given


@pytest.mark.parametrize("end", ENDS)
@pytest.mark.parametrize(("kind", "once"), CASES)
def test_the_matrix(root: Path, kind: str, once: bool, end: str) -> None:
    reason = LINES[kind][1] if kind in LINES else "failed"
    path = write(root, body(kind, once, ENDS[end]))
    first = skein(root).run(path, {"key": "k"})
    check(first, end, reason)
    line, instead = counts(root)
    assert line >= 1 and instead == 1
    # What the record of ONCE says: done when the flow went on with something in its place. The
    # record of a call is gone when the call failed, also when its RUN line was settled.
    kept = once and (end == "passes" or (end == "skips" and kind == "SCENARIO")) and kind != "RUN"
    found = [json.loads(p.read_text())["state"] for p in root.glob(".runs/once/*.json")]
    assert found == (["done"] if kept else [])

    # A later run does the line again, unless a record says that it is done.
    second = skein(root).run(path, {"key": "k"})
    check(second, end, reason)
    later = counts(root)
    if kept:
        assert later == (line, instead), second.explain()
    else:
        ran = f"first run {first.id}\n{second.explain()}"
        assert later[0] > line and later[1] == 2 * instead, ran

    # The engine died when the step had started: a resume goes on with the step, not the line.
    at = [record["type"] for record in journal(first)].index("otherwise.started")
    cut(first, at + 1)
    check(resume(root, first), end, reason)
    assert counts(root) == (later[0], later[1] + 1)
