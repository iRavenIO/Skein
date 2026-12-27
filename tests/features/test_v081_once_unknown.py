"""`ONCE` after a failure whose outcome is not known (R13, docs/20 · `ONCE`): the record stays,
so no later run does the thing a second time."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.testing import fake
from tests.features.test_v070_once import lines, records
from tests.support.v021 import write

MAILS = '''from pathlib import Path

from skein import Driver, capability
from skein.sdk import DriverError

ERRORS = {
    "lost": DriverError("no answer after the text", kind="unavailable"),
    "late": DriverError("no answer in time", kind="timeout"),
    "sent": DriverError("cut off", kind="timeout", data={"sent": True}),
    "unsent": DriverError("no connection", kind="unavailable", data={"sent": False}),
    "limit": DriverError("too many", kind="rate_limit", retryable=False),
    "refused": DriverError("bad address", kind="invalid_request"),
    "bug": ValueError("a bug"),
}


class Mail(Driver):
    """Sends messages."""

    def _call(self, text):
        with Path("sent.txt").open("a") as stream:
            stream.write(text + "\\n")
        if text in ERRORS:
            raise ERRORS[text]
        return "id-" + text

    @capability()
    def send(self, text: str) -> str:
        """Send a message."""
        return self._call(text)

    @capability(read_only=True)
    def look(self, text: str) -> str:
        """Read the message."""
        return self._call(text)

    @capability(idempotent=True)
    def put(self, text: str) -> str:
        """Set the one message."""
        return self._call(text)
'''
STEPS = '''from skein import Result, then
from skein.sdk import DriverError


@then("mail {text}", drivers={"mail": ["send"]}, outputs={"id": str}, dry_outputs={"id": "dry"})
def mail(ctx, text):
    """Send a message."""
    return Result(0, outputs={"id": ctx.drivers.mail.send(text)})


@then("put {text}", drivers={"mail": ["put"]}, outputs={"id": str}, dry_outputs={"id": "dry"})
def put(ctx, text):
    """Set the one message."""
    return Result(0, outputs={"id": ctx.drivers.mail.put(text)})


@then("try {text} and {after}", drivers={"mail": ["send"]})
def attempt(ctx, text, after):
    """Send a message, then fail in a way of its own."""
    try:
        ctx.drivers.mail.send(text)
    except DriverError:
        pass
    if after == "send again":
        ctx.drivers.mail.send("fine")
    if after == "raise":
        raise DriverError("raised by the step", kind="timeout")
    return Result.fail("the step gives up")


@then("look {first}, send {text} and look {last}", drivers={"mail": ["look", "send"]})
def careful(ctx, first, text, last):
    """Look, send a message, and look again."""
    ctx.drivers.mail.look(first)
    ctx.drivers.mail.send(text)
    ctx.drivers.mail.look(last)
'''


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for folder in ("steps", "flows"):
        (tmp_path / folder).mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "mails.py").write_text(MAILS)
    (tmp_path / "skein.toml").write_text(
        '[project]\nname = "shop"\n[drivers.mail]\nuse = "mails:Mail"\n'
    )
    monkeypatch.chdir(tmp_path)
    return tmp_path


LINE = """  THEN {step}
    AS [sent]
    ONCE for the customer {{input.who}}
