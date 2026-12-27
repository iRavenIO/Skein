"""The typed settings of a project (docs/17 · Project settings)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main

SCHEMA = '''from typing import Any

from skein import Settings, setting


class Limits(Settings):
    rows: int = setting(10, doc="Rows.")


class Project(Settings):
    """The settings of this project."""

    threshold: int = setting(3, doc="A threshold.")
    labels: list[dict[str, Any]] = setting([], doc="The labels.")
    name: str = setting("none", doc="A name.")
    token: str = setting(secret=True, doc="A token.")
    limits: Limits

    def __post_init__(self):
        if self.threshold < 0:
            raise ValueError("threshold must be 0 or more")
'''
STEPS = '''from skein import Result, then


@then("show {n:int} {labels:list} {name}", outputs={"text": str})
def show(ctx, n, labels, name):
    """Show."""
    return Result(0, outputs={"text": f"{n} {[x['id'] for x in labels]} {name}"})


@then("use {token}", outputs={"size": int, "echo": str, "seen": bool}, cache=True)
def use(ctx, token):
    """Use a token. Its length shows that the value arrived."""
    seen = "SKEIN_CONFIG__TOKEN" in ctx.env
    return Result(0, outputs={"size": len(token), "echo": f"it is {token}", "seen": seen})


@then("write", outputs={"size": int})
def write(ctx, text):
    """Take a text."""
    return Result(0, outputs={"size": len(text)})
'''
SHOW = "FLOW: F\n  THEN show {config.threshold} {config.labels} {config.name}\n    AS [x]\n"
USE = "FLOW: F\n  THEN use {config.token}\n    AS [x]\n"
TOKEN = "hush-hush-hush"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "config").mkdir()
    (tmp_path / "flows").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "config/schema.py").write_text(SCHEMA)
    (tmp_path / "config/project.yaml").write_text("labels:\n  - {id: bug}\n  - {id: idea}\n")
    (tmp_path / "skein.toml").write_text('[config]\nname = "toml"\n')
    (tmp_path / "flows/f.skein").write_text(SHOW)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(root: Path, feature: str = SHOW) -> Any:
    (root / "flows/f.skein").write_text(feature)
    return Skein(root).run("flows/f.skein")


def problems(root: Path, feature: str = SHOW) -> list[str]:
    (root / "flows/f.skein").write_text(feature)
    return [f"{p.code} {p.message}" for p in Skein(root).plan("flows/f.skein").problems]


def test_row_101_each_layer(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    done = run(root)
    assert done.status == "passed", done.explain()
    assert done.outputs("x")["text"] == "3 ['bug', 'idea'] toml"
    monkeypatch.setenv("SKEIN_CONFIG__NAME", "env")
    monkeypatch.setenv("SKEIN_CONFIG__THRESHOLD", "7")
    monkeypatch.setenv("SKEIN_CONFIG__LABELS", '[{"id": "x"}]')
    assert run(root).outputs("x")["text"] == "7 ['bug', 'idea'] env"
    (root / "config/project.yaml").write_text("name: yaml\n")
    assert run(root).outputs("x")["text"] == "7 ['x'] yaml"


def test_wrong_values(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / "config/project.yaml").write_text("threshold: many\n")
    (problem,) = Skein(root).plan("flows/f.skein").problems
    assert problem.code == "C005" and "config.threshold" in problem.message
    assert problem.location is not None
    assert problem.location.file.endswith("config/project.yaml") and problem.location.line == 1
    (root / "config/project.yaml").write_text("labels: [a]\n")
    assert problems(root)[0].startswith("C005 config.labels")
    (root / "config/project.yaml").write_text("other: 1\n")
    assert problems(root)[0].startswith("C006 config.other")
    (root / "config/project.yaml").unlink()
    (root / "skein.toml").write_text('[config]\nthreshold = "x"\nlater = 1\ntoken = "t"\n')
    assert sorted(p.split()[0] for p in problems(root)) == ["C004", "C005", "C006"]
    (root / "skein.toml").write_text("")
    monkeypatch.setenv("SKEIN_CONFIG__THRESHOLD", "-1")
    monkeypatch.setenv("SKEIN_CONFIG__TOKEN", TOKEN)
    (refused,) = problems(root)
    assert "threshold must be 0 or more (from SKEIN_CONFIG__THRESHOLD)" in refused


def test_an_unknown_key_and_a_wrong_schema(root: Path) -> None:
    (unknown,) = problems(root, SHOW.replace("{config.name}", "{config.y}"))
    assert "{config.y}" in unknown
    (wrong,) = problems(root, SHOW.replace("{config.threshold}", "{config.name}"))
    assert wrong.startswith("D009")
    (root / "config/schema.py").write_text("from skein import nothing\n")
    assert any(p.startswith("C007") and "schema.py" in p for p in problems(root))
    (root / "config/schema.py").write_text("x = 1\n")
    assert any("no class Project(Settings)" in p for p in problems(root))


def test_a_secret(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SKEIN_CONFIG__TOKEN", TOKEN)
    done = run(root, USE)
    assert done.status == "passed", done.explain()
    assert done.outputs("x") == {"size": len(TOKEN), "echo": "it is ***", "seen": False}
    text = run(root, 'FLOW: F\n  THEN write\n    """\n    Bearer {config.token}\n    """\n')
    assert text.status == "passed", text.explain()
    assert text.outputs("write")["size"] == len(TOKEN) + 7
    files = [p for p in (root / ".runs").rglob("*") if p.is_file()]
    assert files and not [p for p in files if TOKEN.encode() in p.read_bytes()]


def test_a_secret_without_a_value(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(root).status == "passed"  # this feature does not read it
    refused = run(root, USE)
    assert refused.exit_status == 2 and [p.code for p in refused.problems] == ["C003"]
    planned = Skein(root).plan("flows/f.skein")
    assert planned.problems == () and [p.code for p in planned.warnings] == ["C003"]
    assert main(["check"]) == 0


def test_a_secret_goes_only_to_a_step(root: Path) -> None:
    assert problems(root, SHOW + "  RETURN {config.token}\n")[0].startswith("C008")
    assert problems(root, "FLOW: F\n  THEN show {config.token} {config.labels} a\n")[0].startswith(
        "D009"
    )


def test_data_cannot_ask_for_a_secret(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SKEIN_CONFIG__TOKEN", TOKEN)
    (root / "flows/f.skein").write_text("FLOW: F\n  THEN show 1 {input.x} a\n")
    asked = [{"id": {"$secret": "SKEIN_CONFIG__TOKEN"}}]
    done = Skein(root).run("flows/f.skein", inputs={"x": asked})
    assert done.status == "failed" and done.failure is not None
    assert "is not a secret setting of this line" in (done.failure.message or "")


def test_config_lists_the_settings(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SKEIN_CONFIG__TOKEN", TOKEN)
    assert main(["config", "config"]) == 0
    out = capsys.readouterr().out
    assert "config.threshold = 3 (default)" in out and "config.name = toml (from skein.toml)" in out
    assert "config.token = *** (env)" in out and TOKEN not in out
    assert "config.limits.rows = 10 (default)" in out


def test_without_a_schema(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (root / "config/schema.py").unlink()
    (root / "skein.toml").write_text('[config]\nthreshold = 4\nlabels = [{id = "a"}]\nname = "n"\n')
    assert run(root).outputs("x")["text"] == "4 ['a'] n"
    assert main(["config", "config"]) == 0
    assert "config.name = n" in capsys.readouterr().out


def test_resume_reads_them_again(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from skein.model.controls import Stop

    monkeypatch.setenv("SKEIN_CONFIG__TOKEN", TOKEN)
    (root / "flows/f.skein").write_text(SHOW + "  THEN use {config.token}\n    AS [y]\n")
    paused = Skein(root).run("flows/f.skein", stop=Stop.to(2))
    assert paused.status == "paused" and paused.id is not None and paused.dir is not None
    assert TOKEN not in (paused.dir / "journal.jsonl").read_text()
    done = Skein(root).resume(paused.id)
    assert done.status == "passed" and done.outputs("y")["size"] == len(TOKEN)
    assert json.loads((paused.dir / "run.json").read_text())["status"] == "passed"


def test_a_check_runs_until_it_reads_a_secret_without_a_value(root: Path) -> None:
    (root / "config/project.yaml").write_text("threshold: -1\nlabels: []\n")
    (refused,) = problems(root)
    assert refused.startswith("C005") and "threshold must be 0 or more" in refused
    reads = SCHEMA.replace("if self.threshold < 0", "if len(self.token) < 5 or self.threshold < 0")
    (root / "config/schema.py").write_text(reads)
    assert problems(root) == []  # what it says about an empty secret means nothing


def test_a_check_of_a_group_with_a_secret_without_a_value(root: Path) -> None:
    group = """class Limits(Settings):
    rows: int = setting(10, doc="Rows.")
    key: str = setting(secret=True, doc="A key.")

    def __post_init__(self):
        if self.rows < 1 or not self.key:
            raise ValueError("rows must be 1 or more")
"""
    first = SCHEMA.index("class Limits")
    text = SCHEMA[:first] + group + "\n\n" + SCHEMA[SCHEMA.index("class Project") :]
    (root / "config/schema.py").write_text(text)
    assert problems(root) == []
    (root / "config/project.yaml").write_text("labels: []\nlimits: {rows: 0}\n")
    (refused,) = problems(root)
    assert "rows must be 1 or more" in refused
