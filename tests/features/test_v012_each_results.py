"""Stage 11, T11.6: the results of every outline are capped at max_output_bytes."""

from pathlib import Path

import pytest

from skein.testing import run_feature
from tests.features.support import feature
from tests.support.rows import large_project

KIB = 1024
CAP = 1048576


def each_items(root: Path, pass_lines: str, stop: bool = True) -> Path:
    body = f"""
  SCENARIO: Main
    RUN [Pass]
      AS [passes]

  SCENARIO OUTLINE: Pass
{pass_lines}
    PER [x] IN {{input.items}}
""" + ("      STOP ON FAILURE\n" if stop else "")
    return feature(root, body)


TEXT = "    THEN make 300 KiB of text\n    RETURN {make_text.text}\n"


def test_row_63_passes_of_300_kib_fail_at_pass_4(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    run = run_feature(each_items(root, TEXT), {"items": list(range(6))}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "error"
    size = 4 * (300 * KIB + 2) + 2 + 2 * 3  # four quoted strings, brackets, separators
    assert run.failure.message == (
        f"the results of this outline are {size} bytes, over max_output_bytes ({CAP}); "
        "return a File from each pass"
    )
    passes = [e for e in run.executions if e["attempts"] and e["frame"] != "root"]
    assert len(passes) == 4  # pass 5 never ran


def test_keep_going_does_not_lift_the_cap(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    path = each_items(root, TEXT, stop=False)
    run = run_feature(path, {"items": list(range(6))}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "error"
    assert "over max_output_bytes" in (run.failure.message or "")
    assert not (run.failure.message or "").startswith("pass ")  # not a failed pass


def test_passes_that_return_files_stay_small(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    lines = "    THEN write 300 KiB to a file\n    RETURN {write_to_a_file.file}\n"
    run = run_feature(each_items(root, lines), {"items": list(range(6))}, root=root)
    assert run.status == "passed", run.explain()
    results = run.outputs("passes")["results"]
    assert len(results) == 6 and all(r["root"] == "run" for r in results)


@pytest.mark.parametrize("source", ["rows", "bytes"])
def test_the_cap_applies_to_every_source(tmp_path: Path, source: str) -> None:
    root = large_project(tmp_path)
    (root / "data/x.bin").write_bytes(bytes(6))
    if source == "rows":
        setup, source, sizes = (
            "    THEN index 6 test rows\n",
            "index_test_rows.rows",
            "BATCHES OF 1",
        )
    else:
        setup, source, sizes = "", "input.file", "CHUNKS OF 1 B"
    path = feature(
        root,
        f"\n  SCENARIO: Main\n{setup}    RUN [Pass]\n      AS [passes]\n"
        f"\n  SCENARIO OUTLINE: Pass\n{TEXT}\n    PER [x] IN {{{source}}}\n      IN {sizes}\n"
        "      STOP ON FAILURE\n",
    )
    run = run_feature(path, {"file": "data/x.bin"}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and "over max_output_bytes" in (run.failure.message or "")
