"""A run with passes at the same time goes on after the engine was killed (docs/03 · Resume)."""

import json
import shutil
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.model.controls import Stop
from tests.support.parallel import nap_project
from tests.support.processes import stop_all
from tests.support.v021 import journal, write

BODY = """  RUN [Count all]
    AS [all]
  THEN work {all.failed}
    AS [later]

  SCENARIO OUTLINE: Count all
    THEN count {x} in {input.log}
      AS [first]
    THEN count {first.value}! in {input.log}
      AS [second]
    RETURN {second.value}
    PER [x] IN {input.items}
      IN PARALLEL {4}
"""
ITEMS = list("abcdefgh")
WANTED = [f"{item}!" for item in ITEMS]


def records_of(folder: Path) -> list[dict[str, Any]]:
    file = folder / "journal.jsonl"
    lines = file.read_text().split("\n")[:-1] if file.exists() else []
    return [json.loads(line) for line in lines]


def killed(root: Path, enough: Any) -> Path:
    """Start `skein run` and kill it once `enough` says so of the journal's records."""
    code = (
        "import sys; from skein import Skein; "
        "Skein('.').run('flows/test.skein', {'items': list('abcdefgh'), 'log': sys.argv[1]})"
    )
    command = [sys.executable, "-c", code, str(root / "log.txt")]
    process = subprocess.Popen(command, cwd=root)
    deadline = time.monotonic() + 60
    try:
        while time.monotonic() < deadline:
            for folder in (root / ".runs").glob("*"):
                if enough(records_of(folder)):
                    return folder
            assert process.poll() is None, "the run ended before it could be killed"
            time.sleep(0.01)
        raise AssertionError("the run did not get far enough")
    finally:
        process.kill()
        process.wait()
        # The machine stops, so its workers do too. Nothing may write a result after this.
        stop_all(root)


def returned(records: list[dict[str, Any]]) -> set[str]:
    return {r["branch"] for r in records if r["type"] == "return"}


def unsafe(root: Path) -> None:
    """Let the step `count` use a capability that is not safe to repeat."""
    (root / "writers.py").write_text(
        "from skein import Driver, capability\n\n\n"
        "class Writer(Driver):\n    @capability()\n    def put(self) -> int:\n"
        '        """Write once."""\n        return 1\n'
    )
    with (root / "skein.toml").open("a") as stream:
        stream.write('\n[drivers.writer]\nuse = "writers:Writer"\n')
    for file in (root / "steps").glob("*.py"):
        old = '@then("count {text} in {log}", '
        file.write_text(file.read_text().replace(old, old + 'drivers={"writer": ["put"]}, '))


@pytest.mark.parametrize(("safe", "rerun"), [(True, False), (False, False), (False, True)])
def test_only_unfinished_passes_go_on(tmp_path: Path, safe: bool, rerun: bool) -> None:
    root = nap_project(tmp_path, "[skein]\nmax_parallel = 4\n")
    if not safe:
        unsafe(root)
    write(root, BODY)
    folder = killed(root, lambda records: len(returned(records)) >= 3)
    before = records_of(folder)
    done = returned(before)
    closed = {r["job_id"] for r in before if r["type"] == "attempt.finished"}
    unknown = {
        r["job_id"]: r["branch"]
        for r in before
        if r["type"] == "attempt.started"
        and r["job_id"] not in closed
        # A job whose result is on disk is used, not run again.
        and not (folder / r["job"]["options"]["logdir"] / "result.json").exists()
    }

    run = Skein(root).resume(folder.name, rerun_interrupted=rerun)

    assert run.status == "passed", run.explain()
    after = journal(run)[len(before) :]
    assert not {r["branch"] for r in after if r["type"] == "line.started"} & done
    results = run.outputs("all")["results"]
    # The record of a job is written twice: before it starts, and with its process.
    again = Counter(
        r["job_id"] for r in after if r["type"] == "attempt.started" and r.get("locator")
    )
    if safe or rerun:
        assert results == WANTED
        assert unknown.keys() <= again.keys()
        assert set(again.values()) == {1}
    else:  # an interrupted job that is not safe fails its pass
        failed = {int(branch.split(":")[1]) for branch in unknown.values()}
        assert not unknown.keys() & again.keys()
        assert results == [None if n in failed else w for n, w in enumerate(WANTED, 1)]
    assert run.outputs("later")


def paused_inside(tmp_path: Path, line: int, body: str = BODY, items: Any = ITEMS) -> Any:
    root = nap_project(tmp_path, "[skein]\nmax_parallel = 4\n")
    log = str(root / "log.txt")
    sk = Skein(root)
    run = sk.run(write(root, body), {"items": items, "log": log}, stop=Stop.to(line))
    assert run.status == "paused", run.explain()
    assert run.id is not None
    return sk, run


