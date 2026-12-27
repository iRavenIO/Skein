"""`ONCE` under a scenario title: a call, or a pass, is done once (docs/20 · `ONCE`)."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.controls import Stop
from tests.features.test_v070_once import STEPS, lines, records
from tests.support.v021 import write

MORE = '''

@then("handle {text}", outputs={"id": str, "times": int})
def handle(ctx, text):
    """Count what was handled; a file named bad-<text> makes it fail."""
    with Path("noted.txt").open("a") as stream:
        stream.write(text + "\\n")
    if Path("bad-" + text).exists():
        return Result.fail("bad " + text)
    times = Path("noted.txt").read_text().splitlines().count(text)
    return Result(0, outputs={"id": "id-" + text, "times": times})
'''


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for folder in ("steps", "flows"):
        (tmp_path / folder).mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS + MORE)
    (tmp_path / "mails.py").write_text(
        "from skein import Driver, capability\n\n\nclass Mail(Driver):\n"
        '    """Mail."""\n\n    @capability()\n    def send(self, to: str, text: str) -> str:\n'
        '        """Send."""\n        return to\n'
    )
    (tmp_path / "skein.toml").write_text(
        '[project]\nname = "shop"\n[drivers.mail]\nuse = "mails:Mail"\n'
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


PASSES = """  RUN and handle all [Handle all]
    AS [all]

  SCENARIO OUTLINE: Handle all
    ONCE for the order {{order}}
    THEN handle {{order}}
      AS [done]
    RETURN {{done.id}}
    PER [order] IN {{input.orders}}
{marks}"""


@pytest.mark.parametrize("marks", ["", "      IN PARALLEL {4}\n"], ids=["in order", "parallel"])
def test_a_schedule_over_an_overlapping_list(root: Path, marks: str) -> None:
    path = write(root, PASSES.format(marks=marks))
    first = Skein(root).run(path, {"orders": ["1", "2"]})
    assert first.outputs("all")["results"] == ["id-1", "id-2"], first.explain()
    second = Skein(root).run(path, {"orders": ["2", "3"]})
    assert second.status == "passed", second.explain()
    assert second.outputs("all") == {"results": ["id-2", "id-3"], "failed": 0, "rejected": None}
    assert sorted(lines(root, "noted.txt")) == ["1", "2", "3"]
    assert {tuple(r["key"]) for r in records(root)} == {
        ("shop", "Test", "Handle all", n) for n in "123"
    }
    assert {r["state"] for r in records(root)} == {"done"}


def test_a_failed_pass_is_done_again_by_the_next_run(root: Path) -> None:
    path = write(root, PASSES.format(marks="      ALLOW {1} FAILURES\n"))
    (root / "bad-2").touch()
    first = Skein(root).run(path, {"orders": ["1", "2"]})
    assert first.outputs("all")["failed"] == 1, first.explain()
    assert [r["key"][3] for r in records(root)] == ["1"]
    (root / "bad-2").unlink()
    second = Skein(root).run(path, {"orders": ["1", "2"]})
    assert second.outputs("all")["results"] == ["id-1", "id-2"]
    assert lines(root, "noted.txt") == ["1", "2", "2"]


def test_an_interrupted_pass_within_what_is_allowed(root: Path) -> None:
    path = write(root, PASSES.format(marks="      ALLOW {1} FAILURES\n"))
    Skein(root).run(path, {"orders": ["2"]})
    (record,) = (root / ".runs/once").glob("*.json")
    data = json.loads(record.read_text())
    record.write_text(json.dumps(data | {"state": "started", "outputs": {}}))
    run = Skein(root).run(path, {"orders": ["1", "2"]})
    assert run.exit_status == 5 and run.dir is not None
    (rejected,) = run.dir.rglob("rejected.jsonl")
    found = json.loads(rejected.read_text())
    assert (found["pass"], found["reason"]) == (2, "interrupted")
    assert "skein once forget" in found["message"]
    assert lines(root, "noted.txt") == ["2", "1"]


def test_a_pass_over_the_rows_of_a_file(root: Path) -> None:
    """The value is a field of a row, which only the worker reads."""
    flow = PASSES.format(marks="").replace("{order}", "{order.id}")
    path = write(root, flow)
    (root / "a.csv").write_text("id\n1\n2\n")
    (root / "b.csv").write_text("id\n2\n3\n")
    for name in ("a.csv", "b.csv"):
        run = Skein(root).run(path, {"orders": name})
        assert run.status == "passed", run.explain()
    assert run.outputs("all")["results"] == ["id-2", "id-3"]
    assert lines(root, "noted.txt") == ["1", "2", "3"]


CALL = """  RUN and handle it [Handle it] with {input.order}
    AS [it]
  THEN handle {it.id}
    AS [again]

  SCENARIO: Handle it
    NEEDS {order}
    ONCE for the order {order}
    THEN handle {order}
      AS [done]
    RETURN {done.id} AS [id] AND {done.times} AS [times]
