"""The example of `OTHERWISE` in docs/20, with the step that docs/05 shows for it, is run here."""

import re
from pathlib import Path
from typing import Any

import pytest

from skein import Skein

DOCS = Path(__file__).resolve().parents[2] / "docs"
STEPS = '''
from pathlib import Path

from skein import Result, given, then, when
from skein.sdk import DriverError


@given("the ticket {label} is read", outputs={"text": str, "label": str, "email": str})
def ticket(ctx, label):
    """A ticket."""
    return Result(0, outputs={"text": f"help with {label}", "label": label, "email": "a@b.c"})


@when("the model answers the ticket {text}", outputs={"text": str, "sure": bool})
def answers(ctx, text):
    """Answer a password question only."""
    if "password" not in text:
        raise DriverError("no answer came", kind="timeout", retryable=False)
    return Result(0, outputs={"text": "Press reset.", "sure": True})


@then("the mail {text} is sent to {email}")
def mail(ctx, text, email):
    """Note the mail."""
    Path("done.txt").write_text(f"mail {email}: {text}")


@then("a person takes over")
def person(ctx):
    """Note it."""
    Path("done.txt").write_text("a person")
'''


def example(page: str, heading: str, language: str) -> str:
    """The first block of a language under a heading of a page."""
    part = (DOCS / page).read_text().split(f"\n{heading}\n", 1)[1]
    found = re.search(rf"```{language}\n(.*?)```", part, re.DOTALL)
    assert found is not None
    return found.group(1)


@pytest.mark.parametrize(
    ("label", "done", "reason"),
    [
        ("password", "mail a@b.c: Press reset.", None),
        ("login", "a person", "timeout"),
    ],
)
def test_the_example_does_what_the_page_says(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, label: str, done: str, reason: str | None
) -> None:
    monkeypatch.chdir(tmp_path)
    for folder in ("flows", "steps"):
        (tmp_path / folder).mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/support.py").write_text(STEPS)
    answer = example("05-steps.md", "## A step for `OTHERWISE`", "python")
    (tmp_path / "steps/answers.py").write_text(answer)
    (tmp_path / "flows/support.skein").write_text(
        "FLOW: Support\n  RUN [Help]\n\n  SCENARIO: Help\n"
        "    GIVEN the ticket {input.label} is read\n      AS [ticket]\n"
        + example("20-language.md", "### `OTHERWISE`: what is done instead", "skein")
        + "\n  SCENARIO: Escalate\n    THEN a person takes over\n"
    )
    run: Any = Skein(tmp_path).run("flows/support.skein", {"label": label})
    assert run.status == "passed", run.explain()
    assert (tmp_path / "done.txt").read_text() == done
    assert [entry["reason"] for entry in run.settled] == ([reason] if reason else [])
