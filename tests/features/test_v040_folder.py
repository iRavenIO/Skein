"""A step takes a whole folder: `{dataset:folder}` (docs/05 · Parameter types)."""

import os
from pathlib import Path

import pytest

from skein import Skein
from skein.api import Run

STEPS = '''from skein import Folder, Result, then


@then("count {dataset:folder}", outputs={"count": int, "names": list[str]}, cache=True)
def count(ctx, dataset):
    """Count the files of a folder."""
    names = [(dataset.path / name).read_text() for name in dataset.files]
    return Result(0, outputs={"count": len(names), "names": list(dataset.files)})


@then("make files", outputs={"dataset": Folder, "again": list[str]}, cache=True)
def make(ctx):
    """Write a folder."""
    out = ctx.workdir / "set"
    (out / "deep").mkdir(parents=True, exist_ok=True)
    (out / "deep/a.txt").write_text("a")
    return Result(0, outputs={"dataset": Folder.at(out), "again": []})


@then("return a wrong folder", outputs={"dataset": Folder})
def wrong(ctx):
    """Return a folder of somewhere else."""
    return Result(0, outputs={"dataset": Folder.at(ctx.workdir.parent)})
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / "steps").mkdir(parents=True)
    (project / "steps/s.py").write_text(STEPS)
    (project / "skein.toml").write_text("")
    for folder in (tmp_path / "outside", project / "inside"):
        folder.mkdir()
        (folder / "a.txt").write_text("a")
        (folder / "b.txt").write_text("b")
    return project


def run(root: Path, line: str = "count {input.data}", data: str | None = None) -> Run:
    (root / "f.skein").write_text(f"FLOW: F\n  THEN {line}\n    AS [x]\n")
    return Skein(root).run("f.skein", inputs={"data": data or str(root.parent / "outside")})


def cached(found: Run) -> bool:
    assert found.status == "passed", found.explain()
    return bool(found.executions[0]["attempts"][0]["result"].get("cached"))


@pytest.mark.parametrize("line", ["count {input.data}", "count inside", "count ../outside"])
def test_row_86_a_step_gets_the_files_of_a_folder(root: Path, line: str) -> None:
    found = run(root, line)
    assert found.status == "passed", found.explain()
    assert found.outputs("x") == {"count": 2, "names": ["a.txt", "b.txt"]}


@pytest.mark.own_executor
def test_the_cache_follows_the_content_of_the_folder(root: Path) -> None:
    data = root.parent / "outside"
    assert not cached(run(root))
    os.utime(data / "a.txt", ns=(1, 1))
    assert cached(run(root))
    (data / ".hidden").write_text("not listed")
    assert cached(run(root))
    (data / "c.txt").write_text("c")
    assert not cached(run(root))
    (data / "c.txt").write_text("d")
    assert not cached(run(root))
    (data / "c.txt").rename(data / "e.txt")
    assert not cached(run(root))


@pytest.mark.parametrize("name", ["missing", "outside/a.txt"])
def test_a_path_that_is_no_folder(root: Path, name: str) -> None:
    found = run(root, data=str(root.parent / name))
    assert [p.code for p in found.problems] == ["P037"] and found.exit_status == 2


def test_a_file_parameter_takes_no_folder(root: Path) -> None:
    steps = root / "steps/s.py"
    steps.write_text(steps.read_text().replace("{dataset:folder}", "{dataset:file}"))
    assert [p.code for p in run(root).problems] == ["P037"]


def test_a_step_can_make_a_folder(root: Path) -> None:
    (root / "f.skein").write_text(
        "FLOW: F\n  THEN make files\n    AS [made]\n  THEN count {made.dataset}\n    AS [x]\n"
    )
    for _ in range(2):  # a Folder output is not cached
        found = Skein(root).run("f.skein")
        assert found.status == "passed", found.explain()
        assert found.outputs("x") == {"count": 1, "names": ["deep/a.txt"]}
        assert found.outputs("made")["dataset"]["root"] == "run"
        assert not found.executions[0]["attempts"][0]["result"].get("cached")


def test_a_folder_output_must_be_in_the_workdir(root: Path) -> None:
    found = run(root, "return a wrong folder")
    assert found.failure is not None and "workdir" in found.failure.message


def test_a_file_output_is_no_folder(root: Path) -> None:
    steps = root / "steps/s.py"
    steps.write_text(
        steps.read_text()
        + '\n\nfrom skein import File\n\n\n@then("one file", outputs={"f": File})\n'
        'def one(ctx):\n    """A file."""\n    path = ctx.workdir / "x"\n'
        '    path.write_text("x")\n    return Result(0, outputs={"f": File(path)})\n'
    )
    (root / "f.skein").write_text(
        "FLOW: F\n  THEN one file\n    AS [made]\n  THEN count {made.f}\n    AS [x]\n"
    )
    assert "D004" in {p.code for p in Skein(root).run("f.skein").problems}
