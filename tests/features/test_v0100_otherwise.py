"""`OTHERWISE` under a line: what is done instead when the line has failed (Stage 21)."""

import json
from pathlib import Path
from typing import Any

import pytest

from tests.support.otherwise import LINES, calls, flow, otherwise_project
from tests.support.v021 import journal, skein, write


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return otherwise_project(tmp_path)


def run(root: Path, body: str, **options: Any) -> Any:
    return skein(root).run(write(root, body), **options)


def line_of(kind: str) -> str:
    return LINES[kind][0]


every_line = pytest.mark.parametrize("kind", list(LINES))


@every_line
def test_it_passes_and_the_flow_goes_on(root: Path, kind: str) -> None:
    done = run(root, flow(line_of(kind), "help is taken instead"))
    assert done.status == "passed" and done.exit_status == 0, done.explain()
    assert done.outputs("answer") == {"text": "help", "sure": False}
    assert calls(root)[-2:] == ["instead help", "told help"]
    assert done.failure is None


@every_line
def test_it_skips_and_the_flow_goes_on(root: Path, kind: str) -> None:
    done = run(root, flow(line_of(kind), "nothing is taken instead"))
    assert done.status == "passed", done.explain()
    assert done.outputs("answer") == {}
    assert calls(root)[-1] == "told None"


@every_line
@pytest.mark.parametrize("how", ["bad", "raises", "odd"])
def test_it_fails_and_the_line_fails_with_its_own_failure(root: Path, kind: str, how: str) -> None:
    body = flow(line_of(kind), f"{how} is taken instead\n      RETRY 1 TIMES EVERY 10 ms")
    done = run(root, body)
    _, reason, message = LINES[kind]
    assert done.status == "failed" and done.exit_status == 1
    assert (done.failure.reason, done.failure.message) == (reason, message)
    assert done.failure.step == "answer"
    assert calls(root)[-1] == f"instead {how}"


@every_line
def test_the_step_knows_the_failure(root: Path, kind: str) -> None:
    done = run(root, flow(line_of(kind), "{failure.step} {failure.reason} is taken instead"))
    _, reason, message = LINES[kind]
    assert done.outputs("answer")["text"] == f"answer {reason}"
    said = json.loads((root / "failure.json").read_text())
    assert said["step"] == "answer" and said["reason"] == reason
    assert said["message"] == message
    assert said["unknown"] is False and said["attempts"] >= 1


def test_it_runs_after_the_last_attempt(root: Path) -> None:
    retry = "      RETRY 2 TIMES EVERY 10 ms\n"
    body = (
        "  WHEN the model answers raises\n    AS [answer]\n    RETRY 3 TIMES EVERY 10 ms\n"
        f"    OTHERWISE raises is taken instead\n{retry}"
    )
    done = run(root, body)
    assert calls(root) == ["line raises"] * 3 + ["instead raises"] * 2
    assert json.loads((root / "failure.json").read_text())["attempts"] == 3
    assert done.failure.message == "no model"


def test_it_does_not_run_when_the_line_passes(root: Path) -> None:
    done = run(root, flow("WHEN the model answers well", "help is taken instead"))
    assert done.outputs("answer") == {"text": "well", "sure": True}
    assert calls(root) == ["line well", "told well"]
    assert not [r for r in journal(done) if r["type"].startswith("otherwise")]


def test_a_code_that_the_step_names_is_no_failure(root: Path) -> None:
    done = run(root, flow("WHEN the model answers refused", "help is taken instead"))
    assert calls(root) == ["line refused", "told refused"] and done.status == "passed"


def test_the_metrics_of_both_count(root: Path) -> None:
    done = run(root, flow("WHEN the model answers bad", "help is taken instead"))
    metrics = json.loads((done.dir / "run.json").read_text())["metrics"]
    assert metrics["asked"] == 1 and metrics["instead"] == 1


# -- what comes after it ------------------------------------------------------------------

OTHER = "  SCENARIO: Other\n    THEN {} is told\n      AS [said]\n"


def test_its_outputs_choose_the_route(root: Path) -> None:
    more = "    ON [!sure]\n      GO to [Other]\n"
    body = flow("WHEN the model answers bad", "help is taken instead", more)
    done = run(root, body + OTHER.format("{answer.text}"))
    assert calls(root) == ["line bad", "instead help", "told help"]
    assert "Other" in done.path


def test_a_skipped_line_takes_no_route(root: Path) -> None:
    more = "    ON [0]\n      GO to [Other]\n"
    body = flow("WHEN the model answers bad", "nothing is taken instead", more)
    done = run(root, body + OTHER.format("other"))
    assert calls(root)[-1] == "told None" and done.status == "passed"


