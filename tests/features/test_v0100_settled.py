"""A failure that an `OTHERWISE` settled does not look like no failure (Stage 21, D91)."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from skein.cli import main
from skein.look.screen import set_color
from skein.storage.show import outputs_cell, read_run
from skein.storage.spans import read_spans
from skein.storage.store import DirectoryStore
from tests.support.otherwise import flow, otherwise_project
from tests.support.resume import cut, records, resume
from tests.support.v021 import skein, write
from tests.unit.look.support import plain

BAD = "WHEN the model answers bad"
HELP = flow(BAD, "help is taken instead")
WHERE = {"line": 2, "key": "answer", "level": "line"}
WHY = {"reason": "failed", "message": "bad answer", "step": "instead"}
OUTLINE = """  RUN [Answer all]
    AS [all]
  SCENARIO OUTLINE: Answer all
    WHEN the model answers {how}
      AS [answer]
      OTHERWISE help is taken instead
    RETURN {answer.text}
    PER [how] IN {input.items}
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return otherwise_project(tmp_path)


def run(root: Path, body: str, inputs: dict[str, Any] | None = None) -> Any:
    return skein(root).run(write(root, body), inputs or {}, executor="inline")


def data(done: Any) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((done.dir / "run.json").read_text())
    return found


@pytest.mark.parametrize(("how", "status"), [("help", "otherwise"), ("nothing", "skipped")])
def test_the_result_of_a_run_names_the_line(root: Path, how: str, status: str) -> None:
    done = run(root, flow(BAD, f"{how} is taken instead"))
    wanted = [{"flow": data(done)["feature"], **WHERE, **WHY, "status": status, "count": 1}]
    assert done.settled == wanted
    assert data(done)["settled"] == wanted
    assert records(done)[-1]["settled"] == wanted


def test_nothing_is_there_without_a_settled_line(root: Path) -> None:
    for body in (flow(BAD, "bad is taken instead"), flow("WHEN the model answers well", "a")):
        done = run(root, body.replace(" a\n", " help is taken instead\n"))
        assert done.settled == []
        assert "settled" not in data(done) and "settled" not in records(done)[-1]


def test_the_same_line_is_one_entry_with_a_count(root: Path) -> None:
    done = run(root, OUTLINE, {"items": ["a", "bad", "b", "bad", "raises"]})
    found = [(entry["reason"], entry["count"]) for entry in done.settled]
    assert found == [("failed", 2), ("error", 1)]


def test_a_resume_and_a_rerun_still_know_it(root: Path) -> None:
    done = run(root, HELP)
    wanted = done.settled
    every = records(done)
    ended = next(i for i, r in enumerate(every) if r["type"] == "otherwise.finished")
    for keep in (len(every) - 1, ended + 1, ended):
        cut(done, keep)
        assert resume(root, done).settled == wanted, keep
    again = skein(root).rerun(done.id, "5", executor="inline")
    assert again.status == "passed" and again.settled == wanted


def test_a_run_json_that_was_not_written_is_completed(root: Path) -> None:
    done = run(root, HELP)
    file = done.dir / "run.json"
    old = json.loads(file.read_text())
    del old["settled"]
    file.write_text(json.dumps({**old, "status": "running", "exit_status": None}))
    again = resume(root, done)
    assert again.settled == done.settled
    assert json.loads(file.read_text())["settled"] == done.settled


