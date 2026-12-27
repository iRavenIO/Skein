"""`OTHERWISE` under a `RUN` line and at the end of a scenario (Stage 21, D87 and D90)."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein.model.controls import Stop
from tests.support.otherwise import calls, otherwise_project
from tests.support.resume import cut, resume
from tests.support.v021 import journal, skein, write

ITEMS = {"items": ["bad", "yes"]}
BOTH = "    RETURN {answer.text} AS [text] AND {answer.sure} AS [sure]\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return otherwise_project(tmp_path)


def run(root: Path, body: str, inputs: Any = None, **options: Any) -> Any:
    return skein(root).run(write(root, body), inputs, **options)


def called(line: str, end: str = "", under: str = "", more: str = "") -> str:
    """A scenario that answers, with an OTHERWISE at its end and one under its RUN line."""
    end = f"    OTHERWISE {end}\n" if end else ""
    under = f"    OTHERWISE {under}\n" if under else ""
    return (
        f"  RUN [Reply]\n    AS [got]\n{under}  THEN {{got.text?}} is told\n"
        f"  SCENARIO: Reply\n    WHEN the model answers {line}\n      AS [answer]\n"
        f"{more}{BOTH}{end}"
    )


def outline(end: str, more: str = "", then: str = "  THEN {all.settled} is told\n") -> str:
    """An outline that answers each of the input `items`, with an OTHERWISE at its end."""
    return (
        f"  RUN [Many]\n    AS [all]\n{then}"
        f"  SCENARIO OUTLINE: Many\n    WHEN the model answers {{item}}\n      AS [answer]\n"
        f"{BOTH}    OTHERWISE {end}\n    PER [item] IN {{input.items}}\n{more}"
    )


def metrics(done: Any) -> dict[str, float]:
    found: dict[str, float] = json.loads((done.dir / "run.json").read_text())["metrics"]
    return found


def ended(done: Any) -> list[tuple[str, str, int]]:
    return [
        (r["level"], r["status"], r["line"])
        for r in journal(done)
        if r["type"] == "otherwise.finished"
    ]


# -- under a RUN line ----------------------------------------------------------------------------


def test_run_line_passes(root: Path) -> None:
    done = run(root, called("bad", under="help is taken instead"))
    assert done.status == "passed" and done.exit_status == 0, done.explain()
    assert done.outputs("got") == {"text": "help", "sure": False}
    assert calls(root) == ["line bad", "instead help", "told help"]
    assert ended(done) == [("run line", "passed", 2)]
    said = json.loads((root / "failure.json").read_text())
    assert (said["reason"], said["message"]) == ("failed", "bad answer")


def test_run_line_skips(root: Path) -> None:
    done = run(root, called("bad", under="nothing is taken instead"))
    assert done.status == "passed", done.explain()
    assert done.outputs("got") == {} and calls(root)[-1] == "told None"


def test_run_line_fails_with_the_first_failure(root: Path) -> None:
    done = run(root, called("bad", under="bad is taken instead"))
    assert done.status == "failed" and done.failure.message == "bad answer"
    assert calls(root) == ["line bad", "instead bad"]


def test_run_line_is_not_asked_when_the_call_passes(root: Path) -> None:
    done = run(root, called("yes", under="help is taken instead"))
    assert calls(root) == ["line yes", "told yes"] and ended(done) == []


def test_run_line_of_an_outline_after_allow(root: Path) -> None:
    """`ALLOW` is applied first: what it allows is no failure of the line."""
    body = (
        "  RUN [Many]\n    AS [all]\n    OTHERWISE help is taken instead\n  THEN end is told\n"
        "  SCENARIO OUTLINE: Many\n    WHEN the model answers {item}\n"
        "    PER [item] IN {input.items}\n      ALLOW {%s} FAILURES\n"
    )
    done = run(root, body % 1, {"items": ["yes", "bad"]})
    assert ended(done) == [] and done.outputs("all")["failed"] == 1
    done = run(root, body % 0, {"items": ["yes", "bad"]})
    assert done.status == "passed", done.explain()
    assert ended(done) == [("run line", "passed", 2)]
    assert done.outputs("all") == {"text": "help", "sure": False}


def test_run_line_when_a_pass_stops_the_outline(root: Path) -> None:
    body = (
        "  RUN [Many]\n    AS [all]\n    OTHERWISE help is taken instead\n  THEN end is told\n"
        "  SCENARIO OUTLINE: Many\n    WHEN the model answers {item}\n"
        "    PER [item] IN {input.items}\n{how}      STOP ON FAILURE\n"
    )
    for how in ("", "      IN PARALLEL {2}\n"):
        done = run(root, body.replace("{how}", how), {"items": ["bad", "yes"]})
        assert done.status == "passed", done.explain()
        assert ended(done) == [("run line", "passed", 2)] and calls(root)[-1] == "told end"


# -- at the end of a scenario --------------------------------------------------------------------


def test_scenario_passes(root: Path) -> None:
    done = run(
        root,
        called("bad", "help is taken instead", more="    THEN after is told\n      AS [late]\n"),
    )
    assert done.status == "passed" and done.exit_status == 0, done.explain()
    assert done.outputs("got") == {"text": "help", "sure": False}
    assert calls(root) == ["line bad", "instead help", "told help"]
    assert ended(done) == [("scenario", "passed", 6)]
    assert json.loads((root / "failure.json").read_text())["step"] == "answer"


def test_scenario_skips(root: Path) -> None:
    done = run(root, called("bad", "nothing is taken instead"))
    assert done.status == "passed", done.explain()
    assert done.outputs("got") == {} and calls(root)[-1] == "told None"


def test_scenario_fails_with_the_first_failure(root: Path) -> None:
    done = run(root, called("bad", "raises is taken instead"))
    assert done.status == "failed" and done.failure.message == "bad answer"
    assert ended(done) == [("scenario", "failed", 6)]


def test_scenario_is_not_asked_when_all_pass(root: Path) -> None:
    done = run(root, called("yes", "help is taken instead"))
    assert calls(root) == ["line yes", "told yes"] and ended(done) == []


def test_one_value(root: Path) -> None:
    """`RETURN {value}` has no name, so the one output of the step is it, whatever its name."""
    body = (
        "  RUN [Reply]\n    AS [got]\n  THEN {got.value} is told\n"
        "  SCENARIO: Reply\n    WHEN the model answers bad\n      AS [answer]\n"
        "    RETURN {answer.text}\n    OTHERWISE help is told\n"
    )
    done = run(root, body)
    assert done.outputs("got") == {"value": "help"}, done.explain()
    assert calls(root)[-1] == "told help"


def test_a_fail_line_and_a_missing_value(root: Path) -> None:
    for line in ('FAIL "no"', "THEN {input.gone} is told"):
        body = f"  RUN [A]\n  SCENARIO: A\n    {line}\n    OTHERWISE help is taken instead\n"
        done = run(root, body, {} if "FAIL" in line else {"gone": None})
        assert done.status == "passed", done.explain()


def test_it_holds_after_a_go(root: Path) -> None:
    """It belongs to the call: a scenario that the called one goes to is part of it."""
    body = (
        "  RUN [A]\n    AS [got]\n  THEN {got.text} is told\n"
        "  SCENARIO: A\n    WHEN the model answers yes\n      AS [answer]\n"
        "      ON [sure]\n        GO to [B]\n" + BOTH + "    OTHERWISE help is taken instead\n"
        "  SCENARIO: B\n    WHEN the model answers bad\n      AS [other]\n"
        "    RETURN {other.text} AS [text] AND {other.sure} AS [sure]\n"
    )
    done = run(root, body)
    assert done.status == "passed", done.explain()
    assert done.outputs("got")["text"] == "help"


def test_on_failed_comes_first(root: Path) -> None:
    body = (
        "  RUN [A]\n  SCENARIO: A\n    WHEN the model answers bad\n"
        "      ON [failed]\n        GO to [B]\n"
        "    OTHERWISE help is taken instead\n"
        "  SCENARIO: B\n    THEN b is told\n"
    )
    done = run(root, body)
    assert calls(root) == ["line bad", "told b"] and ended(done) == [], done.explain()


# -- the order, from the inside out --------------------------------------------------------------


def nested(line: str, scenario: str, under: str) -> str:
    return (
        f"  RUN [A]\n    AS [got]\n    OTHERWISE {under} is taken instead\n"
        "  SCENARIO: A\n    WHEN the model answers bad\n      AS [answer]\n"
        f"      OTHERWISE {line} is taken instead\n{BOTH}"
        f"    OTHERWISE {scenario} is taken instead\n"
    )


@pytest.mark.parametrize(
    ("how", "asked"),
    [
        (("one", "two", "three"), ["one"]),
        (("bad", "two", "three"), ["bad", "two"]),
        (("bad", "bad2", "three"), ["bad", "bad2", "three"]),
        (("bad", "bad2", "odd"), ["bad", "bad2", "odd"]),
    ],
)
def test_the_order(root: Path, how: tuple[str, str, str], asked: list[str]) -> None:
    done = run(root, nested(*how))
    assert calls(root) == ["line bad", *(f"instead {name}" for name in asked)]
    levels = ["line", "scenario", "run line"][: len(asked)]
    assert [level for level, _, _ in ended(done)] == levels
    if asked[-1] == "odd":
        assert done.status == "failed" and done.failure.message == "bad answer"
    else:
        assert done.status == "passed" and done.outputs("got")["text"] == asked[-1]
        assert [(s["level"], s["count"]) for s in done.settled] == [(levels[-1], 1)]


def test_the_handler_comes_last(root: Path) -> None:
    body = "  BACKGROUND:\n    ON [failed]\n      GO to [Help]\n" + nested("bad", "bad", "bad")
    done = run(root, body + "  SCENARIO: Help\n    THEN {run.failure.message} is told\n")
    assert calls(root)[-2:] == ["instead bad", "told bad answer"] and done.status == "failed"


def test_the_outer_scenario_takes_what_the_inner_one_did_not(root: Path) -> None:
    body = (
        "  RUN [Outer]\n    AS [got]\n  THEN {got.text} is told\n"
        "  SCENARIO: Outer\n    RUN [Inner]\n      AS [found]\n"
        "    RETURN {found.text} AS [text] AND {found.sure} AS [sure]\n"
        "    OTHERWISE help is taken instead\n"
        f"  SCENARIO: Inner\n    WHEN the model answers bad\n      AS [answer]\n{BOTH}"
        "    OTHERWISE bad is taken instead\n"
    )
    done = run(root, body)
    assert calls(root) == ["line bad", "instead bad", "instead help", "told help"], done.explain()
    assert [level for level, _, _ in ended(done)] == ["scenario", "scenario"]


def test_an_earlier_round_of_a_loop_is_not_read(root: Path) -> None:
    """A call that was skipped gives nothing, also when the same line gave something before."""
    body = (
        "  RUN [A]\n"
        "  SCENARIO: A\n    RUN [B]\n      AS [got]\n    THEN {got.text?} is told\n"
        "    THEN again is told\n      AS [more]\n"
        '      ON [value = "again"]\n        GO to [A] AT MOST 1 TIMES\n'
        "  SCENARIO: B\n    WHEN the model answers {run.id}\n      AS [answer]\n"
        f"{BOTH}    OTHERWISE nothing is taken instead\n"
    )
    steps = root / "steps/extra.py"
    first = (
        '    if Path("calls.txt").read_text().count("line") > 1:\n        return Result.fail("x")\n'
    )
    text = steps.read_text()
    at = text.index('    ctx.metrics.add("asked", 1)')
    steps.write_text(text[:at] + first + text[at:])
    done = run(root, body)
    told = [call for call in calls(root) if call.startswith("told") and "again" not in call]
    assert told == [f"told {done.id}", "told None"], done.explain()


# -- passes ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("how", ["", "      IN PARALLEL {3}\n"])
def test_a_settled_pass_counts_as_passed(root: Path, how: str) -> None:
    done = run(root, outline("help is taken instead", how), {"items": ["yes", "bad", "bad2"]})
    assert done.status == "passed" and done.exit_status == 0, done.explain()
    got = done.outputs("all")
    assert (got["failed"], got["settled"], got["rejected"]) == (0, 2, None)
    assert got["text"] == ["yes", "help", "help"]
    assert calls(root)[-1] == "told 2"
    assert sorted(ended(done)) == [("scenario", "passed", 6)] * 2


@pytest.mark.parametrize("more", ["      ALLOW {0} FAILURES\n", "      STOP ON FAILURE\n"])
def test_it_is_no_failure_of_the_outline(root: Path, more: str) -> None:
    done = run(root, outline("help is taken instead", more), ITEMS)
    assert done.status == "passed", done.explain()
    assert len(done.outputs("all")["results"]) == 2


def test_a_pass_that_it_did_not_settle_fails(root: Path) -> None:
    done = run(root, outline("{item} is taken instead"), ITEMS)
    assert done.exit_status == 5
    got = done.outputs("all")
    assert (got["failed"], got["settled"]) == (1, 0)
    assert got["results"][0] is None


def test_a_skipped_pass_is_settled(root: Path) -> None:
    done = run(root, outline("nothing is taken instead"), ITEMS)
    got = done.outputs("all")
    assert (got["failed"], got["settled"], got["results"][0]) == (0, 1, None)


def test_the_metrics_count_once(root: Path) -> None:
    done = run(root, outline("help is taken instead"), ITEMS)
    assert (metrics(done)["instead"], metrics(done)["asked"]) == (1, 2)


# -- parallel scenarios ---------------------------------------------------------------------------


def test_a_parallel_scenario_with_its_own(root: Path) -> None:
    body = (
        "  RUN [A]\n    AS [a]\n    OTHERWISE help is taken instead\n  RUN [B]\n"
        "  SCENARIO: A\n    WHEN the model answers bad\n      AS [answer]\n"
        + BOTH
        + "    IN PARALLEL\n  SCENARIO: B\n    THEN {a.text} is told\n    AFTER [A]\n"
    )
    done = run(root, body)
    assert done.status == "passed", done.explain()
    assert calls(root) == ["line bad", "instead help", "told help"]
    assert ended(done) == [("run line", "passed", 2)]


def test_after_a_run_that_failed(root: Path) -> None:
    body = (
        "  RUN [Main]\n  SCENARIO: Main\n    RUN [A]\n    RUN [B]\n      AS [b]\n"
        "      OTHERWISE help is taken instead\n"
        "  SCENARIO: A\n    WHEN the model answers bad\n    IN PARALLEL\n"
        "  SCENARIO: B\n    THEN b is told\n    AFTER [A]\n"
    )
    done = run(root, body)
    assert done.status == "passed", done.explain()
    assert json.loads((root / "failure.json").read_text())["reason"] == "after_failed"


def test_a_parallel_scenario_that_failed_fails_the_scenario_that_started_it(root: Path) -> None:
    body = (
        "  RUN [Main]\n    AS [got]\n  THEN {got.text} is told\n"
        "  SCENARIO: Main\n    RUN [A]\n    WHEN the model answers yes\n      AS [answer]\n"
        + BOTH
        + "    OTHERWISE help is taken instead\n"
        "  SCENARIO: A\n    WHEN the model answers bad\n    IN PARALLEL\n"
    )
    done = run(root, body)
    assert done.status == "passed", done.explain()


# -- resume ---------------------------------------------------------------------------------------

FLOWS = {
    "run line": called("bad", under="help is taken instead"),
    "run line skips": called("bad", under="nothing is taken instead"),
    "run line fails": called("bad", under="bad is taken instead"),
    "scenario": called("bad", "help is taken instead"),
    "scenario skips": called("bad", "nothing is taken instead"),
    "all fail": nested("bad", "bad", "bad"),
    "the last helps": nested("bad", "bad", "help"),
    "the second helps": nested("bad", "help", "bad"),
    "passes": outline("help is taken instead"),
    "parallel passes": outline("help is taken instead", "      IN PARALLEL {2}\n"),
    "outline": outline(
        "bad is taken instead",
        "      ALLOW {0} FAILURES\n",
        "    OTHERWISE help is taken instead\n",
    ),
}


def outputs(done: Any) -> Any:
    """What the journal says that was committed last under each name."""
    return {r["reference"]: r["outputs"] for r in journal(done) if r["type"] == "commit"}


def state(done: Any) -> Any:
    """All that a resume must give as the whole run did. The message of an outline names a file,
    whose folder has another number after a resume."""
    settled = [{k: v for k, v in entry.items() if k != "message"} for entry in done.settled]
    return done.status, done.exit_status, settled, metrics(done), outputs(done)


def started(records: list[dict[str, Any]]) -> set[str]:
    """The jobs of the project's own steps. A job has two records when it starts; `cut` removes
    what it wrote unless both are kept."""
    jobs = [r["job"] for r in records if r["type"] == "attempt.started"]
    return {job["job_id"] for job in jobs if not job["step"].startswith("skein.")}


def after_start(records: list[dict[str, Any]]) -> range:
    return range(2, len(records))


@pytest.mark.parametrize("name", list(FLOWS))
def test_resume_from_every_record(root: Path, name: str) -> None:
    """Wherever the engine stopped, the run ends as if it had not, and no finished attempt is made
    again."""
    done = run(root, FLOWS[name], ITEMS if "OUTLINE" in FLOWS[name] else None)
    whole = state(done)
    every, all_calls = journal(done), len(calls(root))
    assert len(started(every)) == all_calls
    shutil.copytree(done.dir, root / "kept")
    for keep in after_start(every):
        shutil.rmtree(done.dir)
        shutil.copytree(root / "kept", done.dir)
        cut(done, keep)
        (root / "calls.txt").unlink(missing_ok=True)
        again = resume(root, done, rerun_interrupted=True)
        where = f"{name}, cut after {keep}: {every[keep - 1]['type']}"
        assert state(again) == whole, where
        ran = started(every[:keep]) - started(every[keep:])
        assert len(calls(root)) == all_calls - len(ran), where


# -- the stop and the dry run --------------------------------------------------------------------


def test_a_run_that_stops_after_the_run_line(root: Path) -> None:
    done = run(root, called("bad", under="help is taken instead"), stop=Stop.to(2))
    assert done.status == "paused" and calls(root) == ["line bad", "instead help"]
    again = resume(root, done)
    assert again.status == "passed" and calls(root)[-1] == "told help"


def test_a_run_that_stops_after_the_line_that_failed(root: Path) -> None:
    done = run(root, called("bad", "help is taken instead"), stop=Stop.to(6))
    assert done.status == "paused" and calls(root) == ["line bad"]
    again = resume(root, done)
    assert again.status == "passed" and calls(root)[-2:] == ["instead help", "told help"]


def test_a_dry_run_changes_nothing(root: Path) -> None:
    for body in (
        called("bad", "help is put into the box"),
        called("bad", under="help is put into the box"),
    ):
        done = run(root, body, dry_run=True)
        assert done.status == "passed" and done.outputs("got")["text"] == "dry", done.explain()
        assert not (root / "box.txt").exists()


# -- ONCE under the title ------------------------------------------------------------------------


def test_a_settled_call_is_done(root: Path) -> None:
    body = called("bad", "help is taken instead").replace(
        "SCENARIO: Reply\n", "SCENARIO: Reply\n    ONCE for {input.key}\n"
    )
    for _ in range(2):
        done = run(root, body, {"key": "k"})
        assert done.status == "passed", done.explain()
        assert done.outputs("got") == {"text": "help", "sure": False}
    assert calls(root) == ["line bad", "instead help", "told help", "told help"]


def test_a_call_that_stays_failed_is_not_done(root: Path) -> None:
    body = called("bad", "bad is taken instead").replace(
        "SCENARIO: Reply\n", "SCENARIO: Reply\n    ONCE for {input.key}\n"
    )
    for _ in range(2):
        assert run(root, body, {"key": "k"}).status == "failed"
    assert calls(root) == ["line bad", "instead bad"] * 2


@pytest.mark.parametrize("under", [True, False])
def test_a_rerun_after_a_settled_call(root: Path, under: bool) -> None:
    """The part before the line is copied, so nothing of the call runs again."""
    help_ = "help is taken instead"
    done = run(root, called("bad", under=help_) if under else called("bad", help_))
    (root / "calls.txt").unlink()
    again = skein(root).rerun(done.id, "5" if under else "4", executor="inline")
    assert again.status == "passed" and again.settled == done.settled, again.explain()
    assert calls(root) == ["told help"]


# -- a line that a gate refused -------------------------------------------------------------------


@pytest.mark.parametrize("how", ["", "      IN PARALLEL {2}\n"], ids=["in order", "parallel"])
def test_a_refused_pass_that_the_scenario_settled_can_be_shown(root: Path, how: str) -> None:
    """The refused line never began, so it had no number. Its row stands on its own line, with the
    pass it was in, in every view and also after a resume."""
    watched = "  BACKGROUND:\n    WATCH no answer\n"
    done = run(root, watched + outline("help is taken instead", how), {"items": ["a", "b"]})
    assert done.status == "passed" and ended(done) == [("scenario", "passed", 8)] * 2, (
        done.explain()
    )
    numbers = [r["execution"] for r in journal(done) if r["type"] == "otherwise.started"]
    begun = [r["execution"] for r in journal(done) if r["type"] == "line.started"]
    assert len(set(numbers)) == 2 and not set(numbers) & set(begun)
    rows = skein(root).show(done.id, "8").shown
    assert [(row.state, row.passes) for row in rows] == [("otherwise", (1,)), ("otherwise", (2,))]
    assert [row.line for row in skein(root).show(done.id).rows].count(8) == 1  # the first pass
    assert skein(root).show(done.id).json()
    settled = [one for one in done.executions if one["line"] == 8]
    assert [one["otherwise"]["status"] for one in settled] == ["passed", "passed"]
    keep = next(i for i, r in enumerate(journal(done)) if r["type"] == "otherwise.started") + 1
    cut(done, keep)
    again = resume(root, done)
    assert again.status == "passed" and "line a" not in calls(root), again.explain()
    assert len(skein(root).show(done.id, "8").shown) == 2
