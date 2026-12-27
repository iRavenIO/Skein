"""`skein export` and `skein run --export` (docs/11 · skein export)."""

import hashlib
import json
import tarfile
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main

STEPS = '''from skein import File, Folder, Result, then


@then("write {text}", outputs={"file": File, "size": int, "all": list[File], "dir": Folder})
def write(ctx, text):
    """Write files."""
    if text == "bad":
        return Result.failed("bad text")
    folder = ctx.workdir / "parts"
    folder.mkdir()
    for name in ("a.txt", "b.txt"):
        (folder / name).write_text(text + name)
    (ctx.workdir / "out.md").write_text(text)
    files = [File(folder / "a.txt"), File(folder / "b.txt")]
    ctx.log.info("wrote %s", text)
    return Result(0, outputs={
        "file": File(ctx.workdir / "out.md"), "size": len(text), "all": files,
        "dir": Folder.at(folder),
    })
'''
FEATURE = """FLOW: F
  THEN write hello
    AS [r]
  RETURN {r.file} AS [report] AND {r.size} AS [size]
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    project = tmp_path / "project"
    (project / "steps").mkdir(parents=True)
    (project / "steps/s.py").write_text(STEPS)
    (project / "skein.toml").write_text("")
    (project / "f.skein").write_text(FEATURE)
    monkeypatch.chdir(project)
    return project


def tree(folder: Path) -> dict[str, str]:
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file()
    }


def test_row_94_the_returned_values(root: Path) -> None:
    run = Skein(root).run("f.skein")
    assert run.dir is not None
    before = tree(run.dir)
    out = root.parent / "out"
    assert main(["export", "last", str(out)]) == 0
    assert (out / "report.md").read_text() == "hello"
    assert json.loads((out / "returns.json").read_text()) == {"size": 5}
    assert set(tree(out)) == {"report.md", "returns.json"}
    assert tree(run.dir) == before


@pytest.mark.parametrize(
    ("value", "files"),
    [
        ("r.file", {"result.md": "hello"}),
        ("r.size", {"returns.json": '{\n  "result": 5\n}\n'}),
        ("r.all", {"result/a.txt": "helloa.txt", "result/b.txt": "hellob.txt"}),
        ("r.dir", {"result/a.txt": "helloa.txt", "result/b.txt": "hellob.txt"}),
    ],
)
def test_one_value_without_a_name(root: Path, value: str, files: dict[str, str]) -> None:
    text = FEATURE.split("  RETURN")[0] + f"  RETURN {{{value}}}\n"
    (root / "f.skein").write_text(text)
    sk = Skein(root)
    run = sk.run("f.skein")
    assert run.id is not None
    out = root.parent / "out"
    written = sk.export(run.id, out)
    assert {p.relative_to(out).as_posix(): p.read_text() for p in written} == files


def test_every_part(root: Path) -> None:
    run = Skein(root).run("f.skein")
    assert run.dir is not None
    before = tree(run.dir)
    out = root.parent / "out"
    assert main(["export", "last", str(out), "--include", "all"]) == 0
    found = tree(out)
    assert found["journal.jsonl"] == before["journal.jsonl"]
    assert found["plan.json"] == before["plan.json"]
    assert {"outputs/2-r/out.md", "outputs/2-r/a.txt"} <= set(found)
    log = Path(json.loads((run.dir / "run.json").read_text())["log"])
    assert f"logs/{log.name}" in found
    assert any(name.startswith("logs/steps/0001-r/") for name in found)
    assert tree(run.dir) == before
    assert main(["export", "last", str(out), "--include", "all"]) == 2
    assert main(["export", "last", str(out), "--include", "all", "--force"]) == 0
    assert tree(out) == found


def test_an_archive_holds_the_same_tree(root: Path) -> None:
    sk = Skein(root)
    run = sk.run("f.skein")
    assert run.id is not None
    plain, packed = root.parent / "plain", root.parent / "packed"
    sk.export(run.id, plain, include=("all",))
    (archive,) = sk.export(run.id, packed, include=("all",), archive=True)
    assert archive == packed / f"{run.id}.tar.gz"
    with tarfile.open(archive) as tar:
        assert sorted(tar.getnames()) == sorted(tree(plain))
    assert main(["export", run.id, str(packed), "--include", "all", "--archive"]) == 2
    with pytest.raises(ValueError, match="exists"):
        sk.export(run.id, packed, archive=True)


def test_passes_keep_their_files_apart(root: Path) -> None:
    (root / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: Main\n    RUN [Items]\n      AS [all]\n\n"
        "  SCENARIO OUTLINE: Items\n    THEN write {x}\n      AS [r]\n    PER [x] IN {input.xs}\n"
    )
    sk = Skein(root)
    run = sk.run("f.skein", inputs={"xs": ["one", "bad", "two"]})
    assert run.exit_status == 5 and run.id is not None
    out = root.parent / "out"
    sk.export(run.id, out, include=("outputs",))
    texts = [p.read_text() for p in sorted((out / "outputs").rglob("out.md"))]
    assert texts == ["one", "two"]
    assert [p.name for p in (out / "outputs/3-all").iterdir()] == ["rejected.jsonl"]


def test_what_cannot_be_exported(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = root.parent / "out"
    assert main(["export", "last", str(out)]) == 2  # no run yet
    run = Skein(root).run("f.skein")
    assert run.dir is not None
    assert main(["export", "last", str(out), "--include", "files"]) == 2
    assert "files cannot be exported" in capsys.readouterr().err
    assert main(["export", "last", str(run.dir / "out")]) == 2
    assert not out.exists() and not (run.dir / "out").exists()


def test_run_exports_when_it_passed(root: Path) -> None:
    out = root.parent / "out"
    assert main(["run", "f.skein", "--export", str(out)]) == 0
    assert (out / "report.md").read_text() == "hello"
    # A target in use is refused before the run starts.
    runs = len(list((root / ".runs").glob("*/run.json")))
    assert main(["run", "f.skein", "--export", str(out)]) == 2
    assert len(list((root / ".runs").glob("*/run.json"))) == runs
    (root / "f.skein").write_text(FEATURE.replace("hello", "bad"))
    assert main(["run", "f.skein", "--export", str(root.parent / "other")]) == 1
    assert not (root.parent / "other").exists()
