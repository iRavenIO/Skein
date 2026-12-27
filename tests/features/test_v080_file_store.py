"""With a folder as the store and the `local` executor, a run leaves the files that 0.7.1 left,
and starts nothing more."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from skein import Skein
from skein.api.stores import Stores
from skein.executors.local import LocalExecutor, LocalHandle
from skein.model.job import StepJob
from skein.testing.switches import CONFIGURED

STEPS = '''from skein import Result, then


@then("work {n}", outputs={"n": str})
def work(ctx, n):
    """Work."""
    (ctx.workdir / "made.txt").write_text(n)
    return Result(0, outputs={"n": n})
'''
FLOW = "FLOW: f\n  THEN work a\n  THEN work b\n    AS [second]\n    ONCE {input.x}\n"
FILES = """
.runs/ID/context/root.json
.runs/ID/journal.jsonl
.runs/ID/plan.json
.runs/ID/run.json
.runs/ID/steps/0001-work/attempt-1/job.json
.runs/ID/steps/0001-work/attempt-1/result.json
.runs/ID/steps/0001-work/attempt-1/step.log
.runs/ID/steps/0001-work/files/made.txt
.runs/ID/steps/0002-second/attempt-1/job.json
.runs/ID/steps/0002-second/attempt-1/result.json
.runs/ID/steps/0002-second/attempt-1/step.log
.runs/ID/steps/0002-second/files/made.txt
.runs/once/HASH.json
flows/f.skein
logs/f/ID.jsonl
skein.toml
steps/s.py
"""


@pytest.mark.own_executor
def test_the_files_of_a_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(Stores, "store_url", property(CONFIGURED))  # whatever the suite's switch
    submitted: list[str] = []
    submit = LocalExecutor.submit

    def counted(self: LocalExecutor, job: StepJob) -> LocalHandle:
        submitted.append(job.step)
        return submit(self, job)

    monkeypatch.setattr(LocalExecutor, "submit", counted)
    for name, text in {"skein.toml": "", "steps/s.py": STEPS, "flows/f.skein": FLOW}.items():
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text(text)
    run = Skein(tmp_path).run("flows/f.skein", {"x": "1"})
    assert run.status == "passed", (run.problems, run.explain())
    assert len(submitted) == 2
    found = [path.relative_to(tmp_path).as_posix() for path in tmp_path.rglob("*")]
    files = [name for name in found if (tmp_path / name).is_file() and "__pycache__" not in name]
    text = "\n".join(files).replace(str(run.id), "ID")
    assert sorted(re.sub(r"once/[0-9a-f]{64}", "once/HASH", text).split()) == FILES.split()
    assert run.dir is not None
    [first, _] = [json.loads(p.read_text()) for p in sorted(run.dir.rglob("job.json"))]
    assert first["options"]["store"] == {"url": f"file://{tmp_path / '.runs'}", "access": "direct"}
    assert first["options"]["project"] == {"mode": "mounted", "snapshot": None, "lock_hash": None}
    assert isinstance(first["options"]["frame"], str)
