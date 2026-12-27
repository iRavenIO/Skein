"""The extension `.skein` and `skein migrate extension` (docs/11 · Flow files)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.model.controls import Stop

STEP = '''from skein import Result, then

# Used by features/hello.feature.
plan = type("Plan", (), {"feature": 1})


@then("say {x}", outputs={"n": int})
def say(ctx, x):
    """Say, as hello.feature and other.feature do."""
    hello = plan
    assert hello.feature == 1
    return Result(0, outputs={"n": 1})
'''
README = "Run `skein run features/hello.feature`, any `*.feature`, not my.hello.feature.\r\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "project"
    for name in ("steps", "features/deep", ".github", "docs", "node_modules"):
        (root / name).mkdir(parents=True)
    (root / "skein.toml").write_text("")
    (root / "steps/s.py").write_text(STEP)
    text = "FEATURE: F\n  THEN say a\n  THEN say b\n    AS [y]\n"
    for name in ("hello", "deep/two"):
        (root / f"features/{name}.feature").write_text(text)
    (root / "README.md").write_bytes(README.encode())
    (root / ".github/ci.yml").write_text("run: skein run features/deep/two.feature --env .env\n")
    (root / "node_modules/x.md").write_text("hello.feature\n")
    (root / "docs/logo.bin").write_bytes(b"\xff\xfe hello.feature")
    monkeypatch.chdir(root)
    return root


def git(root: Path, *arguments: str) -> str:
    command = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *arguments]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def test_another_extension_is_refused(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    file = root / "features/hello.feature"
    for command in (["run", str(file)], ["plan", str(file)], ["check", str(file)]):
        assert main(command) == 2
        out = "".join(capsys.readouterr())
        assert (
            f"Skein flow files end in .skein; rename {file} "
            "(skein migrate extension does it for a project)" in out
        )
    assert main(["check"]) == 2  # no flows/ yet
    assert "skein migrate flow" in "".join(capsys.readouterr())
    assert main(["check", "features"]) == 2
    assert "skein migrate extension" in "".join(capsys.readouterr())
    assert main(["run", "features/none.feature"]) == 2
    assert "cannot read" in "".join(capsys.readouterr())


@pytest.mark.parametrize("repository", [True, False])
def test_migrate(root: Path, repository: bool, capsys: pytest.CaptureFixture[str]) -> None:
    if repository:
        (root / ".gitignore").write_text("node_modules/\n")
        git(root, "init", "-q")
        git(root, "add", ".")
        git(root, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "x")
        (root / "features/new.feature").write_text("FEATURE: F\n  THEN say a\n")
    assert main(["migrate", "extension"]) == 0
    out = capsys.readouterr().out
    assert "renamed features/deep/two.feature to two.skein" in out
    assert "changed README.md: line 1" in out
    assert sorted(p.suffix for p in (root / "features").rglob("*.*")) == [".skein"] * (
        3 if repository else 2
    )
    assert (root / "README.md").read_bytes() == (
        b"Run `skein run features/hello.skein`, any `*.skein`, not my.hello.feature.\r\n"
    )
    assert "features/deep/two.skein --env" in (root / ".github/ci.yml").read_text()
    step = (root / "steps/s.py").read_text()
    assert "features/hello.skein." in step and "assert hello.feature == 1" in step
    assert "as hello.skein and other.feature do" in step
    assert (root / "node_modules/x.md").read_text() == "hello.feature\n"
    if repository:
        status = git(root, "status", "--porcelain")
        assert "R  features/hello.feature -> features/hello.skein" in status
        assert "?? features/new.skein" in status
    assert main(["migrate", "flow"]) == 0  # the step to 0.6.0
    assert main(["check"]) == 0
    capsys.readouterr()
    assert main(["migrate", "extension", str(root)]) == 0
    assert "nothing to do" in capsys.readouterr().out


def test_migrate_changes_nothing_when_a_name_is_taken(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "features/hello.skein").write_text("mine")
    assert main(["migrate", "extension"]) == 2
    assert "features/hello.feature cannot be renamed" in capsys.readouterr().err
    assert (root / "features/hello.skein").read_text() == "mine"
    assert (root / "features/deep/two.feature").exists()
    assert (root / "README.md").read_bytes() == README.encode()


def test_migrate_needs_a_project(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["migrate", "extension", str(tmp_path / "none")]) == 2
    assert "no skein.toml" in capsys.readouterr().err


def test_runs_of_a_renamed_feature(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A run made under the old name: its records are what an older skein wrote."""
    assert main(["migrate", "extension"]) == 0
    assert main(["migrate", "flow"]) == 0
    new = root / "flows/hello.skein"
    old = new.with_suffix(".feature")
    from skein.api.running import Running
    from skein.planner import plan as planner

    monkey = pytest.MonkeyPatch()
    monkey.setattr(planner, "FEATURE_SUFFIX", ".feature")
    shutil.copy(new, old)
    sk = Skein(root)
    assert isinstance(sk, Running)
    paused = sk.run("flows/hello.feature", stop=Stop.to(2))
    done = sk.run("flows/hello.feature")
    monkey.undo()
    old.unlink()
    assert paused.status == "paused" and paused.id and done.id
    capsys.readouterr()
    assert main(["resume", paused.id]) == 0
    assert "hello.feature is now hello.skein" in capsys.readouterr().out
    assert paused.dir is not None
    assert json.loads((paused.dir / "run.json").read_text())["feature"] == str(old)
    again = Skein(root).rerun(done.id, "3")
    assert again.status == "passed" and again.dir is not None, again.explain()
    assert json.loads((again.dir / "run.json").read_text())["feature"] == str(new)
    assert len(Skein(root).runs_of("flows/hello.skein")) == 3
    new.write_text("FLOW: F\n  THEN shout\n")
    refused = Skein(root).rerun(done.id, "3")
    assert refused.problems[0].location is not None
    assert refused.problems[0].location.file == str(new)


def test_rerun_of_a_run_with_a_broken_run_json(root: Path) -> None:
    assert main(["migrate", "extension"]) == 0
    assert main(["migrate", "flow"]) == 0
    done = Skein(root).run("flows/hello.skein")
    assert done.id is not None and done.dir is not None, done.explain()
    (done.dir / "run.json").write_text("{")
    refused = Skein(root).rerun(done.id, "3")
    assert [p.code for p in refused.problems] == ["R006"]