def test_every_branch_goes_on_after_a_stop(tmp_path: Path) -> None:
    sk, run = paused_inside(tmp_path, 10)
    done = sk.resume(run.id)
    assert done.status == "passed", done.explain()
    assert done.outputs("all")["results"] == WANTED
    lines = (sk.root / "log.txt").read_text().split()
    assert sorted(lines) == sorted([*ITEMS, *WANTED])  # nothing ran twice


@pytest.mark.parametrize("option", ["STOP ON FAILURE", "ALLOW {0} FAILURES"])
def test_a_failed_pass_counts_after_a_resume(tmp_path: Path, option: str) -> None:
    body = BODY.replace("count {x} in {input.log}", "work {x}").replace("{4}", "{2}")
    body = body.rstrip("\n") + f"\n      {option}\n"
    sk, run = paused_inside(tmp_path, 10, body, ["a", "bad", "c", "d"])
    done = sk.resume(run.id)
    assert done.status == "failed", done.explain()
    assert done.failure is not None
    if option.startswith("STOP"):
        assert done.failure.message.startswith("pass 2, item index 1:")
    else:
        assert done.failure.reason == "too_many_failures"


SIMPLE = """  RUN [Every]
    AS [all]

  SCENARIO OUTLINE: Every
    THEN work {x}
      AS [first]
    THEN work {first.value}!
      AS [second]
    RETURN {second.value}
    PER [x] IN {input.items}
      IN PARALLEL {2}
"""
NESTED = """  RUN [Outer]
    AS [all]

  SCENARIO OUTLINE: Outer
    RUN [Inner]
      AS [one]
    RUN [Inner]
      AS [two]
    RETURN {two.results}
    PER [xs] IN {input.items}
      IN PARALLEL {2}

  SCENARIO OUTLINE: Inner
    THEN work {x}
      AS [done]
    RETURN {done.value}
    PER [x] IN {xs}
      IN PARALLEL {2}
"""
ALLOWED = """  RUN [Again]
    AS [all]

  SCENARIO: Again
    RUN [Every]
      AS [second]
      ON failed passes [failed]
        GO to [Close]

  SCENARIO: Close
    RETURN {run.failure.reason} AS [results]

  SCENARIO OUTLINE: Every
    THEN work {x}
    PER [x] IN {input.items}
      IN PARALLEL {2}
      ALLOW {0} FAILURES
"""


@pytest.mark.parametrize(
    ("body", "items", "wanted"),
    [
        (SIMPLE + "      STOP ON FAILURE\n", ["a", "b", "c"], ["a!", "b!", "c!"]),
        (SIMPLE, ["a", "bad", "c"], ["a!", None, "c!"]),
        (NESTED, [["a", "b"], ["c"]], [["a", "b"], ["c"]]),
        (ALLOWED, ["a", "bad", "c"], "too_many_failures"),
    ],
    ids=["stop", "rejected", "nested", "allow"],
)
def test_a_resume_at_every_point_gives_the_same_outputs(
    tmp_path: Path, body: str, items: Any, wanted: Any
) -> None:
    """Cut the journal after each record, as a crash would, and resume."""
    root = nap_project(tmp_path, "[skein]\nmax_parallel = 4\n")
    sk = Skein(root)
    whole = sk.run(write(root, body), {"items": items}, executor="inline")
    assert whole.status == "passed" and whole.dir is not None, whole.explain()
    assert whole.outputs("all")["results"] == wanted
    metrics = json.loads((whole.dir / "run.json").read_text())["metrics"]
    file = whole.dir / "journal.jsonl"
    lines = file.read_text().splitlines(keepends=True)
    failures = []
    for cut in range(1, len(lines)):
        file.write_text("".join(lines[:cut]))
        # Work that the kept records do not know cannot be there: a job is recorded first.
        known = {json.loads(line).get("job_id", "0/0").split("/")[1] for line in lines[:cut]}
        for folder in (whole.dir / "steps").iterdir():
            if str(int(folder.name.split("-")[0])) not in known:
                shutil.rmtree(folder)
        assert whole.id is not None
        done = sk.resume(whole.id, executor="inline")
        if done.status != "passed":
            failures.append((cut, lines[cut - 1], done.explain()))
            continue
        assert done.outputs("all")["results"] == wanted, (cut, lines[cut - 1])
        assert json.loads((whole.dir / "run.json").read_text())["metrics"] == metrics, cut
    assert not failures
