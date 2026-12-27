"""An input that changed while the run went on (docs/09 · Inputs stay unchanged)."""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.model.controls import Stop
from tests.support.sources import MemSource, register

STEPS = '''import os
from pathlib import Path

from skein import File, Folder, Result, then


@then("read {file:file}", outputs={"size": int})
def read(ctx, file):
    """Read."""
    return Result(0, outputs={"size": Path(file.path).stat().st_size})


@then("append to {file:file}")
def append(ctx, file):
    """Append."""
    with open(file.path, "a") as out:
        out.write("more")
    return Result(0)


@then("touch {file:file}")
def touch(ctx, file):
    """Touch."""
    os.utime(file.path, (1, 1))
    return Result(0)


@then("edit {folder:folder}")
def edit(ctx, folder):
    """Change one file of the folder, add one and remove one."""
    root = Path(folder.path)
    (root / "a.txt").write_text("new")
    (root / "new.txt").write_text("new")
    (root / "gone.txt").unlink()
    return Result(0)


@then("pass {file:file}")
def pass_by(ctx, file):
    """Do nothing with it."""
    return Result(0)


@then("refuse")
def refuse(ctx):
    """Fail."""
    return Result(1, message="no")
'''


@pytest.fixture
def root(tmp_path: Path) -> Path:
    for name in ("steps", "flows", "data"):
        (tmp_path / name).mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    for name in ("a", "gone", "same"):
        (tmp_path / f"data/{name}.txt").write_text("text")
    return tmp_path


def run(root: Path, *lines: str, path: str = "data/a.txt", **options: Any) -> Any:
    body = "".join(f"  THEN {line}\n" for line in lines)
    (root / "flows/f.skein").write_text("FLOW: F\n" + body)
    return Skein(root).run("flows/f.skein", inputs={"file": path}, **options)


def data(done: Any) -> dict[str, Any]:
    found: dict[str, Any] = json.loads((done.dir / "run.json").read_text())
    return found


@pytest.mark.own_executor  # a job elsewhere changes only its copy of an input
def test_row_102_an_appended_input_fails_the_run(root: Path) -> None:
    done = run(root, "read {input.file}", "append to {input.file}", "pass data/same.txt")
    assert (done.status, done.exit_status) == ("failed", 1)
    assert done.failure.reason == "input_changed"
    assert "data/a.txt was changed" in done.failure.message
    assert "append, line 3" in done.failure.message
    (change,) = data(done)["inputs_changed"]
    assert change["path"] == str(root / "data/a.txt") and change["change"] == "changed"
    journal = (done.dir / "journal.jsonl").read_text().splitlines()
    assert json.loads(journal[-1])["status"] == "failed"


@pytest.mark.own_executor  # a job elsewhere changes only its copy of an input
def test_warn_keeps_the_status(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from skein.cli import main

    (root / "skein.toml").write_text('[skein]\ninput_changed = "warn"\n')
    done = run(root, "append to {input.file}")
    assert (done.status, done.exit_status) == ("passed", 0)
    assert len(data(done)["inputs_changed"]) == 1
    monkeypatch.chdir(root)
    code = main(["run", "flows/f.skein", "--input", "file=data/a.txt"])
    assert code == 0 and "data/a.txt was changed" in "".join(capsys.readouterr())
    (root / "skein.toml").write_text('[skein]\ninput_changed = "no"\n')
    assert [p.code for p in Skein(root).problems] == ["C002"]


@pytest.mark.parametrize("line", ["read {input.file}", "touch {input.file}"])
def test_the_same_content_is_no_change(root: Path, line: str) -> None:
    done = run(root, line)
    assert done.status == "passed", done.explain()
    assert "inputs_changed" not in data(done)


def test_a_file_the_feature_names_may_be_written(root: Path) -> None:
    assert run(root, "append to data/a.txt").status == "passed"


@pytest.mark.own_executor  # a job elsewhere changes only its copy of an input
def test_each_file_of_a_folder(root: Path) -> None:
    done = run(root, "edit {input.file}", path="data")
    changes = {Path(c["path"]).name: c["change"] for c in data(done)["inputs_changed"]}
    assert changes == {"a.txt": "changed", "new.txt": "added", "gone.txt": "removed"}


@pytest.mark.own_executor  # a job elsewhere changes only its copy of an input
def test_a_failed_run_keeps_its_failure(root: Path) -> None:
    done = run(root, "append to {input.file}", "refuse")
    assert done.status == "failed" and done.failure.reason != "input_changed"
    assert len(data(done)["inputs_changed"]) == 1


@pytest.mark.own_executor  # a job elsewhere changes only its copy of an input
def test_a_paused_run_and_resume(root: Path) -> None:
    paused = run(root, "read {input.file}", "pass data/same.txt", stop=Stop.to(2))
    assert paused.status == "paused"
    (root / "data/a.txt").write_text("other text")
    done = Skein(root).resume(paused.id)
    assert done.failure is not None and done.failure.reason == "input_changed"
    stopped = run(root, "append to {input.file}", "pass data/same.txt", stop=Stop.to(2))
    assert (stopped.status, stopped.failure.reason) == ("failed", "input_changed")


def test_a_dry_run_compares_nothing(root: Path) -> None:
    done = run(root, "append to {input.file}", dry_run=True)
    assert not (done.dir / "inputs.json").exists()


class Moving(MemSource):
    """Its objects are other ones each time they are asked for."""

    def fingerprint(self, uri: str, settings: Mapping[str, Any]) -> str:
        return super().fingerprint(uri, settings) + str(len(self.calls))


@pytest.mark.parametrize(("kind", "changed"), [(MemSource, []), (Moving, ["mem://a.txt"])])
def test_a_uri(
    root: Path, monkeypatch: pytest.MonkeyPatch, kind: type[MemSource], changed: list[str]
) -> None:
    register(monkeypatch, kind({"mem://a.txt": "one"}))
    done = run(root, "pass {input.file}", path="mem://a.txt")
    assert done.status == ("failed" if changed else "passed"), done.explain()
    assert [c["path"] for c in data(done).get("inputs_changed", [])] == changed


def test_a_uri_that_cannot_be_asked_again(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    plugin = MemSource({"mem://a.txt": "one"})
    register(monkeypatch, plugin)
    monkeypatch.setattr(plugin, "exists", lambda uri, settings: len(plugin.calls) < 1, raising=True)
    done = run(root, "pass {input.file}", path="mem://a.txt")
    assert done.status == "passed" and "inputs_changed" not in data(done)
