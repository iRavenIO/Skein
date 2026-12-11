"""Stage 13, T13.10: SAMPLE and --sample."""

import random
from pathlib import Path
from typing import Any

from skein import Skein
from skein.cli import main
from skein.testing import plan_feature, run_feature
from tests.support.resume import cut, records, resume
from tests.support.v021 import project, write

BODY = "    THEN work {item}\n      AS [echoed]\n    RETURN {echoed.value}\n"


def outline(subs: str = "") -> str:
    return (
        "  RUN [Each item]\n    AS [passes]\n"
        f"\n  SCENARIO OUTLINE: Each item\n{BODY}\n    PER [item] IN {{input.items}}\n{subs}"
    )


ITEMS = [f"item{k}" for k in range(100)]
EXPECTED = sorted(random.Random(0).sample(range(100), 5))


def results(run: Any) -> list[str]:
    found: list[str] = run.outputs("passes")["results"]
    return found


def test_the_same_five_items_of_a_hundred_on_every_run(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(root, outline("      SAMPLE 5\n"))
    first = run_feature(path, {"items": ITEMS}, root=root)
    second = run_feature(path, {"items": ITEMS}, root=root)
    assert first.status == "passed", first.explain()
    assert results(first) == results(second) == [f"item{k}" for k in EXPECTED]
    items = [r["item"] for r in records(first) if r["type"] == "call" and "item" in r]
    assert items == [0, 1, 2, 3, 4]  # the pass numbers; `at` has the index in the source
    at = [r["at"] for r in records(first) if r["type"] == "call" and "at" in r]
    assert at == EXPECTED


def test_a_sample_larger_than_the_source_runs_everything(tmp_path: Path) -> None:
    root = project(tmp_path)
    run = run_feature(write(root, outline("      SAMPLE 500\n")), {"items": ["a", "b"]}, root=root)
    assert results(run) == ["a", "b"]


def test_the_option_applies_only_where_there_is_no_sample_of_its_own(tmp_path: Path) -> None:
    root = project(tmp_path)
    own = write(root, outline("      SAMPLE 3\n"), "own.feature")
    plain = write(root, outline(), "plain.feature")
    assert len(results(run_feature(own, {"items": ITEMS}, root=root, sample=10))) == 3
    assert len(results(run_feature(plain, {"items": ITEMS}, root=root, sample=10))) == 10
    assert len(results(run_feature(plain, {"items": ITEMS}, root=root))) == 100


def test_the_sample_is_part_of_the_plan_hash(tmp_path: Path) -> None:
    root = project(tmp_path)
    path = write(root, outline())
    sk = Skein(root)
    plain = sk._plan(path, {"items": ITEMS}, sk.registry).plan
    sampled = sk._plan(path, {"items": ITEMS}, sk.registry, sample=5).plan
    assert plain is not None and sampled is not None
    assert plain.sample is None and sampled.sample == 5 and plain.hash != sampled.hash
    assert plan_feature(path, {"items": ITEMS}, root=root) == []


def test_a_sampled_run_resumes_with_its_sample(tmp_path: Path) -> None:
    root = project(tmp_path)
    run = run_feature(write(root, outline()), {"items": ITEMS}, root=root, sample=4)
    assert run.status == "passed", run.explain()
    every = records(run)
    third = next(i for i, r in enumerate(every) if r["type"] == "call" and r.get("item") == 2)
    attempt = next(i for i in range(third, len(every)) if every[i]["type"] == "attempt.started")
    cut(run, attempt + 1)
    resumed = resume(root, run)
    assert resumed.status == "passed", resumed.explain()
    assert results(resumed) == results(run) and len(results(resumed)) == 4


def test_the_command_line_option(tmp_path: Path, monkeypatch: Any, capsys: Any) -> None:
    root = project(tmp_path)
    write(root, outline(), "cli.feature")
    (root / "data").mkdir()
    (root / "data/items.txt").write_text("a\nb\nc\nd\n")
    monkeypatch.chdir(root)
    base = ["run", "features/cli.feature", "--input", "items=data/items.txt"]
    assert main([*base, "--sample", "2"]) == 0
    [journal] = (root / ".runs").glob("*/journal.jsonl")
    calls = [x for x in journal.read_text().splitlines() if '"type": "call"' in x and '"item"' in x]
    assert len(calls) == 2
    assert main([*base, "--sample", "0"]) == 2
    assert "--sample" in capsys.readouterr().out
