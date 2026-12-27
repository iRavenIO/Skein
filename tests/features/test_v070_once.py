"""`ONCE` on a line, over the runs of a project (docs/20 · `ONCE`)."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.model.serialize import to_json
from tests.support.v021 import journal, write

MAILS = '''from pathlib import Path

from skein import Driver, capability


class Mail(Driver):
    """Sends messages."""

    @capability()
    def send(self, to: str, text: str) -> str:
        """Send a message."""
        with Path("sent.txt").open("a") as stream:
            stream.write(f"{to}: {text} {self.once_key}\\n")
        if text == "refuse":
            raise ValueError("refused")
        return f"id-{to}"
'''
STEPS = '''from pathlib import Path

from skein import File, Result, then


@then("mail {text} to {to}", drivers={"mail": ["send"]}, outputs={"id": str},
      dry_outputs={"id": "dry"})
def mail(ctx, text, to):
    """Send a message."""
    return Result(0, outputs={"id": ctx.drivers.mail.send(to, text)})


@then("note {text}", outputs={"key": str, "file": File, "times": int}, cache=True)
def note(ctx, text):
    """Write a file, and count how often it did."""
    with Path("noted.txt").open("a") as stream:
        stream.write(text + "\\n")
    path = Path(ctx.workdir) / "note.txt"
    path.write_text(text)
    times = len(Path("noted.txt").read_text().splitlines())
    return Result(0, outputs={"key": str(ctx.once_key), "file": File(path), "times": times})


@then("fail for {text}")
def failing(ctx, text):
    """Fail, and count how often."""
    with Path("noted.txt").open("a") as stream:
        stream.write(text + "\\n")
    raise RuntimeError("not now")


@then("the file {file:file} is read", outputs={"text": str})
def read_it(ctx, file):
    """Read a file."""
    return Result(0, outputs={"text": file.path.read_text()})
'''


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "flows").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "mails.py").write_text(MAILS)
    (tmp_path / "skein.toml").write_text(
        '[project]\nname = "shop"\n[drivers.mail]\nuse = "mails:Mail"\n'
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


def lines(root: Path, name: str) -> list[str]:
    path = root / name
    return path.read_text().splitlines() if path.exists() else []


def records(root: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text()) for p in sorted((root / ".runs/once").glob("*.json"))]


SEND = """  THEN mail hello to {input.who}
    AS [sent]
    ONCE for the customer {input.who}
"""


def test_two_runs_send_once(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write(root, SEND)
    first, second, other = (Skein(root).run(path, {"who": who}) for who in ("ann", "ann", "bob"))
    for run in (first, second, other):
        assert run.status == "passed", run.explain()
    assert second.outputs("sent") == first.outputs("sent") == {"id": "id-ann"}
    assert [line.split(":")[0] for line in lines(root, "sent.txt")] == ["ann", "bob"]
    found = {r["key"][3]: r for r in records(root)}
    assert found["ann"]["key"] == ["shop", "Test", "sent", "ann"]
    assert found["ann"]["state"] == "done" and found["ann"]["run"] == first.id
    # The driver has the hash of the key, for a service that takes one.
    assert (root / f".runs/once/{lines(root, 'sent.txt')[0].split()[-1]}.json").exists()
    assert main(["show", str(second.id)]) == 0
    assert " once" in capsys.readouterr().out


def test_the_engine_gives_only_the_key(root: Path) -> None:
    run = Skein(root).run(write(root, SEND), {"who": "ann"})
    job = next(r["job"] for r in journal(run) if r["type"] == "attempt.started")
    once = job["options"]["once"]
    assert once["key"] == ["shop", "Test", "sent", "ann"] and len(once["hash"]) == 64


def test_the_outputs_outlive_the_run_that_made_them(root: Path) -> None:
    path = write(
        root,
        "  THEN note hello\n    AS [n]\n    ONCE {input.day}\n"
        "  THEN the file {n.file} is read\n    AS [r]\n",
    )
    first = Skein(root).run(path, {"day": 1})
    assert first.dir is not None and first.outputs("n")["key"] != "None"
    shutil.rmtree(first.dir)
    second = Skein(root).run(path, {"day": "1"})
    assert second.outputs("r") == {"text": "hello"}, second.explain()
    assert second.outputs("n")["times"] == 1
    # A line with a value of ONCE never comes from the result cache.
    third = Skein(root).run(path, {"day": 2})
    assert third.outputs("n")["times"] == 2
    assert not any(r["result"].get("cached") for r in journal(third) if "result" in r)


OUTLINE = """  RUN [All]
    AS [all]

  SCENARIO OUTLINE: All
    THEN mail hello to {row.name}
      AS [sent]
      ONCE for {row.name}
    RETURN {sent.id}
    PER [row] IN {input.file}
