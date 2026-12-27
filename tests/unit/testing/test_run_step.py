"""run_step: one step without a flow, also with a failure that is made up (docs/12)."""

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest

from skein import (
    Driver,
    File,
    Otherwise,
    Result,
    Skip,
    capability,
    otherwise,
    then,
    wait,
)
from skein.sdk import DriverError
from skein.testing import fake, run_step


class Box(Driver):
    """A box."""

    @capability()
    def put(self, what: str) -> str:
        """Put a thing into it."""
        raise NotImplementedError


class BrokenBox(Box):
    def put(self, what: str) -> str:
        raise DriverError("the box is shut", kind="unavailable", retryable=True)


@otherwise("the standard answer for {label} is taken", outputs={"text": str, "sure": bool})
def standard_answer(ctx: Any, label: str) -> Result | Skip:
    """Take a fixed answer."""
    if label == "none":
        return Skip(f"nothing for {label} after {ctx.failure.attempts}")
    ctx.metrics.add("fixed", 1)
    text = f"{ctx.failure.step}: {ctx.failure.reason} {ctx.failure.message}"
    return Result(0, outputs={"text": text, "sure": ctx.failure.unknown})


@then("{what} is put away", drivers={"box": ["put"]}, outputs={"text": str}, env=["PLACE"])
def put_away(ctx: Any, what: str, table: Any = None) -> Result:
    """Put a thing into the box."""
    place = ctx.env.get("PLACE", "nowhere")
    known = "no failure" if ctx.failure is None else ctx.failure.reason
    return Result(0, outputs={"text": f"{ctx.drivers.box.put(what)} {place} {known} {table}"})


FAILURE = {
    "step": "answer",
    "reason": "timeout",
    "message": "too slow",
    "unknown": True,
    "attempts": 3,
}


def test_the_step_sees_the_made_up_failure() -> None:
    result = run_step(standard_answer, {"label": "login"}, failure=FAILURE)
    assert result.code == 0 and not result.skipped
    assert result.outputs == {"text": "answer: timeout too slow", "sure": True}
    assert result.metrics == {"fixed": 1}


def test_a_skip_is_a_skipped_result_with_the_reason() -> None:
    result = run_step(standard_answer, {"label": "none"}, failure=FAILURE)
    assert (result.code, result.skipped, result.outputs) == (0, True, {})
    assert result.message == "nothing for none after 3"


def test_a_step_for_otherwise_always_has_a_failure() -> None:
    result = run_step(standard_answer, {"label": "login"})
    assert result.outputs["text"] == "line: failed "
    result = run_step(standard_answer, {"label": "login"}, failure={"message": "no"})
    assert result.outputs["text"] == "line: failed no"


def test_a_task_step_with_and_without_a_failure() -> None:
    box = fake(Box, answers={"put": "done"})
    given = {"what": "a cup"}
    assert run_step(put_away, given, {"box": box}).outputs["text"] == (
        "done nowhere no failure None"
    )
    result = run_step(
        put_away,
        {**given, "table": [1]},
        {"box": box},
        failure={"reason": "failed"},
        environ={"PLACE": "here"},
    )
    assert result.outputs["text"] == "done here failed [1]"


def test_what_goes_wrong_is_a_result_as_in_a_run() -> None:
    result = run_step(put_away, {"what": "a cup"}, {"box": BrokenBox()})
    assert (result.code, result.reason, result.message) == (1, "unavailable", "the box is shut")


def test_the_result_is_checked_as_in_a_run() -> None:
    @otherwise("a wrong answer", outputs={"text": str})
    def wrong(ctx: Any) -> Result:
        """Give a number."""
        return Result(0, outputs={"text": 1})

    result = run_step(wrong)
    assert result.code == 1 and "text must have type str" in (result.message or "")


def test_a_class_a_file_and_a_duration(tmp_path: Path) -> None:
    class Late(Otherwise):
        """Write how long."""

        pattern = "wait {how:duration} for {file:file}"
        outputs = {"file": File}

        def run(self, ctx: Any, how: timedelta, file: File) -> Result:
            made = ctx.workdir / "made.txt"
            made.write_text(f"{how.total_seconds()} {file.path.read_text()}")
            return Result(0, outputs={"file": File(made)})

    (tmp_path / "in.txt").write_text("in")
    source = File(tmp_path / "in.txt")
    for how in ("2 min", timedelta(minutes=2), 120):
        made = run_step(Late, {"how": how, "file": source}, root=tmp_path).outputs["file"]
        assert isinstance(made, File) and made.path.read_text() == "120.0 in"
    assert [file.name for file in tmp_path.iterdir()] == ["in.txt"]


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"params": {}}, "needs a value for what"),
        ({"params": {"what": "a", "why": "b"}}, "has no parameter why"),
        ({"drivers": {}}, "needs a driver object for box"),
        ({"drivers": {"box": Box, "bin": Box}}, "declares no driver bin"),
        ({"failure": {"cause": "x"}}, "a failure has no field cause"),
    ],
)
def test_a_wrong_call_is_an_error_of_the_test(options: dict[str, Any], message: str) -> None:
    given = {"params": {"what": "a cup"}, "drivers": {"box": fake(Box, answers={})}, **options}
    with pytest.raises(ValueError, match=message):
        run_step(put_away, **given)


def test_only_a_step_that_does_something_once() -> None:
    @wait("until it is there")
    def there(ctx: Any) -> bool:
        """Look."""
        return True

    with pytest.raises(ValueError, match="GIVEN, WHEN, THEN or OTHERWISE"):
        run_step(there)
