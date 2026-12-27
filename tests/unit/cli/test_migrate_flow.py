"""The keyword `FLOW:`, the folder `flows/` and `skein migrate flow` (docs/11 · Flow files)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from tests.support.old_runs import copy_project, run_with_status

STEP = '''from skein import Result, then

FEATURE = "FEATURE: G\\n  THEN say a\\n"
folder = root / "features"


@then("say {x}", outputs={"n": int})
def say(ctx, x):
    """Say, as features/hello.skein does. A FEATURE is not a feature."""
    return Result(0, outputs={"n": 1})
'''.replace("folder = root", 'root = __import__("pathlib").Path("x")\nfolder = root')
README = """Run `skein run features/hello.skein`; see `features/` and `features/deep/two.skein`.
All: `skein run features --all`, `skein check features`. The features stay.
The site https://example.com/features/hello.skein and features/other.md stay.

```gherkin
FEATURE: Hello
```
"""
OLD = "# FEATURE: a comment\n\nFEATURE: FEATURE: twice\n  A FEATURE: in the text\n  THEN say a\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "project"
    for name in ("steps", "features/deep", "data"):
        (root / name).mkdir(parents=True)
    (root / "skein.toml").write_text(
        '[skein]\nfeatures = "features/"  # here\nlog_level = "info"\n'
    )
    (root / "steps/s.py").write_text(STEP)
    for name in ("hello", "deep/two"):
        (root / f"features/{name}.skein").write_text(OLD)
    (root / "README.md").write_text(README)
    (root / "data/rows.csv").write_text("features/hello.skein,FEATURE: x\n")
    (root / "skein.lock").write_text('["features/hello.skein"]\n')
    monkeypatch.chdir(root)
    return root


def git(root: Path, *arguments: str) -> str:
    command = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *arguments]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def test_the_old_forms_are_refused(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """One form of the language: the messages name the command that changes a project."""
    assert main(["check"]) == 2
    said = "".join(capsys.readouterr())
    assert "skein.features" in said and "skein migrate flow" in said
    (root / "skein.toml").write_text("")
    assert main(["check"]) == 2  # no flows/ here, but a features/
    assert "skein migrate flow" in "".join(capsys.readouterr())
    problem = Skein(root).plan("features/hello.skein").problems[0]
    assert problem.code == "S063" and "FLOW: <name>" in problem.message
    assert "skein migrate flow" in (problem.hint or "")


@pytest.mark.parametrize("repository", [True, False])
def test_migrate(root: Path, repository: bool, capsys: pytest.CaptureFixture[str]) -> None:
    if repository:
        git(root, "init", "-q")
        git(root, "add", ".")
        git(root, "-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", "x")
        (root / "features/new.skein").write_text("FEATURE: N\n  THEN say a\n")
    assert main(["migrate", "flow"]) == 0
    out = capsys.readouterr().out
    assert "changed features/hello.skein: line 3" in out
    assert "renamed features/ to flows/" in out
    assert not (root / "features").exists()
    assert (root / "flows/deep/two.skein").read_text() == OLD.replace("\n\nFEATURE:", "\n\nFLOW:")
    assert (root / "skein.toml").read_text() == (
        '[skein]\nflows = "flows/"  # here\nlog_level = "info"\n'
    )
    step = (root / "steps/s.py").read_text()
    assert 'FEATURE = "FLOW: G' in step and 'root / "flows"' in step
    assert "as flows/hello.skein does. A FEATURE is not a feature." in step
    assert (root / "README.md").read_text() == README.replace(
        "run features/hello", "run flows/hello"
    ).replace("run features --all", "run flows --all").replace(
        "check features`", "check flows`"
    ).replace("`features/", "`flows/").replace("\nFEATURE: Hello", "\nFLOW: Hello")
    assert (root / "data/rows.csv").read_text() == "features/hello.skein,FEATURE: x\n"
    assert (root / "skein.lock").read_text() == '["flows/hello.skein"]\n'
    if repository:
        assert (root / "flows/new.skein").read_text().startswith("FLOW: N")
        assert "features/hello.skein -> flows/hello.skein" in git(root, "status", "--porcelain")
    assert main(["check"]) == 0
    capsys.readouterr()
    assert main(["migrate", "flow", str(root)]) == 0
    assert "nothing to do" in capsys.readouterr().out


def test_a_folder_with_another_name_stays(root: Path) -> None:
    (root / "features").rename(root / "work")
    (root / "skein.toml").write_text('[skein]\nfeatures = "work/"\n')
    assert main(["migrate", "flow"]) == 0
    assert (root / "skein.toml").read_text() == '[skein]\nflows = "work/"\n'
    assert "\nFLOW: " in (root / "work/hello.skein").read_text()
    assert main(["check"]) == 0


def test_nothing_changes_when_the_folder_is_taken(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "flows").mkdir()
    assert main(["migrate", "flow"]) == 2
    assert "features/ cannot be renamed" in capsys.readouterr().err
    assert (root / "features/hello.skein").read_text() == OLD
    assert "features =" in (root / "skein.toml").read_text()


def test_a_project_from_before_0_4(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Both commands, in either order."""
    for first, second in (("extension", "flow"), ("flow", "extension")):
        copy = root.with_name(first)
        shutil.copytree(root, copy)
        for file in list((copy / "features").rglob("*.skein")):
            file.rename(file.with_suffix(".feature"))
        assert main(["migrate", first, str(copy)]) == 0
        assert main(["migrate", second, str(copy)]) == 0
        assert sorted(p.name for p in (copy / "flows").rglob("*.*")) == ["hello.skein", "two.skein"]
        assert main(["check", str(copy / "flows")]) == 0
    capsys.readouterr()


def test_a_run_from_before_the_change(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A run that 0.4.0 made is found, shown, resumed and run again after the migration."""
    root = copy_project("0.4.0", tmp_path)
    assert (root / "flows/test.skein").is_file()
    sk = Skein(root)
    paused = run_with_status(root, "paused")
    assert all(run["feature"].endswith("features/test.skein") for run in sk.list_runs())
    assert len(sk.runs_of("flows/test.skein")) == 2
    done = sk.resume(paused)
    assert done.status == "passed", done.explain()
    capsys.readouterr()


def test_a_run_recorded_in_the_old_folder_runs_again(root: Path) -> None:
    assert main(["migrate", "flow"]) == 0
    done = Skein(root).run("flows/hello.skein")
    assert done.dir is not None and done.id
    for name in ("run.json", "plan.json", "journal.jsonl"):
        file = done.dir / name
        file.write_text(file.read_text().replace("/flows/", "/features/"))
    again = Skein(root).rerun(done.id, "5")
    assert again.status == "passed" and again.dir is not None, again.explain()
    recorded = json.loads((again.dir / "run.json").read_text())["feature"]
    assert recorded == str(root / "flows/hello.skein")


def test_the_flow_option(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["migrate", "flow"]) == 0
    assert main(["run", "flows/hello.skein"]) == 0
    capsys.readouterr()
    assert main(["runs", "summary", "--flow", "flows/hello.skein", "--json"]) == 0
    assert len(json.loads(capsys.readouterr().out)) == 1


@pytest.mark.parametrize("setting", ['features = "features"', "flows = './features'"])
def test_migrate_a_folder_that_is_set_without_a_slash(root: Path, setting: str) -> None:
    (root / "skein.toml").write_text(f"[skein]\n{setting}\n")
    assert main(["migrate", "flow"]) == 0
    text = (root / "skein.toml").read_text()
    assert text.startswith("[skein]\nflows = ") and "features" not in text