def test_on_failed_acts_only_when_it_did_not_help(root: Path) -> None:
    more = "    ON [failed]\n      GO to [Other]\n"
    rest = OTHER.format("{run.failure.message}")
    done = run(root, flow("WHEN the model answers bad", "help is taken instead", more) + rest)
    assert "Other" not in done.path
    done = run(root, flow("WHEN the model answers bad", "bad is taken instead", more) + rest)
    assert calls(root)[-1] == "told bad answer" and done.status == "passed"


def test_the_handler_gets_the_failure_of_the_line(root: Path) -> None:
    body = (
        "  BACKGROUND:\n    ON [failed]\n      GO to [Other]\n"
        + flow("WHEN the model answers bad", "bad is taken instead")
        + OTHER.format("{run.failure.message}")
    )
    done = run(root, body)
    assert calls(root)[-1] == "told bad answer" and done.status == "failed"


def test_it_helps_a_line_whose_route_is_used_up(root: Path) -> None:
    body = (
        "  RUN [Again]\n  SCENARIO: Again\n    WHEN the model answers well\n      AS [answer]\n"
        "      OTHERWISE help is taken instead\n"
        "      ON [sure]\n        GO back to [Again] AT MOST 1 TIMES\n"
        "    THEN {answer.text} is told\n"
    )
    done = run(root, body)
    assert done.status == "passed", done.explain()
    assert calls(root) == ["line well", "line well", "instead help", "told help"]


def test_a_value_that_is_missing_is_a_failure_too(root: Path) -> None:
    """The job of the line cannot be made: no attempt ran."""
    body = flow("WHEN the model answers {input.how.deep}", "help is taken instead")
    done = skein(root).run(write(root, body), {"how": {"other": 1}})
    assert done.status == "passed", done.explain()
    assert json.loads((root / "failure.json").read_text())["attempts"] == 0


# -- the other parts of the engine -----------------------------------------------------------


def watched(watcher: str, body: str) -> str:
    return f"  BACKGROUND:\n    WATCH {watcher}\n" + body


def events(root: Path) -> list[str]:
    """Sorted: the watchers do not wait for one another."""
    return sorted((root / "events.txt").read_text().splitlines())


def test_watchers_see_the_step_and_one_end_of_the_line(root: Path) -> None:
    body = "  WHEN the model answers bad\n    AS [answer]\n    OTHERWISE help is taken instead\n"
    assert run(root, watched("every step", body)).status == "passed"
    assert events(root) == [
        "step.after answer True",
        "step.after instead True",
        "step.before answer",
        "step.before instead",
        "step.failed answer failed",
    ]
    (root / "events.txt").unlink()
    body = body.replace("help", "bad")
    assert run(root, watched("every step", body)).status == "failed"
    assert events(root) == [
        "step.after answer False",
        "step.after instead False",
        "step.before answer",
        "step.before instead",
        "step.failed answer failed",
        "step.failed instead failed",
    ]


def test_a_gate_that_says_no_to_the_line_is_a_failure(root: Path) -> None:
    body = flow("WHEN the model answers well", "help is taken instead")
    done = run(root, watched("no answer", body))
    assert done.status == "passed", done.explain()
    assert calls(root) == ["instead help", "told help"]
    assert json.loads((root / "failure.json").read_text())["reason"] == "vetoed"


def test_a_gate_that_says_no_to_the_step(root: Path) -> None:
    done = run(root, watched("no instead", flow(line_of("WHEN"), "help is taken instead")))
    assert done.status == "failed" and done.failure.message == "bad answer"
    assert calls(root) == ["line bad"]


def test_a_dry_run_changes_nothing(root: Path) -> None:
    body = flow("WHEN the model answers bad", "help is put into the box")
    done = run(root, body, dry_run=True)
    assert done.status == "passed", done.explain()
    assert done.outputs("answer")["text"] == "dry" and not (root / "box.txt").exists()
    assert run(root, body).status == "passed"
    assert (root / "box.txt").read_text() == "help\n"


def test_the_hooks_of_the_step_run(root: Path) -> None:
    (root / "steps/hooked.py").write_text(
        "from pathlib import Path\nfrom skein import Otherwise, Result\n\n\n"
        "class Hooked(Otherwise):\n"
        '    """With hooks."""\n\n'
        '    pattern = "hooked {how}"\n    outputs = {"text": str, "sure": bool}\n\n'
        "    def run(self, ctx, how):\n"
        "        if how == 'bad':\n            return Result.fail('no')\n"
        "        return Result(0, outputs={'text': how, 'sure': True})\n\n"
        "    def on_failure(self, ctx, error, how):\n"
        "        Path('hook.txt').write_text(ctx.failure.message)\n"
        "        return Result.fallback({'text': 'safe', 'sure': False}, 'no answer')\n\n"
        "    def cleanup(self, ctx, how):\n"
        "        Path('cleanup.txt').write_text(ctx.failure.reason)\n"
    )
    done = run(root, flow(line_of("WHEN"), "hooked bad"))
    assert done.outputs("answer")["text"] == "safe"
    assert (root / "hook.txt").read_text() == "bad answer"
    assert (root / "cleanup.txt").read_text() == "failed"


