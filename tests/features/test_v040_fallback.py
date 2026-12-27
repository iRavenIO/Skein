"""A step answers with a safe value instead of failing: `Result.fallback`."""

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.api import Run
from skein.cli import main

STEPS = '''from skein import Result, Retry, Then, Wait, then

LABEL = {"label": "in:bug,question,needs_human"}


@then("classify {text}", outputs=LABEL, cache=True, codes={7: "odd"})
def classify(ctx, text):
    """Classify."""
    if text == "refuse":
        return Result.fallback({"label": "needs_human"}, "model refused")
    if text == "broken":
        return Result.fallback({"label": "whatever"}, "model refused")
    return Result(0, outputs={"label": "bug"})


class Fragile(Then):
    """Fail; the hook answers."""

    pattern = "try {text}"
    outputs = LABEL
    retry = Retry(attempts=3, delay="10ms")

    def run(self, ctx, text):
        raise RuntimeError("no")

    def on_failure(self, ctx, error, text):
        if text == "quiet":
            return None
        label = "whatever" if text == "broken" else "needs_human"
        return Result.fallback({"label": label}, f"after {error['attempt']} tries")


class Slow(Wait):
    """A check that fails; the hook answers."""

    pattern = "for {text}"
    outputs = LABEL
    timeout = "1min"
    poll = "10ms"

    def check(self, ctx, text):
        return Result.fail("no")

    def on_failure(self, ctx, error):
        return Result.fallback({"label": "needs_human"}, "no answer")


@then("note {label}", outputs={"seen": str})
def note(ctx, label):
    """Note."""
    return Result(0, outputs={"seen": label})
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    return tmp_path


def run(root: Path, line: str, after: str = "") -> Run:
    text = f"FLOW: F\n  {line}\n    AS [x]\n{after}  THEN note {{x.label}}\n    AS [n]\n"
    (root / "f.skein").write_text(text)
    return Skein(root).run("f.skein")


def metrics(run: Run) -> dict[str, float]:
    assert run.dir is not None
    found: dict[str, float] = json.loads((run.dir / "run.json").read_text())["metrics"]
    return found


def test_row_83_the_line_goes_on_with_the_safe_value(root: Path) -> None:
    for _ in range(2):  # never cached
        result = run(root, "THEN classify refuse")
        assert result.status == "passed", result.explain()
        assert result.outputs("n") == {"seen": "needs_human"}
        assert metrics(result) == {"fallbacks": 1}


@pytest.mark.parametrize("line", ["THEN try it", "WAIT for it"])
def test_a_failed_line_takes_the_fallback_of_its_hook(root: Path, line: str) -> None:
    result = run(root, line)
    assert result.status == "passed", result.explain()
    assert result.outputs("n") == {"seen": "needs_human"}
    assert metrics(result)["fallbacks"] == 1


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("THEN classify broken", "label"),
        ("THEN try broken", "no"),
        ("THEN try quiet", "no"),
    ],
)
def test_a_line_without_a_valid_fallback_fails(root: Path, line: str, message: str) -> None:
    result = run(root, line)
    assert result.status == "failed" and result.failure is not None
    assert message in result.failure.message
    assert "fallbacks" not in metrics(result)


@pytest.mark.parametrize(("text", "path"), [("refuse", ["Main", "Human"]), ("fine", ["Main"])])
def test_on_fallback_routes(root: Path, text: str, path: list[str]) -> None:
    (root / "f.skein").write_text(
        f"FLOW: F\n  SCENARIO: Main\n    THEN classify {text}\n      AS [x]\n"
        "      ON [fallback]\n        GO to [Human]\n\n"
        "  SCENARIO: Human\n    THEN note a\n"
    )
    result = Skein(root).run("f.skein")
    assert result.status == "passed", result.explain()
    assert result.path == tuple(path)


def test_a_code_named_fallback_keeps_its_meaning(root: Path) -> None:
    steps = root / "steps/s.py"
    steps.write_text(steps.read_text().replace('7: "odd"', '7: "fallback"'))
    (root / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: Main\n    THEN classify refuse\n"
        "      ON [fallback]\n        GO to [Human]\n\n"
        "  SCENARIO: Human\n    THEN note a\n"
    )
    assert Skein(root).run("f.skein").path == ("Main",)


def test_show_marks_the_line(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(root)
    for line, reason in (
        ("THEN classify refuse", "model refused"),
        ("THEN try it", "after 3 tries"),
    ):
        run_id = run(root, line).id
        assert run_id is not None
        assert main(["show", run_id]) == 0
        assert f"fallback ({reason})" in capsys.readouterr().out
        assert main(["show", run_id, "--json"]) == 0
        first = json.loads(capsys.readouterr().out)["executions"][0]
        assert (first["status"], first["fallback"]) == ("fallback", reason)
