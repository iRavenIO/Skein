"""`skein once`: the records of a project (docs/11)."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.look.screen import set_color
from skein.storage.once import OnceRecord, key_hash
from skein.storage.once_remote import RemoteOnce
from skein.testing.stores import MemoryRoot
from tests.support.v021 import write
from tests.unit.look.support import plain

STEPS = '''from pathlib import Path

from skein import Result, then


@then("mail {subject} to {to}", once="{to} {subject}", outputs={"n": int})
def mail(ctx, subject, to):
    """Count the mails."""
    with Path("sent.txt").open("a") as stream:
        stream.write(to + "\\n")
    return Result(0, outputs={"n": len(Path("sent.txt").read_text().splitlines())})


@then("read {data:file}", once="{data}")
def read(ctx, data):
    """Count the reads."""
    with Path("sent.txt").open("a") as stream:
        stream.write("read\\n")
'''
FLOW = "  THEN mail hello to {input.who}\n    AS [sent]\n    ONCE\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for folder in ("steps", "flows"):
        (tmp_path / folder).mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text('[project]\nname = "shop"\n')
    monkeypatch.chdir(tmp_path)
    return tmp_path


def sent(root: Path) -> list[str]:
    path = root / "sent.txt"
    return path.read_text().split() if path.exists() else []


def test_a_bare_once_uses_the_key_of_the_step(root: Path) -> None:
    path = write(root, FLOW)
    for who in ("ann", "ann", "bob"):
        run = Skein(root).run(path, {"who": who})
        assert run.status == "passed", run.explain()
    assert sent(root) == ["ann", "bob"]
    found = Skein(root).once_records()
    assert [record["key"] for record in found] == [
        ["shop", "Test", "sent", "ann hello"],
        ["shop", "Test", "sent", "bob hello"],
    ]
    assert found[0]["state"] == "done" and len(found[0]["hash"]) == 64


def test_a_file_as_the_key_counts_by_its_content(root: Path) -> None:
    for name, text in (("a", "x"), ("b", "x"), ("c", "y")):
        (root / name).write_text(text)
        run = Skein(root).run(write(root, f"  THEN read {name}\n    AS [r]\n    ONCE\n"))
        assert run.status == "passed", run.explain()
    assert sent(root) == ["read", "read"]


def test_the_key_of_a_step_with_the_fields_of_a_row(root: Path) -> None:
    """Only the worker reads the row, so it makes the text of the key."""
    flow = """  RUN [Mail all]

  SCENARIO OUTLINE: Mail all
    THEN mail {row.subject} to {row.who}
      AS [sent]
      ONCE
    PER [row] IN {input.rows}
