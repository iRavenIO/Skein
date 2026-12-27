"""An input may be anywhere the user can read; Skein never writes there."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main

STEPS = '''from skein import Result, then


@then("size {data:file}", outputs={"size": int}, cache=True)
def size(ctx, data):
    """The size of a file."""
    return Result(0, outputs={"size": len(data.path.read_bytes())})


@then("sizes {data:files}", outputs={"count": int})
def sizes(ctx, data):
    """How many files."""
    return Result(0, outputs={"count": len(data)})


@then("see {value:json}", outputs={"seen": str})
def see(ctx, value):
    """Keep one value."""
    return Result(0, outputs={"seen": str(value)})


@then("measure {part:chunk}", outputs={"size": int})
def measure(ctx, part):
    """The size of a chunk."""
    return Result(0, outputs={"size": part.stop - part.start})
'''
PER = """FLOW: F
  SCENARIO: Main
    RUN [Item]
      AS [items]
  SCENARIO OUTLINE: Item
    {line}
    PER [item] IN {{input.items}}
{sub}"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    (project / "steps").mkdir(parents=True)
    (project / "steps/s.py").write_text(STEPS)
    (project / "skein.toml").write_text("")
    return project


@pytest.fixture
def items(tmp_path: Path) -> Path:
    (tmp_path / "elsewhere").mkdir()
    path = tmp_path / "elsewhere/items.jsonl"
    path.write_text('{"id": "a"}\n{"id": "b"}\n')
    return path


def feature(root: Path, text: str) -> str:
    (root / "f.skein").write_text(text)
    return "f.skein"


@pytest.mark.parametrize(
    "text",
    [
        PER.format(line="THEN see {item.id}", sub=""),
        PER.format(line="THEN measure {item}", sub="      IN CHUNKS OF 1 KB\n"),
        "FLOW: F\n  THEN size {input.items}\n    AS [x]\n",
        "FLOW: F\n  THEN sizes {input.items}\n    AS [x]\n",
        "FLOW: F\n  THEN size ../elsewhere/items.jsonl\n    AS [x]\n",
        "FLOW: F\n  THEN sizes ../elsewhere/*.jsonl\n    AS [x]\n",
    ],
    ids=["rows", "chunks", "file", "files", "literal", "glob"],
)
def test_row_84_a_file_outside_the_project(root: Path, items: Path, text: str) -> None:
    before = (items.read_bytes(), items.stat().st_mtime_ns, sorted(items.parent.iterdir()))
    result = Skein(root).run(feature(root, text), inputs={"items": str(items)})
    assert result.status == "passed", result.explain()
    after = (items.read_bytes(), items.stat().st_mtime_ns, sorted(items.parent.iterdir()))
    assert after == before


def test_a_relative_path_starts_at_the_project_root(root: Path, items: Path) -> None:
    name = feature(root, "FLOW: F\n  THEN size {input.items}\n    AS [x]\n")
    result = Skein(root).run(name, inputs={"items": "../elsewhere/items.jsonl"})
    assert result.outputs("x") == {"size": items.stat().st_size}


@pytest.mark.parametrize(
    "text",
    [
        PER.format(line="THEN see {item.id}", sub=""),
        "FLOW: F\n  THEN size {input.items}\n",
    ],
)
def test_a_missing_input_is_found_before_any_job(
    root: Path,
    items: Path,
    text: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(root)
    name = feature(root, text)
    missing = items.with_name("no.jsonl")
    assert main(["run", name, "--input", f"items={missing}"]) == 2
    shown = capsys.readouterr()
    out = shown.out + shown.err
    assert str(missing) in out and "permissions" in out
    assert "Traceback" not in out
    assert not list(root.glob(".runs/*/journal*"))


def test_an_unreadable_input(root: Path, items: Path) -> None:
    items.chmod(0)
    try:
        name = feature(root, "FLOW: F\n  THEN size {input.items}\n")
        found = Skein(root).run(name, inputs={"items": str(items)})
    finally:
        items.chmod(0o644)
    assert [p.code for p in found.problems] == ["P037"] and found.exit_status == 2
