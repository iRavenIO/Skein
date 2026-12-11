"""A step with a `File` output gives a `File` in its `dry_outputs`: a dry run commits a
reference to the file the step would have made, without making it."""

import dataclasses
from pathlib import Path
from typing import Any

from skein_sample.drivers import GitLab

from skein import File, Result, then
from skein.sdk.contract import step_hash
from skein.sdk.fakes import fake
from skein.testing import run_feature
from tests.features.support import copy_sample, feature, local_steps

STEPS = '''from skein import File, Result, then


@then(
    "write the report {name}",
    drivers={"gitlab": ["post_note"]},
    outputs={"file": File, "count": int},
    dry_outputs={"file": File("report.md"), "count": 0},
)
def write_report(ctx, name):
    """Write a report (the capability is not read-only, so a dry run skips it)."""
    path = ctx.workdir / name
    path.write_text("report")
    ctx.drivers.gitlab.post_note(1, "x")
    return Result(0, outputs={"file": File(path), "count": 1})


@then("read the report {f:file}", outputs={"size": int})
def read_report(ctx, f):
    """Read a file (read-only: a dry run executes it)."""
    return Result(0, outputs={"size": len(f.read_bytes())})
'''


def project(tmp_path: Path) -> Path:
    root = copy_sample(tmp_path)
    local_steps(root, STEPS)
    return root


def test_the_step_hash_and_the_definition_accept_a_file_in_dry_outputs() -> None:
    @then("make a report", outputs={"file": File}, dry_outputs={"file": File("report.md")})
    def make_report(ctx: Any) -> Result:
        """Make a report."""
        return Result(0)

    definition = make_report.to_def()
    assert definition.dry_outputs == {"file": File("report.md")}
    assert len(step_hash(definition)) == 64
    other = dataclasses.replace(definition, dry_outputs={"file": File("other.md")})
    assert step_hash(other) != step_hash(definition)


def test_a_dry_run_commits_a_reference_to_the_file_it_did_not_make(tmp_path: Path) -> None:
    root = project(tmp_path)
    gitlab: Any = fake(GitLab, answers={"post_note": True})
    path = feature(root, "  SCENARIO: Main\n    THEN write the report out.md\n      AS [w]\n")
    run = run_feature(path, drivers={"gitlab": gitlab}, root=root, dry_run=True)
    assert run.status == "passed", run.explain()
    assert gitlab.calls == []
    outputs = run.outputs("w")
    assert outputs["count"] == 0
    assert outputs["file"] == {"$file": "steps/0001-w/files/report.md", "root": "run"}
    assert run.dir is not None and not (run.dir / outputs["file"]["$file"]).exists()


def test_a_real_run_ignores_the_dry_outputs(tmp_path: Path) -> None:
    root = project(tmp_path)
    gitlab: Any = fake(GitLab, answers={"post_note": True})
    path = feature(
        root,
        "  SCENARIO: Main\n    THEN write the report out.md\n      AS [w]\n"
        "    THEN read the report {w.file}\n      AS [r]\n",
    )
    run = run_feature(path, drivers={"gitlab": gitlab}, root=root)
    assert run.status == "passed", run.explain()
    assert run.outputs("w")["count"] == 1 and run.outputs("r") == {"size": 6}


def test_the_wiki_page_shows_a_file_in_dry_outputs() -> None:
    from skein.wiki.pages import _plain

    assert _plain(File("report.md")) == {"$file": "report.md"}


ROWS_STEPS = '''from skein import File, Result, Rows, then


@then(
    "index the data {name}",
    drivers={"gitlab": ["post_note"]},
    outputs={"rows": Rows, "count": int},
    dry_outputs={
        "rows": Rows(
            source="rows.jsonl",
            index=File("rows.jsonl.idx"),
            count=0,
            format="jsonl",
            size=0,
            mtime_ns=0,
            sha256="",
        ),
        "count": 0,
    },
)
def index_data(ctx, name):
    """Index something (the capability is not read-only, so a dry run skips it)."""
    ctx.drivers.gitlab.post_note(1, "x")
    raise AssertionError("a dry run does not run this")
'''


def test_a_dry_run_commits_a_rows_value_with_no_rows_for_an_outline_to_run(tmp_path: Path) -> None:
    root = copy_sample(tmp_path)
    local_steps(root, ROWS_STEPS + STEPS.split("from skein import File, Result, then", 1)[1])
    gitlab: Any = fake(GitLab, answers={"post_note": True})
    path = feature(
        root,
        "  SCENARIO: Main\n    THEN index the data x\n      AS [i]\n"
        "    RUN [Each row]\n      AS [r]\n"
        "  SCENARIO OUTLINE: Each row\n    THEN index the data y\n    PER [row] IN {i.rows}\n",
    )
    run = run_feature(path, drivers={"gitlab": gitlab}, root=root, dry_run=True)
    assert run.status == "passed", run.explain()
    rows = run.outputs("i")["rows"]
    assert rows["count"] == 0 and rows["$type"] == "Rows"
    assert rows["index"] == {"$file": "steps/0001-i/files/rows.jsonl.idx", "root": "run"}
    assert rows["source"] == "steps/0001-i/files/rows.jsonl" and rows["root"] == "run"
    assert run.outputs("r")["results"] == [] and gitlab.calls == []
