"""Stage 13, T13.12: validation rules on parameters and outputs."""

from pathlib import Path

import pytest

from skein import Skein
from skein.registry.catalog import catalog_markdown
from skein.testing import plan_feature, run_feature
from tests.support.v021 import journal, project, write

STEPS = '''from skein import Result, then

CALLS = []


@then(
    "answer {issue} as {status}",
    rules={"issue": "required|text|max:10", "status": "required|in:replied,escalated|convert"},
    outputs={"status": "required|in:replied,escalated|convert", "response": "required|text|max:8"},
)
def answer(ctx, issue, status):
    """Answer an issue."""
    ctx.metrics.add("calls", 1)
    return Result(0, outputs={"status": status, "response": issue})


@then(
    "model says {answer}",
    outputs={"status": "required|in:replied,escalated|convert", "response": "required|text"},
)
def model(ctx, answer):
    """Return what the model said, as two outputs."""
    status, _, response = answer.partition(":")
    return Result(0, outputs={"status": status, "response": response})
'''


def prepared(tmp_path: Path) -> Path:
    return project(tmp_path, STEPS)


def test_a_parameter_that_breaks_its_rules_fails_the_line_before_the_step_runs(
    tmp_path: Path,
) -> None:
    root = prepared(tmp_path)
    path = write(root, "  THEN answer {input.issue} as {input.status}\n    AS [a]\n")
    run = run_feature(path, {"issue": "far too long an issue", "status": "other"}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "failed"
    assert run.failure.message == ("issue: length above 10; status: not one of replied, escalated")
    attempts = [r for r in journal(run) if r["type"] == "attempt.started"]
    assert len(attempts) == 1  # `failed` is not retried
    assert run.context is not None and run.context.metrics == {}  # the step did not run


def test_a_parameter_is_converted_before_the_step_gets_it(tmp_path: Path) -> None:
    root = prepared(tmp_path)
    path = write(root, "  THEN answer {input.issue} as {input.status}\n    AS [a]\n")
    run = run_feature(path, {"issue": "ok", "status": "REPLIED"}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("a") == {"status": "replied", "response": "ok"}


def test_a_broken_output_fails_the_line_and_commits_nothing_and_a_safe_step_is_retried(
    tmp_path: Path,
) -> None:
    root = prepared(tmp_path)
    path = write(
        root,
        "  THEN model says {input.answer}\n    AS [m]\n",
    )
    run = run_feature(path, {"answer": "unknown:fine"}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "error"
    assert run.failure.message == "status: not one of replied, escalated"
    assert len([r for r in journal(run) if r["type"] == "attempt.started"]) == 3  # retried
    assert not any(r["type"] == "commit" and r["reference"] == "m" for r in journal(run))
    with pytest.raises(KeyError):
        run.outputs("m")
    both = run_feature(path, {"answer": ":"}, root=root)
    assert both.failure is not None
    assert both.failure.message == "status: required; response: required"
    ok = run_feature(path, {"answer": "Escalated:fine"}, root=root)
    assert ok.outputs("m") == {"status": "escalated", "response": "fine"}


def test_a_literal_that_breaks_the_rules_is_p031(tmp_path: Path) -> None:
    root = prepared(tmp_path)
    path = write(root, "  THEN answer far too long an issue as replied\n")
    problems = plan_feature(path, root=root)
    assert [p.code for p in problems] == ["P031"]
    assert "issue" in problems[0].message and "length above 10" in problems[0].message
    fine = write(root, "  THEN answer short as replied\n", "fine.feature")
    assert plan_feature(fine, root=root) == []


def test_the_catalog_and_the_wiki_page_show_the_rules(tmp_path: Path) -> None:
    root = prepared(tmp_path)
    text = catalog_markdown(Skein(root).catalog())
    assert "required\\|text\\|max:10" in text or "required|text|max:10" in text
    assert "required|in:replied,escalated|convert" in text.replace("\\|", "|")
    entry = next(e for e in Skein(root).catalog() if e["name"] == "answer")
    assert entry["params"][0]["rules"] == "required|text|max:10"
    assert entry["output_rules"]["response"] == "required|text|max:8"
