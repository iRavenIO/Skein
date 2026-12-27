"""`check --json`, `plan --json` and `skein scope` (docs/11)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein.cli import main

STEP = '''from skein import Result, then


@then("say {x}", outputs={"n": int})
def say(ctx, x):
    """Say."""
    return Result(0)
'''


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("steps", "flows"):
        (tmp_path / name).mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/s.py").write_text(STEP)
    (tmp_path / "flows/f.skein").write_text("FLOW: F\n  THEN say a\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def output(capsys: pytest.CaptureFixture[str]) -> Any:
    return json.loads(capsys.readouterr().out)


@pytest.mark.parametrize("command", [["check"], ["plan", "flows/f.skein"]])
def test_problems(command: list[str], root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([*command, "--json"]) == 0
    assert output(capsys) == {"ok": True, "problems": []}
    (root / "flows/f.skein").write_text("FLOW: F\n  THEN say {config.y}   \n")
    assert main([*command, "--json"]) == 2
    found = output(capsys)
    (problem,) = found["problems"]
    assert found["ok"] is False and problem.pop("message") and problem.pop("hint")
    assert problem.pop("file") == str(root / "flows/f.skein")
    assert problem == {
        "code": "D008",
        "severity": "error",
        "line": 2,
        "column": 3,
        "end_line": 2,
        "end_column": 22,
    }


def test_a_warning_is_ok(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (root / "config").mkdir()
    (root / "config/schema.py").write_text(
        "from skein import Settings, setting\n\n\nclass Project(Settings):\n"
        "    token: str = setting(secret=True)\n"
    )
    (root / "flows/f.skein").write_text("FLOW: F\n  THEN say {config.token}\n")
    assert main(["check", "--json"]) == 0
    found = output(capsys)
    assert found["ok"] is True and [p["severity"] for p in found["problems"]] == ["warning"]


def test_a_problem_without_a_place(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from skein.cli.check import problems_object
    from skein.model.feature import Location
    from skein.model.plan import Problem

    found = problems_object(
        [Problem("X001", "m")], [Problem("X002", "m", Location("no", 9))], False
    )
    assert found["problems"][0]["line"] is None and found["problems"][0]["end_column"] is None
    assert found["problems"][1]["end_column"] == 1


def test_scope(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (root / "flows/f.skein").write_text("FLOW: F\n  THEN say {input.a}\n  THEN say b\n    AS [c]\n")
    assert main(["scope", "flows/f.skein", "3:8", "--json"]) == 0
    found = output(capsys)
    assert found["names"] == [{"name": "say", "line": 2, "outputs": {"n": "int"}, "always": True}]
    assert found["inputs"] == ["a"] and found["partial_from"] is None
    assert main(["scope", "flows/f.skein", "3"]) == 0
    assert "{say.n}: int" in capsys.readouterr().out
    assert main(["scope", "flows/none.skein", "3"]) == 2
    for wrong in ("x", "0", "3:0"):
        with pytest.raises(SystemExit):
            main(["scope", "flows/f.skein", wrong])


def test_the_catalog_has_what_an_editor_needs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["catalog", "--format", "json"]) == 0
    entry = next(e for e in output(capsys) if e["name"] == "say")
    assert entry["pattern"] == "say {x}" and entry["outputs"] == {"n": "int"}
    assert entry["params"][0].keys() >= {"name", "type", "rules"}