"""
    (root / "a.csv").write_text("who,subject\nann,hello\nbob,hello\n")
    path = write(root, flow)
    for _ in range(2):
        run = Skein(root).run(path, {"rows": "a.csv"})
        assert run.status == "passed", run.explain()
    assert sent(root) == ["ann", "bob"]
    assert [r["key"][3] for r in Skein(root).once_records()] == ["ann hello", "bob hello"]


def test_a_secret_in_the_key_is_refused(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOKEN", "hidden")
    (root / "config").mkdir()
    (root / "config/schema.py").write_text(
        "from skein import Settings, setting\n\n\nclass Config(Settings):\n"
        '    token: str = setting(secret=True, env="TOKEN", doc="A token.")\n'
    )
    path = write(root, "  THEN mail hello to {config.token}\n    AS [sent]\n    ONCE\n")
    run = Skein(root).run(path)
    assert run.status in ("failed", "invalid") and "hidden" not in run.explain()
    assert Skein(root).once_records() == []


def test_it_needs_a_name(root: Path) -> None:
    path = write(root, FLOW.replace("    AS [sent]\n", ""))
    assert [p.code for p in Skein(root).plan(path, {"who": "ann"}).problems] == ["P047"]


def test_list(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["once", "list"]) == 0
    assert capsys.readouterr().out == ""
    run = Skein(root).run(write(root, FLOW), {"who": "ann"})
    capsys.readouterr()
    assert main(["once", "list"]) == 0
    (line,) = capsys.readouterr().out.splitlines()
    (record,) = Skein(root).once_records("Test")
    assert line == (
        f"{record['hash'][:12]} | shop / Test / sent / ann hello | done | {run.id} | {record['at']}"
    )
    assert main(["once", "list", "--flow", "Test", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == [record]
    assert main(["once", "list", "--flow", "Other"]) == 0
    assert capsys.readouterr().out == "" and Skein(root).once_records("Other") == []


@pytest.mark.parametrize("by", ["hash", "value", "name", "key"])
def test_forget(root: Path, capsys: pytest.CaptureFixture[str], by: str) -> None:
    path = write(root, FLOW)
    Skein(root).run(path, {"who": "ann"})
    (record,) = Skein(root).once_records()
    which = {
        "hash": record["hash"][:12],
        "value": "ann hello",
        "name": "sent",
        "key": "shop / Test / sent / ann hello",
    }[by]
    capsys.readouterr()
    assert main(["once", "forget", which]) == 0
    out = capsys.readouterr().out
    assert "would remove " + record["hash"][:12] in out and "--yes" in out
    assert len(Skein(root).once_records()) == 1
    assert main(["once", "forget", which, "--yes"]) == 0
    assert capsys.readouterr().out.startswith("removed " + record["hash"][:12])
    assert Skein(root).once_records() == []
    Skein(root).run(path, {"who": "ann"})
    assert sent(root) == ["ann", "ann"]


def test_forget_what_is_not_there(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    Skein(root).run(write(root, FLOW), {"who": "ann"})
    for which in ("bob", "ann", "a"):  # a part of a value is not a part of the key
        assert main(["once", "forget", which, "--yes"]) == 2
    assert "no record of ONCE" in capsys.readouterr().err
    assert len(Skein(root).once_records()) == 1


@pytest.fixture
def two(root: Path) -> list[str]:
    """The hashes of a lost answer of this project, and of one of another in the same store."""
    place, found = Skein(root).once_records_place(), []
    for project in ("shop", "office"):
        key = (project, "Test", "sent", "ann")
        one = OnceRecord(key, "started", "run-1", 1, job="run-1/1/run/1", hash=key_hash(key))
        assert place.start(one) is None and place.lose(one)
        found.append(one.hash)
    return found


@pytest.mark.parametrize("shared", [False, True], ids=["folder", "remote"])
@pytest.mark.parametrize("action", ["done", "forget"])
def test_a_key_part_names_the_records_of_this_project(
    root: Path,
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    action: str,
    shared: bool,
) -> None:
    if shared:
        remote = RemoteOnce(MemoryRoot("memory://projects"))
        monkeypatch.setattr(Skein, "once_records_place", lambda self: remote)
    mine, other = request.getfixturevalue("two")
    change = getattr(Skein(root), f"{action}_once")
    for text in ("sent", "ann", "Test"):
        assert [one["hash"] for one in change(text, dry_run=True)] == [mine]
    assert change("office", dry_run=True) == []
    for which in (other[:12], "office / Test / sent / ann"):
        assert [one["hash"] for one in change(which, dry_run=True)] == [other]

    assert main(["once", action, "sent", "--yes"]) == 0
    said = capsys.readouterr()
    assert mine[:12] in said.out and other[:12] not in said.out
    assert "1 record of another project is left as it is" in said.err
    states = {one["hash"]: one.get("lost", False) for one in Skein(root).once_records()}
    assert states[other] is True and states.get(mine, False) is False

    assert main(["once", action, other[:12], "--yes"]) == 0
    assert "another project" not in capsys.readouterr().err


# -- a lost answer: `--lost` and `done` ----------------------------------------------------------

LOSE = '''

from skein.sdk import DriverError


class Post(Driver):
    """Sends."""

    @capability()
    def send(self, to: str) -> str:
        """Send it, and get no answer."""
        with Path("sent.txt").open("a") as stream:
            stream.write(to + "\\n")
        raise DriverError("no answer", kind="timeout")
'''
LOSING = '''from skein import Result, then


@then("the news go to {to}", drivers={"post": ["send"]}, outputs={"id": str})
def news(ctx, to):
    """Send them."""
    return Result(0, outputs={"id": ctx.drivers.post.send(to)})
'''


@pytest.fixture
def lost(root: Path) -> Path:
    """A flow whose run lost its answer, beside a thing that is done."""
    (root / "post.py").write_text(
        "from pathlib import Path\n\nfrom skein import Driver, capability\n" + LOSE
    )
    (root / "steps/losing.py").write_text(LOSING)
    with (root / "skein.toml").open("a") as stream:
        stream.write('[drivers.post]\nuse = "post:Post"\n')
    path = write(
        root, FLOW + "  THEN the news go to {input.who}\n    AS [news]\n    ONCE {input.who}\n"
    )
    assert Skein(root).run(path, {"who": "ann"}).status == "failed"
    return path


def test_lost(root: Path, lost: Path, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    assert main(["once", "list"]) == 0
    states = [line.split(" | ")[1:3] for line in capsys.readouterr().out.splitlines()]
    assert states == [
        ["shop / Test / sent / ann hello", "done"],
        ["shop / Test / news / ann", "lost"],
    ]
    assert main(["once", "list", "--lost", "--json"]) == 0
    (record,) = json.loads(capsys.readouterr().out)
    assert (record["key"][2], record["state"], record["lost"]) == ("news", "started", True)
    assert main(["once", "list", "--lost", "--flow", "Other"]) == 0
    assert capsys.readouterr().out == ""


def test_done(root: Path, lost: Path, capsys: pytest.CaptureFixture[str]) -> None:
    capsys.readouterr()
    assert main(["once", "done", "news"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("would set to done ") and "nothing is changed; add --yes" in out
    assert Skein(root).once_records()[1]["lost"] is True
    assert main(["once", "done", "news", "--yes"]) == 0
    assert capsys.readouterr().out.startswith("set to done ")
    record = Skein(root).once_records()[1]
    assert (record["state"], record["outputs"], "lost" in record) == ("done", {}, False)
    again = Skein(root).run(lost, {"who": "ann"})
    assert again.status == "passed", again.explain()
    assert sent(root) == ["ann", "ann"]  # one mail, one time the news


def test_done_leaves_what_is_done(
    root: Path, lost: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The name of the flow names both records; the outputs of the first one stay."""
    before = Skein(root).once_records()[0]
    assert len(Skein(root).done_once("Test")) == 1
    assert Skein(root).once_records()[0] == before
    capsys.readouterr()
    assert main(["once", "done", "Test", "--yes"]) == 0
    assert "nothing is changed" in capsys.readouterr().out
    assert main(["once", "done", "bob", "--yes"]) == 2
    assert "no record of ONCE" in capsys.readouterr().err


