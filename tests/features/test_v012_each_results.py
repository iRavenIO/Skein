"""Stage 11, T11.6: the results of every Each line are capped at max_output_bytes."""

from pathlib import Path

import pytest

from skein.testing import run_feature
from tests.features.support import feature
from tests.support.rows import large_project

KIB = 1024
CAP = 1048576


def each_items(root: Path, pass_lines: str, extra: str = "") -> Path:
    body = f"""
  Scenario: Main
    Each x in {{input.items}} run "Pass"
      As: passes
{extra}
  Scenario: Pass
{pass_lines}"""
    return feature(root, body)


TEXT = "    Then make 300 KiB of text\n    Return {make_text.text}\n"


def test_row_63_passes_of_300_kib_fail_at_pass_4(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    run = run_feature(each_items(root, TEXT), {"items": list(range(6))}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "error"
    size = 4 * (300 * KIB + 2) + 2 + 2 * 3  # four quoted strings, brackets, separators
    assert run.failure.message == (
        f"the results of this Each line are {size} bytes, over max_output_bytes ({CAP}); "
        "return a File from each pass"
    )
    passes = [e for e in run.executions if e["attempts"] and e["frame"] != "root"]
    assert len(passes) == 4  # pass 5 never ran


def test_keep_going_does_not_lift_the_cap(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    path = each_items(root, TEXT, "      Keep going\n")
    run = run_feature(path, {"items": list(range(6))}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and run.failure.reason == "error"
    assert "over max_output_bytes" in (run.failure.message or "")
    assert not (run.failure.message or "").startswith("pass ")  # not a failed pass


def test_passes_that_return_files_stay_small(tmp_path: Path) -> None:
    root = large_project(tmp_path)
    lines = "    Then write 300 KiB to a file\n    Return {write_to_a_file.file}\n"
    run = run_feature(each_items(root, lines), {"items": list(range(6))}, root=root)
    assert run.status == "passed", run.explain()
    results = run.outputs("passes")["results"]
    assert len(results) == 6 and all(r["root"] == "run" for r in results)


@pytest.mark.parametrize("source", ["rows", "bytes"])
def test_the_cap_applies_to_every_source(tmp_path: Path, source: str) -> None:
    root = large_project(tmp_path)
    (root / "data/x.bin").write_bytes(bytes(6))
    if source == "rows":
        main = (
            '    Then index 6 test rows\n    Each x in {index_test_rows.rows} run "Pass"\n'
            "      As: passes\n      In batches of 1\n"
        )
    else:
        main = '    Each x in {input.file} run "Pass"\n      As: passes\n      In chunks of 1 B\n'
    path = feature(root, "\n  Scenario: Main\n" + main + "\n  Scenario: Pass\n" + TEXT)
    run = run_feature(path, {"file": "data/x.bin"}, root=root)
    assert run.status == "failed"
    assert run.failure is not None and "over max_output_bytes" in (run.failure.message or "")
