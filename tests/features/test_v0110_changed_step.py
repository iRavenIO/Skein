"""A step that no longer gives what the stored values were made with is another flow (D112)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from skein import Skein
from skein.api.results import Run
from skein.model.controls import Stop

STEPS = """from skein import Result, then


@then("count {n:int}", outputs={"total": int})
def count(ctx, n):
    \"\"\"Count.\"\"\"
    return Result(0, outputs={"total": n})


@then("say {word}", outputs={"said": str})
def say(ctx, word):
    \"\"\"Say.\"\"\"
    return Result(0, outputs={"said": str(word)})
"""
FLOW = "FLOW: f\n  THEN count 3\n    AS [first]\n  THEN say {first.total}\n    AS [end]\n"


def paused(root: Path, monkeypatch: pytest.MonkeyPatch) -> Run:
    for name, text in {"skein.toml": "", "steps/s.py": STEPS, "flows/f.skein": FLOW}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    monkeypatch.chdir(root)
    run = Skein(".").run("flows/f.skein", stop=Stop.to(2))
    assert run.status == "paused", run.explain()
    return run


def change(root: Path, before: str, after: str) -> None:
    steps = root / "steps/s.py"
    assert before in steps.read_text()
    steps.write_text(steps.read_text().replace(before, after))


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ('outputs={"total": int}', 'outputs={"total": str}'),
        ('outputs={"total": int}', 'outputs={"total": int, "more": int}'),
        ("count {n:int}", "count {n:float}"),
        ('outputs={"said": str}', 'outputs={"spoken": str, "said": str}'),
    ],
)
def test_only_the_step_has_changed(
    before: str, after: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = paused(tmp_path, monkeypatch)
    assert run.id is not None
    change(tmp_path, before, after)
    answer = Skein(".").resume(run.id)
    assert [p.code for p in answer.problems] == ["R003"], answer.explain()
    forced = Skein(".").resume(run.id, force=True)
    assert not [p for p in forced.problems if p.code == "R003"], forced.explain()


def test_a_step_that_was_corrected_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    run = paused(tmp_path, monkeypatch)
    assert run.id is not None
    change(tmp_path, '"""Say."""', '"""Say it, in other words."""')
    change(tmp_path, "str(word)", "f'n={word}'")
    change(tmp_path, '@then("say {word}",', '@then("say {word}", timeout="30s",')
    done = Skein(".").resume(run.id)
    assert done.status == "passed", (done.problems, done.explain())


def test_an_older_run_has_no_record_and_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = paused(tmp_path, monkeypatch)
    assert run.id is not None
    assert run.dir is not None
    journal = run.dir / "journal.jsonl"
    records = [json.loads(line) for line in journal.read_text().splitlines()]
    assert records[0].pop("steps")
    journal.write_text("".join(json.dumps(r) + "\n" for r in records))
    change(tmp_path, 'outputs={"said": str}', 'outputs={"spoken": str, "said": str}')
    answer = Skein(".").resume(run.id)
    assert not [p for p in answer.problems if p.code == "R003"], answer.explain()


def test_a_rerun_records_the_steps_of_today(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = paused(tmp_path, monkeypatch)
    assert run.id is not None
    change(tmp_path, 'outputs={"said": str}', 'outputs={"spoken": str, "said": str}')
    again = Skein(".").rerun(run.id, "2", stop=Stop.to(2))
    assert again.id is not None
    done = Skein(".").resume(again.id)
    assert not [p for p in done.problems if p.code == "R003"], done.explain()