def test_the_fallback_of_the_line_comes_first(root: Path) -> None:
    (root / "steps/safe.py").write_text(
        "from skein import Result, Then\n\n\n"
        "class Safe(Then):\n"
        '    """With a fallback."""\n\n'
        '    pattern = "a safe step"\n    outputs = {"text": str, "sure": bool}\n\n'
        "    def run(self, ctx):\n        return Result.fail('no')\n\n"
        "    def on_failure(self, ctx, error):\n"
        "        return Result.fallback({'text': 'safe', 'sure': False}, 'no answer')\n"
    )
    done = run(root, flow("THEN a safe step", "help is taken instead"))
    assert done.outputs("answer")["text"] == "safe" and calls(root) == ["told safe"]


def test_in_the_passes_of_an_outline(root: Path) -> None:
    for parallel in ("", "      IN PARALLEL {3}\n"):
        body = (
            "  RUN [Answer all]\n    AS [all]\n  SCENARIO OUTLINE: Answer all\n"
            "    WHEN the model answers {how}\n      AS [answer]\n"
            "      OTHERWISE no {failure.message} is taken instead\n"
            "    RETURN {answer.text}\n    PER [how] IN {input.items}\n" + parallel
        )
        done = skein(root).run(write(root, body), {"items": ["a", "bad", "c"]})
        assert done.status == "passed", done.explain()
        assert done.outputs("all")["failed"] == 0
        assert done.outputs("all")["results"] == ["a", "no bad answer", "c"]


LOST = '''
from skein import Result, then
from skein.sdk import DriverError


@then("{what} is sent", drivers={"box": ["put"]}, outputs={"text": str, "sure": bool})
def send(ctx, what):
    """Send it, and get no answer when it is lost."""
    if what == "bad":
        return Result.fail("no address")
    ctx.drivers.box.put(what)
    return Result(0, outputs={"text": what, "sure": True})
'''


def test_with_once(root: Path) -> None:
    """The flow goes on with the outputs of the step, so the record is done with them: the next
    run does neither the line nor the step, after a lost answer as after a known failure."""
    (root / "steps/lost.py").write_text(LOST)
    extra = root / "steps/extra.py"
    extra.write_text(
        extra.read_text().replace(
            "            stream.write(what + chr(10))\n\n    def look",
            "            stream.write(what + chr(10))\n"
            '        if what == "lost":\n'
            "            from skein.sdk import DriverError\n"
            '            raise DriverError("no answer", kind="timeout")\n\n    def look',
        )
    )
    once = "    ONCE {input.key}\n"
    for what, sent in (("bad", 0), ("lost", 1)):
        body = (
            f"  THEN {what} is sent\n    AS [answer]\n{once}    OTHERWISE help is taken instead\n"
        )
        (root / "box.txt").write_text("")
        for _ in range(2):
            done = skein(root).run(write(root, body), {"key": what})
            assert done.status == "passed", done.explain()
            assert done.outputs("answer")["text"] == "help"
            assert (root / "box.txt").read_text() == "lost\n" * sent
            said = json.loads((root / "failure.json").read_text())
            assert said["unknown"] is (what == "lost")
        assert len(calls(root)) == (1 if what == "bad" else 2)


def test_the_line_is_skipped(root: Path) -> None:
    body = "  WHEN the model answers bad\n    AS [answer]\n    OTHERWISE the line is skipped\n"
    done = run(root, body + "  THEN next is told\n")
    assert done.status == "passed" and calls(root) == ["line bad", "told next"]
    (ended,) = [r for r in journal(done) if r["type"] == "otherwise.finished"]
    assert ended["status"] == "skipped" and ended["reason"] == "failed: bad answer"


def test_what_the_journal_says(root: Path) -> None:
    done = run(root, flow(line_of("WHEN"), "help is taken instead"))
    records = journal(done)
    (began,) = [r for r in records if r["type"] == "otherwise.started"]
    (ended,) = [r for r in records if r["type"] == "otherwise.finished"]
    (line, _) = [r for r in records if r["type"] == "line.started"]
    assert (began["execution"], began["number"], began["line"]) == (line["execution"], 2, 2)
    assert began["step"] == "instead" and began["failure"]["message"] == "bad answer"
    assert ended["status"] == "passed" and ended["number"] == 2
    assert (done.dir / "steps/0002-instead").is_dir()