"""


@pytest.mark.parametrize("text", ["lost", "late", "sent"])
def test_an_unknown_outcome_keeps_the_record(
    root: Path, text: str, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(root, LINE.format(step=f"mail {text}"))
    first = Skein(root).run(path, {"who": "ann"})
    assert first.status == "failed" and "interrupted" in first.explain()
    (record,) = records(root)
    assert (record["state"], record["run"]) == ("started", first.id)
    second = Skein(root).run(path, {"who": "ann"})
    assert second.status == "failed" and "interrupted" in second.explain()
    assert lines(root, "sent.txt") == [text]
    # The operator looked: it did not happen, so it may be done again.
    capsys.readouterr()
    assert main(["once", "forget", "ann", "--yes"]) == 0
    assert Skein(root).run(path, {"who": "ann"}).status == "failed"
    assert lines(root, "sent.txt") == [text, text]


def test_the_failure_says_what_happened_and_what_to_do(root: Path) -> None:
    said = Skein(root).run(write(root, LINE.format(step="mail lost")), {"who": "ann"}).explain()
    assert "no answer after the text" in said and "unavailable" in said
    assert "skein once forget" in said


@pytest.mark.parametrize("text", ["unsent", "limit", "refused", "bug"])
def test_a_known_failure_removes_the_record(root: Path, text: str) -> None:
    path = write(root, LINE.format(step=f"mail {text}"))
    for _ in range(2):
        run = Skein(root).run(path, {"who": "ann"})
        assert run.status == "failed" and "interrupted" not in run.explain()
    assert lines(root, "sent.txt") == [text, text] and records(root) == []


def test_a_safe_step_removes_the_record(root: Path) -> None:
    """Its calls may be repeated, so nothing is lost by doing them again."""
    path = write(root, LINE.format(step="put lost") + "    RETRY 2 TIMES EVERY 1 ms\n")
    run = Skein(root).run(path, {"who": "ann"})
    assert run.status == "failed" and "interrupted" not in run.explain()
    assert set(lines(root, "sent.txt")) == {"lost"} and records(root) == []
    assert len(lines(root, "sent.txt")) > 1


@pytest.mark.parametrize(
    ("step", "kept"),
    [
        ("try lost and stop", True),  # the step caught the error, and failed
        ("try lost and send again", False),  # its last call passed
        ("try fine and raise", False),  # no call failed: the error is the step's own
    ],
)
def test_the_last_call_decides(root: Path, step: str, kept: bool) -> None:
    run = Skein(root).run(write(root, LINE.format(step=step)), {"who": "ann"})
    assert run.status == "failed" and ("interrupted" in run.explain()) == kept
    assert [r["state"] for r in records(root)] == (["started"] if kept else [])


def one_try(root: Path) -> None:
    """The core does not repeat a read here, so each call is one line of `sent.txt`."""
    (root / "config/drivers").mkdir(parents=True)
    (root / "config/drivers/mail.yaml").write_text("call_retries: 1\n")


@pytest.mark.parametrize(("text", "kind"), [("lost", "unavailable"), ("late", "timeout")])
def test_a_read_without_an_answer_changed_nothing(root: Path, text: str, kind: str) -> None:
    """Every call of the attempt only read (R16): the record goes, and the kind stays."""
    one_try(root)
    path = write(root, LINE.format(step="look {input.first}, send hello and look fine"))
    first = Skein(root).run(path, {"who": "ann", "first": text})
    assert first.status == "failed" and kind in first.explain()
    assert "interrupted" not in first.explain() and records(root) == []
    second = Skein(root).run(path, {"who": "ann", "first": "fine"})
    assert second.status == "passed", second.explain()
    assert lines(root, "sent.txt") == [text, "fine", "hello", "fine"]


def test_a_read_without_an_answer_after_a_message(root: Path) -> None:
    """The message went out, so the record stays, as before R16."""
    one_try(root)
    path = write(root, LINE.format(step="look fine, send hello and look lost"))
    for _ in range(2):
        run = Skein(root).run(path, {"who": "ann"})
        assert run.status == "failed" and "interrupted" in run.explain()
    assert lines(root, "sent.txt") == ["fine", "hello", "lost"]
    assert [r["state"] for r in records(root)] == ["started"]


def test_a_route_for_the_failure_is_taken(root: Path) -> None:
    flow = LINE.format(step="mail lost") + (
        "    ON the mail has [failed]\n      GO [Look]\n\n  SCENARIO: Look\n    THEN mail fine\n"
    )
    Skein(root).run(write(root, flow), {"who": "ann"})
    assert lines(root, "sent.txt") == ["lost", "fine"]


def test_without_a_record_nothing_changes(root: Path) -> None:
    run = Skein(root).run(write(root, "  THEN mail lost\n    ONCE and never again\n"))
    assert run.status == "failed" and "interrupted" not in run.explain()


def test_a_line_inside_a_call_that_is_done_once(root: Path) -> None:
    """The record of the call goes, that of the line stays: the next run does the call again,
    and stops at the line."""
    flow = (
        "  RUN [Handle]\n\n  SCENARIO: Handle\n    ONCE {input.who}\n"
        "    THEN mail lost\n      AS [sent]\n      ONCE {input.who}\n"
    )
    path = write(root, flow)
    for _ in range(2):
        assert Skein(root).run(path, {"who": "ann"}).status == "failed"
        assert [(r["key"][2], r["state"]) for r in records(root)] == [("sent", "started")]
    assert lines(root, "sent.txt") == ["lost"]


def test_the_example_of_the_request(root: Path) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("mails_of_the_request", root / "mails.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    server = fake(module.Mail, answers={"send": {"$raise": "no answer after the text was sent"}})
    path = write(root, LINE.format(step="mail Hi"))
    first, second = (
        Skein(root).run(path, {"who": "ann"}, executor="inline", driver_objects={"mail": server})
        for _ in range(2)
    )
    assert len(server.calls) == 1
    assert "interrupted" in first.explain() and "interrupted" in second.explain()