def test_skein_run_ends_with_a_warning(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = str(write(root, HELP))
    assert main(["run", path]) == 0
    out = capsys.readouterr().out.rstrip().splitlines()
    assert out[-1].strip() == "warning: OTHERWISE settled 1 failed line"
    assert any("answer: failed, instead runs instead" in line for line in out)
    write(root, HELP + f"  {BAD}\n    AS [more]\n    OTHERWISE the line is skipped\n")
    assert main(["run", path]) == 0
    assert "warning: OTHERWISE settled 2 failed lines" in capsys.readouterr().out


def test_strict_does_not_count_it(root: Path) -> None:
    path = str(write(root, HELP))
    assert main(["run", path, "--strict"]) == 0


def test_the_json_of_skein_run(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["run", str(write(root, HELP)), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["settled"] == [
        {"flow": "flows/test.skein", **WHERE, **WHY, "status": "otherwise", "count": 1}
    ]
    assert main(["run", str(write(root, "  THEN a is told\n")), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["settled"] == []


def test_the_call_records_of_the_step(root: Path) -> None:
    done = run(root, flow(BAD, "help is put into the box"))
    (file,) = done.dir.glob("steps/*/*/calls.jsonl")
    (call,) = [json.loads(line) for line in file.read_text().splitlines()]
    assert call["otherwise"] == "put_into"
    assert call["failure"]["reason"] == "failed" and call["failure"]["step"] == "answer"


def test_skein_show(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    done = run(root, HELP)
    assert main(["show", done.id]) == 0
    out = capsys.readouterr().out
    assert "otherwise (line: instead after failed)" in out
    assert main(["show", done.id, "2"]) == 0
    out = capsys.readouterr().out
    assert "otherwise: instead ran instead of the line and passed" in out
    assert "failure of the line: failed: bad answer" in out
    assert "attempt run 1: failed" in out and "attempt run 1: passed" in out


def test_the_executions_of_a_run(root: Path) -> None:
    done = run(root, HELP)
    line, told = done.executions
    assert len(line["attempts"]) == 1 and told["otherwise"] is None
    found = line["otherwise"]
    assert (found["step"], found["status"], found["execution"]) == ("instead", "passed", 2)
    assert [a["job_id"].split("/", 1)[1] for a in found["attempts"]] == ["2/run/1"]
    first = HELP.replace("answers bad", "answers raises")
    failed = run(root, first + "  WHEN the model answers raises\n    AS [more]\n")
    assert "0004-more" in failed.explain() and "0001-answer" not in failed.explain()


def test_read_run_knows_every_end(root: Path) -> None:
    done = run(root, flow(BAD, "nothing is taken instead"))
    row = read_run(done.dir).rows[0]
    assert (row.result, row.tries, row.outputs) == ("skipped", 1, {})
    assert row.shown_state == "skipped (line: instead after failed)"
    done = run(root, flow(BAD, "bad is taken instead"))
    shown = read_run(done.dir)
    assert shown.rows[0].result == "failed" and shown.rows[0].shown_state == "failed"
    found = shown.json()["executions"][0]["otherwise"]
    assert (found["status"], found["why"]) == ("failed", "failed: bad too")
    assert [a["status"] for a in found["attempts"]] == ["failed"]


# -- a RUN line and the end of a scenario --------------------------------------------------------

CALL = """  RUN [Reply]
    AS [got]
    OTHERWISE {} is taken instead
  THEN {{got.text}} is told
  SCENARIO: Reply
    {}
    RETURN {{input.any}} AS [text] AND {{input.any}} AS [sure]
    OTHERWISE {} is taken instead
"""


STOPS = """  RUN [Reply]
  SCENARIO: Reply
    FAIL "no"
    OTHERWISE a is taken instead
"""


def rows(done: Any) -> list[tuple[int, str, str]]:
    return [(row.line, row.step, row.shown_state) for row in read_run(done.dir).rows]


def test_show_says_which_level_took_it(root: Path) -> None:
    done = run(root, CALL.format("b", BAD, "a"), {"any": "x"})
    assert rows(done)[:2] == [
        (2, "RUN", "passed"),
        (7, "answers", "otherwise (scenario: instead after failed)"),
    ]
    done = run(root, CALL.format("b", BAD, "bad2"), {"any": "x"})
    assert rows(done)[:2] == [
        (2, "RUN", "otherwise (run line: instead after failed)"),
        (7, "answers", "failed"),
    ]
    shown = read_run(done.dir)
    assert shown.rows[0].outputs == {"text": "b", "sure": False}
    entry = done.executions[0]
    assert entry["otherwise"]["level"] == "run line" and entry["outputs"]["text"] == "b"


def test_show_has_a_row_for_a_fail_line_that_was_taken(root: Path) -> None:
    done = run(root, STOPS)
    assert (4, "FAIL", "otherwise (scenario: instead after fail_line)") in rows(done)


def test_both_steps_of_a_line_are_shown(root: Path) -> None:
    line = f"{BAD}\n      OTHERWISE bad3 is taken instead"
    done = run(root, CALL.format("b", line, "a"), {"any": "x"})
    row = next(row for row in read_run(done.dir).rows if row.line == 7)
    assert [(i.level, i.status) for i in row.insteads] == [
        ("line", "failed"),
        ("scenario", "passed"),
    ]
    assert row.result == "otherwise"
    text = "\n".join(read_run(done.dir, 7).details(row, 0))
    assert 'how: the value "bad3"' in text and 'how: the value "a"' in text
    found = next(e for e in read_run(done.dir).json()["executions"] if e["line"] == 7)
    assert [i["status"] for i in found["otherwise_before"]] == ["failed"]
    entry = next(e for e in done.executions if e["line"] == 7)
    assert entry["otherwise"]["before"]["status"] == "failed"
    assert len(entry["otherwise"]["attempts"]) == len(entry["otherwise"]["before"]["attempts"]) == 1


def test_an_outline_counts_its_settled_passes(root: Path) -> None:
    body = OUTLINE.replace("      OTHERWISE help is taken instead\n", "").replace(
        "    PER", "    OTHERWISE help is told\n    PER"
    )
    done = run(root, body, {"items": ["a", "bad", "bad"]})
    assert done.status == "passed", done.explain()
    assert main(["show", done.id]) == 0
    assert "3 passes, 0 failed, 2 settled" in str(read_run(done.dir).text())
    (entry,) = done.settled
    assert (entry["level"], entry["count"], entry["line"]) == ("scenario", 2, 5)


def test_the_spans_have_each_step_inside_its_line(root: Path) -> None:
    line = f"{BAD}\n      OTHERWISE bad3 is taken instead"
    done = run(root, CALL.format("b", line, "bad4"), {"any": "x"})
    spans = {s.span_id: s for s in read_spans(DirectoryStore(done.dir)) if s.kind == "line"}
    assert len(spans) == 6
    inside = [
        (spans[s.parent_span_id].attributes["skein.line"], s.attributes["skein.line"])
        for s in spans.values()
        if s.parent_span_id in spans
    ]
    assert sorted(inside) == [(2, 4), (7, 8), (7, 10)]
    states = {s.attributes["skein.line"]: s.attributes["skein.state"] for s in spans.values()}
    assert states == {
        2: "otherwise",
        4: "passed",
        5: "passed",
        7: "failed",
        8: "failed",
        10: "failed",
    }


def test_the_span_of_a_step_after_a_fail_line(root: Path) -> None:
    done = run(root, STOPS)
    spans = [s for s in read_spans(DirectoryStore(done.dir)) if s.kind == "line"]
    (found,) = [s for s in spans if s.attributes["skein.line"] == 5]
    assert found.attributes["skein.failure_reason"] == "fail_line"
    assert len({s.span_id for s in spans}) == len(spans) == 2


def test_an_outline_over_a_file_says_how_its_passes_ended(root: Path) -> None:
    """As one over a list does (D91)."""
    (root / "items.csv").write_text("how\nbad\nwell\n")
    done = run(
        root,
        "  RUN [Many]\n    AS [all]\n  SCENARIO OUTLINE: Many\n"
        "    WHEN the model answers {item.how}\n      AS [answer]\n"
        "    RETURN {answer.text} AS [text] AND {answer.sure} AS [sure]\n"
        "    OTHERWISE help is taken instead\n    PER [item] IN {input.items}\n",
        {"items": "items.csv"},
    )
    assert done.status == "passed", done.explain()
    (row,) = [one for one in skein(root).show(done.id).rows if one.run_line]
    assert outputs_cell(row) == "2 passes, 0 failed, 1 settled", row.outputs


def test_a_refused_line_is_named_at_the_end(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Nothing was tried there, so a passed run must say that a gate said no."""
    flow_file = write(
        root,
        "  BACKGROUND:\n    WATCH no answer\n  WHEN the model answers well\n    AS [answer]\n"
        "    OTHERWISE help is taken instead\n",
    )
    assert main(["run", str(flow_file)]) == 0
    out = capsys.readouterr().out
    assert "OTHERWISE settled 1 failed line, 1 of them refused by a gate" in out
    assert "line 4: otherwise in " in out


def test_a_run_and_its_view_have_the_same_word_and_count(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    flow_file = write(root, HELP)
    try:
        for command in (["run", str(flow_file)], ["show", "last"]):
            assert main([*command, "--color", "always"]) == 0
            out = plain(capsys.readouterr().out)
            assert re.search(r"(?m)^settled +line +2 ", out), out
            assert re.search(r"(?m)^passed .*, 1 settled by OTHERWISE$", out), out
    finally:
        set_color()