"""


def test_a_call_returns_what_it_returned_then(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(root, CALL)
    first, second = (Skein(root).run(path, {"order": 7}) for _ in range(2))
    assert first.outputs("it") == second.outputs("it") == {"id": "id-7", "times": 1}
    assert second.outputs("again")["times"] == 2, second.explain()
    assert lines(root, "noted.txt") == ["7", "id-7", "id-7"]
    capsys.readouterr()
    assert main(["show", str(second.id)]) == 0
    shown = capsys.readouterr().out
    assert any("ONCE" in line and " once" in line for line in shown.splitlines()), shown


def test_a_scenario_without_return(root: Path) -> None:
    flow = """  RUN [Handle it]

  SCENARIO: Handle it
    ONCE {input.order}
    THEN handle x
"""
    path = write(root, flow)
    for _ in range(2):
        run = Skein(root).run(path, {"order": 7})
        assert run.status == "passed", run.explain()
    assert lines(root, "noted.txt") == ["x"]
    assert records(root)[0]["outputs"] == {}


def test_a_go_inside_the_call_is_part_of_it(root: Path) -> None:
    flow = """  RUN [Handle it]
    AS [it]

  SCENARIO: Handle it
    ONCE {input.order}
    THEN handle x
      ON [failed]
        GO [Mend]

  SCENARIO: Mend
    THEN handle y
      AS [y]
    RETURN {y.id}
"""
    path = write(root, flow)
    (root / "bad-x").touch()
    (root / "bad-y").touch()
    assert Skein(root).run(path, {"order": 7}).status == "failed"
    assert records(root) == []
    (root / "bad-y").unlink()
    for _ in range(2):
        run = Skein(root).run(path, {"order": 7})
        assert run.outputs("it") == {"value": "id-y"}, run.explain()
    assert lines(root, "noted.txt") == ["x", "y", "x", "y"]


def stepwise(root: Path, path: Path, inputs: dict[str, Any]) -> Any:
    run = Skein(root).run(path, inputs, executor="inline", stop=Stop.pause())
    for _ in range(60):
        if run.status != "paused":
            return run
        run = Skein(root).resume(run.id or "", executor="inline", stop=Stop.pause())
    raise AssertionError("the run does not end")


@pytest.mark.parametrize(
    ("flow", "inputs"),
    [
        (PASSES.format(marks=""), {"orders": ["1", "2"]}),
        (PASSES.format(marks="      IN PARALLEL {2}\n"), {"orders": ["1", "2"]}),
        (CALL, {"order": 7}),
    ],
    ids=["passes", "parallel", "call"],
)
def test_a_resume_after_every_line(root: Path, flow: str, inputs: dict[str, Any]) -> None:
    path = write(root, flow)
    first = stepwise(root, path, inputs)
    assert first.status == "passed", first.explain()
    before = lines(root, "noted.txt")
    assert {r["state"] for r in records(root)} == {"done"}
    second = stepwise(root, path, inputs)
    assert second.status == "passed", second.explain()
    assert len(lines(root, "noted.txt")) - len(before) == ("RUN and handle it" in flow)


def test_a_dry_run_touches_no_record(root: Path) -> None:
    assert Skein(root).run(write(root, CALL), {"order": 7}, dry_run=True).status == "passed"
    assert not (root / ".runs/once").exists()


@pytest.fixture
def codes(root: Path) -> Callable[..., list[tuple[str, int]]]:
    def plan(flow: str, **inputs: object) -> list[tuple[str, int]]:
        problems = Skein(root).plan(write(root, flow), inputs).problems
        return [(p.code, p.location.line if p.location else 0) for p in problems]

    return plan


def test_plan_problems(codes: Callable[..., list[tuple[str, int]]]) -> None:
    title = "\n  SCENARIO: Handle it\n    ONCE {input.a}\n    THEN handle x\n"
    assert codes("  RUN [Handle it]\n" + title, a=1) == []
    assert codes("  RUN [Handle it]\n" + title) == [("P012", 6)]
    assert codes("  RUN [Handle it]\n" + title.replace(" {input.a}", ""), a=1) == [("P047", 5)]
    assert codes("  RUN [Handle it]\n" + title.replace("input.a", "no.one"), a=1) == [("D001", 5)]
    assert codes("  GO [Handle it]\n" + title, a=1) == [("P044", 2)]
    assert codes("  THEN fail for a\n    ON [failed]\n      GO [Handle it]\n" + title, a=1) == [
        ("P044", 2)
    ]
    assert codes(title[1:], a=1) == [("P044", 2)]
