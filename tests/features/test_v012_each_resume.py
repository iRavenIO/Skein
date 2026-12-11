"""Stage 11, T11.5: resuming a RUN line of an outline over rows, over bytes, and over a list."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from skein.testing import run_feature
from tests.features.support import feature
from tests.support.resume import cut, records, resume
from tests.support.rows import large_project

RETURN_ITEM = "    THEN take the number 1\n    RETURN {x}\n"


class Source:
    """One kind of source: the feature, the run inputs and the bounds of its passes."""

    def __init__(self, name: str, source: str, subline: str, smaller: str, inputs: Any) -> None:
        self.name, self.source, self.subline, self.smaller = name, source, subline, smaller
        self.inputs = inputs

    def write(self, root: Path, subline: str | None = None) -> Path:
        main = "\n  SCENARIO: Main\n"
        if self.name == "rows":
            main += "    THEN index 2500 test rows\n"
        main += "    RUN [Pass]\n      AS [passes]\n    THEN take the number 2\n      AS [after]\n"
        main += f"\n  SCENARIO OUTLINE: Pass\n{RETURN_ITEM}\n    PER [x] IN {{{self.source}}}\n"
        return feature(root, main + f"      {subline or self.subline}\n      STOP ON FAILURE\n")


ROWS = Source("rows", "index_test_rows.rows", "IN BATCHES OF 1000", "IN BATCHES OF 500", {})
BYTES = Source(
    "bytes", "input.file", "IN CHUNKS OF 1 KB", "IN CHUNKS OF 512 B", {"file": "data/x.bin"}
)
BOUNDS = {
    "rows": [(0, 1000), (1000, 2000), (2000, 2500)],
    "bytes": [(0, 1024), (1024, 2048), (2048, 2500)],
}


@pytest.fixture(params=[ROWS, BYTES], ids=["rows", "bytes"])
def source(request: pytest.FixtureRequest) -> Source:
    kind: Source = request.param
    return kind


def started(tmp_path: Path, source: Source) -> tuple[Path, Any]:
    root = large_project(tmp_path)
    (root / "data/x.bin").write_bytes(bytes(range(250)) * 10)  # 2 500 bytes
    run = run_feature(source.write(root), source.inputs, root=root)
    assert run.status == "passed", run.explain()
    assert bounds(run) == BOUNDS[source.name]
    return root, run


def bounds(run: Any) -> list[tuple[int, int]]:
    return [(item["start"], item["stop"]) for item in run.outputs("passes")["results"]]


def position(run: Any, test: Callable[[dict[str, Any]], bool], nth: int = 1) -> int:
    """The index of the nth record that passes `test`."""
    found = [i for i, record in enumerate(records(run)) if test(record)]
    return found[nth - 1]


def in_pass_2(run: Any) -> int:
    """Keep up to the attempt that started in pass 2: the engine died during it."""
    every = records(run)
    call = position(run, lambda r: r["type"] == "call" and r.get("item") == 1)
    attempt = next(i for i in range(call, len(every)) if every[i]["type"] == "attempt.started")
    assert every[call]["frame"].endswith(".2") and every[attempt]["job_id"]
    return attempt + 1


def test_a_crash_in_pass_2_of_3(tmp_path: Path, source: Source) -> None:
    root, run = started(tmp_path, source)
    kept = cut(run, in_pass_2(run))
    assert kept[-1]["type"] == "attempt.started"
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    assert bounds(resumed) == BOUNDS[source.name]
    assert resumed.outputs("after") == {"n": 2}
    calls = [r for r in records(resumed) if r["type"] == "call"]
    assert [c["item"] for c in calls] == [0, 1, 2]  # pass 2 went on, nothing ran twice


def test_a_crash_between_passes(tmp_path: Path, source: Source) -> None:
    root, run = started(tmp_path, source)
    cut(run, position(run, lambda r: r["type"] == "return") + 1)
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    assert bounds(resumed) == BOUNDS[source.name]


def test_a_crash_after_the_last_pass_before_the_commit(tmp_path: Path, source: Source) -> None:
    root, run = started(tmp_path, source)
    cut(run, position(run, lambda r: r["type"] == "return", 3) + 1)
    assert records(run)[-1]["type"] == "return"
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    assert bounds(resumed) == BOUNDS[source.name]
    commits = [r for r in records(resumed) if r["type"] == "commit" and r["reference"] == "passes"]
    assert len(commits) == 1


def test_a_changed_batch_or_chunk_is_a_plan_change(tmp_path: Path, source: Source) -> None:
    root, run = started(tmp_path, source)
    cut(run, in_pass_2(run))
    source.write(root, source.smaller)
    refused = resume(root, run)
    assert (refused.status, refused.exit_status) == ("invalid", 2)
    forced = resume(root, run, force=True)
    assert forced.status == "passed", forced.explain()
    # The line had started: it keeps the recorded batch or chunk size.
    assert bounds(forced) == BOUNDS[source.name]


def test_a_list_source_resumes_as_before(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    body = (
        "\n  SCENARIO: Main\n    RUN [Pass]\n      AS [passes]\n"
        f"\n  SCENARIO OUTLINE: Pass\n{RETURN_ITEM}\n    PER [x] IN {{input.items}}\n"
        "      STOP ON FAILURE\n"
    )
    path = feature(root, body)
    run = run_feature(path, {"items": ["a", "b", "c"]}, root=root)
    assert run.status == "passed", run.explain()
    first = next(r for r in records(run) if r["type"] == "call")
    assert (first["source"], first["count"]) == ("list", 3)
    cut(run, position(run, lambda r: r["type"] == "return") + 1)
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    passes = resumed.outputs("passes")
    assert passes == {"results": ["a", "b", "c"], "failed": 0, "rejected": None}