def test_a_call_that_is_said_to_be_done(root: Path) -> None:
    flow = (
        "  RUN [Send]\n    AS [got]\n  SCENARIO: Send\n    ONCE {input.who}\n"
        "    THEN mail hello to {input.who}\n      AS [sent]\n    RETURN {sent.n} AS [n]\n"
    )
    path = write(root, flow)
    assert Skein(root).run(path, {"who": "ann"}).status == "passed"
    (file,) = (root / ".runs/once").glob("*.json")
    file.write_text(json.dumps({**json.loads(file.read_text()), "state": "started"}))
    assert Skein(root).run(path, {"who": "ann"}).status == "failed"
    assert [record["state"] for record in Skein(root).done_once("Send")] == ["done"]
    run = Skein(root).run(path, {"who": "ann"})
    assert run.status == "passed" and sent(root) == ["ann"], run.explain()


@pytest.mark.parametrize(
    ("arguments", "said"),
    [
        (["list"], "lost "),
        (["done", "news"], "Nothing is changed.\nset it to done with: skein once done "),
        (["done", "news", "--yes"], "done "),
    ],
)
def test_what_a_person_sees(
    root: Path, lost: Path, capsys: pytest.CaptureFixture[str], arguments: list[str], said: str
) -> None:
    capsys.readouterr()
    try:
        assert main(["once", *arguments, "--color", "always"]) == 0
    finally:
        set_color()  # the choice holds for the process, so for the next test too
    assert said in plain(capsys.readouterr().out)
