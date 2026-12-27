"""Local input files for a line whose worker shares no folder with the engine (docs/16 · Input
files)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.results import Run
from skein.cli import main
from skein.storage.store import DirectoryStore
from skein.testing.stores import MemoryRoot, MemoryStore

pytestmark = pytest.mark.own_executor  # where a line runs is what these tests are about

URL = "memory://staging"
TOML = f"""[store]
url = "{URL}"
[executors]
order = ["near", "far"]
[executors.near]
type = "local"
[executors.far]
type = "remote-test"
offers = ["gpu"]
"""
STEPS = '''from pathlib import Path

from skein import Chunk, File, Folder, Result, Rows, then


@then("read {data:file}", outputs={"name": str, "text": str, "there": bool})
def read(ctx, data: File):
    """Read a file. `there`: whether the original can be seen under its own path."""
    text = data.path.read_text()
    there = "outside" in str(data.path)
    return Result(0, outputs={"name": data.path.name, "text": text, "there": there})


@then("list {data:folder}", outputs={"files": list})
def names(ctx, data: Folder):
    """List a folder."""
    found = [f"{f}={(data.path / f).read_text()}" for f in data.files]
    return Result(0, outputs={"files": found})


@then("count {part:chunk}", outputs={"bytes": int})
def count(ctx, part: Chunk):
    """Count the bytes of a part."""
    with open(part.source, "rb") as stream:
        stream.seek(part.start)
        return Result(0, outputs={"bytes": len(stream.read(part.stop - part.start))})


@then("take {row:json}", outputs={"row": dict})
def take(ctx, row):
    """Take a row."""
    return Result(0, outputs={"row": row})


@then("size of {data:file}", outputs={"n": int})
def size(ctx, data: File):
    """The size of a file."""
    return Result(0, outputs={"n": data.path.stat().st_size})


@then("change {data:file}", outputs={"ok": bool})
def change(ctx, data: File):
    """Change the file of the user."""
    data.path.write_text("changed")
    return Result(0, outputs={"ok": True})


@then("when {data:file}", outputs={"at": int})
def when(ctx, data: File):
    """The time in the file system."""
    return Result(0, outputs={"at": data.path.stat().st_mtime_ns})


@then("list times in {data:folder}", outputs={"at": list})
def times(ctx, data: Folder):
    """The times of the files of a folder."""
    return Result(0, outputs={"at": [(data.path / f).stat().st_mtime_ns for f in data.files]})
'''


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    folder = tmp_path / "outside"
    (folder / "many" / "deep").mkdir(parents=True)
    (folder / "words.txt").write_text("a word")
    (folder / "many" / "one.txt").write_text("1")
    (folder / "many" / "deep" / "two.txt").write_text("2")
    (folder / "rows.csv").write_text("name\nada\nbob\n")
    return folder


@pytest.fixture
def remote(tmp_path: Path, outside: Path, monkeypatch: pytest.MonkeyPatch) -> MemoryRoot:
    MemoryStore.roots.pop(URL, None)
    root = tmp_path / "project"
    for name, text in {"skein.toml": TOML, "steps/s.py": STEPS}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    (root / "flows").mkdir()
    monkeypatch.chdir(root)
    return MemoryStore.root(URL)


def flow(text: str) -> None:
    Path("flows/f.skein").write_text(f"FLOW: f\n{text}")


def go(**inputs: Any) -> Run:
    run = Skein(".").run("flows/f.skein", {k: str(v) for k, v in inputs.items()})
    assert run.status == "passed", (run.problems, run.explain())
    return run


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def job(run: Run, line: str) -> dict[str, Any]:
    assert run.dir is not None
    [path] = sorted(run.dir.glob(f"steps/*-{line}/attempt-1/job.json"))
    found: dict[str, Any] = json.loads(path.read_text())
    return found


def puts(remote: MemoryRoot) -> list[str]:
    return [key for key in remote.objects if key.startswith("inputs/")]


READ = "  THEN read {input.data}\n    REQUIRES [gpu]\n    AS [far]\n  RETURN {far.text}\n"


def test_a_file_is_put_into_the_store_under_its_hash(remote: MemoryRoot, outside: Path) -> None:
    flow(READ)
    run = go(data=outside / "words.txt")
    key = f"inputs/{digest('a word')}"
    assert remote.objects[key] == b"a word" and puts(remote) == [key]
    made = job(run, "far")
    assert made["params"]["data"] == {"$file": key, "root": "store", "name": "words.txt"}
    assert key in made["inputs"]
    assert run.outputs("far") == {"name": "words.txt", "text": "a word", "there": False}


def test_an_object_that_is_there_is_not_sent_again(
    remote: MemoryRoot, outside: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow(READ)
    go(data=outside / "words.txt")
    sent: list[str] = []
    upload = MemoryRoot.upload

    def note(self: MemoryRoot, path: Path, key: str) -> None:
        sent.append(key)
        upload(self, path, key)

    monkeypatch.setattr(MemoryRoot, "upload", note)
    (outside / "copy.txt").write_text("a word")
    go(data=outside / "copy.txt")
    assert sent and not [key for key in sent if key.startswith("inputs/")]


def test_a_line_beside_the_engine_reads_the_original(remote: MemoryRoot, outside: Path) -> None:
    flow("  THEN read {input.data}\n    AS [near]\n" + READ)
    run = go(data=outside / "words.txt")
    data = job(run, "near")["params"]["data"]
    assert data == {"$file": str(outside / "words.txt"), "root": "abs"}
    assert run.outputs("near")["text"] == run.outputs("far")["text"] == "a word"


def test_nothing_is_sent_for_lines_beside_the_engine(remote: MemoryRoot, outside: Path) -> None:
    flow("  THEN read {input.data}\n    AS [near]\n")
    run = go(data=outside / "words.txt")
    assert puts(remote) == [] and run.dir is not None and not (run.dir / "staging").exists()


def test_a_file_of_the_project_that_git_ignores(remote: MemoryRoot) -> None:
    flow("  THEN read data/x.txt\n    REQUIRES [gpu]\n    AS [far]\n")
    Path(".gitignore").write_text("data/\n")
    Path("data").mkdir()
    Path("data/x.txt").write_text("mine")
    assert go().outputs("far")["text"] == "mine"


def test_a_folder_is_sent_file_by_file(remote: MemoryRoot, outside: Path) -> None:
    flow("  THEN list {input.data}\n    REQUIRES [gpu]\n    AS [far]\n")
    run = go(data=outside / "many")
    value = job(run, "far")["params"]["data"]
    assert (value["root"], value["name"]) == ("store", "many")
    assert puts(remote) == [f"{value['$folder']}/deep/two.txt", f"{value['$folder']}/one.txt"]
    assert run.outputs("far") == {"files": ["deep/two.txt=2", "one.txt=1"]}


def test_a_list_file_is_indexed_there(remote: MemoryRoot, outside: Path) -> None:
    flow(
        "  REQUIRES [gpu]\n  RUN [Rows]\n    AS [all]\n"
        "\n  SCENARIO OUTLINE: Rows\n    THEN take {row}\n      AS [t]\n    RETURN {t.row}\n"
        "    PER [row] IN {input.data}\n"
    )
    run = go(data=outside / "rows.csv")
    assert puts(remote) == [f"inputs/{digest((outside / 'rows.csv').read_text())}"]
    assert run.dir is not None
    text = "".join(p.read_text() for p in run.dir.glob("steps/*/attempt-1/result.json"))
    assert '"ada"' in text and '"bob"' in text


def test_the_parts_of_a_file(
    remote: MemoryRoot, outside: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Where the file system clones for free, the clone goes with the run instead (T11.4).
    monkeypatch.setattr(DirectoryStore, "clone", lambda self, path, to: None)
    flow(
        "  RUN [Parts]\n    AS [all]\n"
        "\n  SCENARIO OUTLINE: Parts\n    THEN count {part}\n      REQUIRES [gpu]\n      AS [c]\n"
        "    THEN count {part}\n      AS [d]\n    RETURN {c.bytes}\n"
        "    PER [part] IN {input.data}\n      IN CHUNKS OF 4 B\n"
    )
    run = go(data=outside / "words.txt")
    assert run.dir is not None
    jobs = [json.loads(p.read_text()) for p in run.dir.glob("steps/*-c/attempt-1/job.json")]
    key = f"inputs/{digest('a word')}"
    assert {j["params"]["part"]["source"] for j in jobs} == {key} and len(jobs) == 2
    assert puts(remote) == [key]
    beside = [json.loads(p.read_text()) for p in run.dir.glob("steps/*-d/attempt-1/job.json")]
    assert {j["params"]["part"]["root"] for j in beside} == {"abs"}


def test_a_path_that_a_pass_gets_is_sent_when_it_is_read(remote: MemoryRoot, outside: Path) -> None:
    flow(
        "  RUN [Files]\n    AS [all]\n"
        "\n  SCENARIO OUTLINE: Files\n    THEN size of {file}\n      REQUIRES [gpu]\n      AS [s]\n"
        "    RETURN {s.n}\n    PER [file] IN {input.files}\n"
    )
    files = [str(outside / "words.txt"), str(outside / "rows.csv")]
    run = Skein(".").run("flows/f.skein", {"files": files})
    assert run.status == "passed", run.explain()
    assert len(puts(remote)) == 2


def test_every_line_reads_what_was_there_at_the_start(remote: MemoryRoot, outside: Path) -> None:
    flow(
        READ.replace("  RETURN {far.text}\n", "")
        + "  THEN change {input.data}\n"
        + READ.replace("[far]", "[again]").replace("{far.", "{again.")
    )
    run = Skein(".").run("flows/f.skein", {"data": str(outside / "words.txt")})
    assert run.outputs("again")["text"] == "a word", run.explain()


def test_a_line_elsewhere_changes_only_its_copy(remote: MemoryRoot, outside: Path) -> None:
    flow("  THEN change {input.data}\n    REQUIRES [gpu]\n    AS [first]\n" + READ)
    run = go(data=outside / "words.txt")
    assert (outside / "words.txt").read_text() == "a word"
    assert run.outputs("far")["text"] == "a word"  # nor has the next line that change
    assert "inputs_changed" not in json.loads(remote.objects[f"{run.id}/run.json"])


def test_the_same_input_gives_the_same_values(remote: MemoryRoot, outside: Path) -> None:
    flow(
        "  THEN when {input.data}\n    REQUIRES [gpu]\n    AS [one]\n"
        "  THEN list times in {input.many}\n    REQUIRES [gpu]\n    AS [folder]\n"
    )
    first, second = (go(data=outside / "words.txt", many=outside / "many") for _ in range(2))
    assert first.outputs("one") == second.outputs("one")
    assert first.outputs("folder") == second.outputs("folder")


def test_a_file_that_is_not_there_fails_its_line(remote: MemoryRoot, tmp_path: Path) -> None:
    flow("  THEN read gone.txt\n    REQUIRES [gpu]\n")
    run = Skein(".").run("flows/f.skein")
    assert run.status == "failed"
    assert run.failure is not None and "existing file" in (run.failure.message or "")


def test_a_store_that_refuses_an_input(
    remote: MemoryRoot, outside: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    flow(READ)
    remote.fail_next_put = "inputs/"
    assert main(["run", "flows/f.skein", "--input", f"data={outside / 'words.txt'}"]) == 4
    assert "an input cannot be put into the run store" in capsys.readouterr().out


def test_the_plan_names_what_will_be_sent(
    remote: MemoryRoot, outside: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    flow(
        "  THEN list {input.data}\n    REQUIRES [gpu]\n    AS [far]\n"
        "  THEN read own.txt\n    REQUIRES [gpu]\n  THEN read near.txt\n    AS [near]\n"
    )
    Path("own.txt").write_text("own")
    Path("near.txt").write_text("near")
    assert main(["plan", "flows/f.skein", "--input", f"data={outside / 'many'}"]) == 0
    printed = capsys.readouterr().out
    assert f"Inputs to stage: path | bytes\n{outside / 'many'} | 2\nown.txt | 3\n" in printed
    assert "near.txt |" not in printed and puts(remote) == []


def test_a_uri_is_left_to_its_reader(remote: MemoryRoot) -> None:
    from skein.storage.staging import staged_in

    assert list(staged_in({"$file": "s3://b/x", "root": "uri"})) == []


@pytest.mark.parametrize("name", ["../x", "a/b", "..", ""])
def test_a_place_never_leaves_its_folder(name: str) -> None:
    from skein.storage.paths import staged_place

    value = {"$file": f"inputs/{'0' * 64}", "root": "store", "name": name}
    if name:
        with pytest.raises(ValueError, match="not an input"):
            staged_place(value, "$file")
    with pytest.raises(ValueError, match="not an input"):
        staged_place({"$file": "inputs/../../etc", "root": "store"}, "$file")