"""


@pytest.mark.parametrize("parallel", ["", "      IN PARALLEL {4}\n"])
def test_an_outline_where_one_value_was_done_before(root: Path, parallel: str) -> None:
    """The value is a field of a row, which only the worker reads."""
    path = write(root, OUTLINE + parallel)
    (root / "a.csv").write_text("name\nann\nbob\n")
    (root / "b.csv").write_text("name\ncat\nbob\ndan\n")
    assert Skein(root).run(path, {"file": "a.csv"}).status == "passed"
    run = Skein(root).run(path, {"file": "b.csv"})
    assert run.outputs("all")["results"] == ["id-cat", "id-bob", "id-dan"], run.explain()
    sent = sorted(line.split(":")[0] for line in lines(root, "sent.txt"))
    assert sent == ["ann", "bob", "cat", "dan"]


def test_a_failed_line_is_tried_again_by_the_next_run(root: Path) -> None:
    path = write(root, "  THEN mail {input.text} to ann\n    AS [sent]\n    ONCE {input.id}\n")
    assert Skein(root).run(path, {"text": "refuse", "id": 1}).status == "failed"
    assert records(root) == []
    assert Skein(root).run(path, {"text": "hello", "id": 1}).status == "passed"
    assert len(lines(root, "sent.txt")) == 2


def test_a_safe_step_with_a_value_keeps_its_attempts(root: Path) -> None:
    path = write(
        root,
        "  THEN fail for {input.id}\n    AS [f]\n    ONCE {input.id}\n"
        "    RETRY 3 TIMES EVERY 1 ms\n",
    )
    assert Skein(root).run(path, {"id": "x"}).status == "failed"
    assert lines(root, "noted.txt") == ["x"] * 3 and records(root) == []


def test_a_bare_once_on_a_safe_step_is_not_retried(root: Path) -> None:
    path = write(root, "  THEN fail for x\n")
    Skein(root).run(path)
    assert lines(root, "noted.txt") == ["x"] * 3
    (root / "noted.txt").unlink()
    run = Skein(root).run(write(root, "  THEN fail for x\n    ONCE and never again\n"))
    assert run.status == "failed" and lines(root, "noted.txt") == ["x"]
    assert records(root) == []


@pytest.mark.parametrize("value", [None, "", []])
def test_an_empty_value_fails_the_line(root: Path, value: object) -> None:
    path = write(root, SEND.replace("mail hello to {input.who}", "mail a to b"))
    run = Skein(root).run(path, {"who": value})
    assert run.status == "failed" and "value of ONCE is empty" in run.explain()
    assert lines(root, "sent.txt") == []


def test_a_dry_run_reads_and_writes_no_record(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(root, SEND)
    assert main(["run", str(path), "--input", "who=ann", "--dry-run"]) == 0
    assert records(root) == [] and lines(root, "sent.txt") == []
    assert "mail.send, once" in "".join(capsys.readouterr())


def plan_codes(root: Path, flow: str, **inputs: object) -> list[tuple[str, int]]:
    problems = Skein(root).plan(write(root, flow), inputs).problems
    return [(p.code, p.location.line if p.location else 0) for p in problems]


def test_plan_problems(root: Path) -> None:
    assert plan_codes(root, "  THEN fail for x\n    ONCE {input.a}\n", a=1) == [("P047", 3)]
    assert plan_codes(root, "  THEN fail for x\n    AS [f]\n    ONCE {f.y}\n") == [("D001", 2)]
    assert plan_codes(root, "  THEN fail for x\n    AS [f]\n    ONCE {input.a}\n") == [("P012", 2)]
    # The result cache may repeat a line, so a bare ONCE refuses it.
    assert plan_codes(root, "  THEN note x\n    ONCE\n") == [("P032", 2)]
    assert plan_codes(root, "  THEN note x\n    AS [n]\n    ONCE {input.a}\n", a=1) == []


def test_a_secret_is_no_value(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOKEN", "hidden")
    (root / "config").mkdir()
    (root / "config/schema.py").write_text(
        "from skein import Settings, setting\n\n\nclass Config(Settings):\n"
        '    token: str = setting(secret=True, env="TOKEN", doc="A token.")\n'
    )
    run = Skein(root).run(write(root, "  THEN mail a to b\n    AS [m]\n    ONCE {config.token}\n"))
    assert run.status != "passed" and records(root) == []
    assert "hidden" not in run.explain()


def test_a_plan_without_once_is_as_before(root: Path) -> None:
    plan = Skein(root).plan(write(root, "  THEN fail for x\n")).plan
    assert plan is not None and '"once"' not in json.dumps(to_json(plan))
