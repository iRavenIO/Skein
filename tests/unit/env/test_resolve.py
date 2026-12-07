from pathlib import Path

import pytest

from skein import Skein
from skein.env.resolve import parse_env_file, resolve_env


def test_precedence_shell_then_file_then_defaults(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text("A=file\nB=file\n")
    env = resolve_env({"A": "shell"}, env_file, {"A": "default", "B": "default", "C": "default"})
    assert dict(env) == {"A": "shell", "B": "file", "C": "default"}
    assert [env.source(n) for n in "ABC"] == ["shell", "file", "defaults"]
    assert env.source("D") is None and env.get("D") is None
    assert env.subset(["A", "C", "D"]) == {"A": "shell", "C": "default"}


def test_env_file_format() -> None:
    text = (
        "# a comment\n\n"
        "PLAIN=value\n"
        "SPACED = some value \n"
        'DOUBLE="quoted # not a comment"\n'
        "SINGLE='single'\n"
        "EMPTY=\n"
        "NO_INTERPOLATION=$HOME/${USER}\n"
        "MISMATCHED=\"open'\n"
    )
    assert parse_env_file(text) == {
        "PLAIN": "value",
        "SPACED": "some value",
        "DOUBLE": "quoted # not a comment",
        "SINGLE": "single",
        "EMPTY": "",
        "NO_INTERPOLATION": "$HOME/${USER}",
        "MISMATCHED": "\"open'",
    }


def test_bad_lines_and_missing_files(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"\.env:2: expected NAME=value"):
        parse_env_file("A=1\nnot a pair\n")
    with pytest.raises(ValueError, match="env file not found"):
        resolve_env({}, tmp_path / "missing.env", {})


DRIVER = """from skein import Driver, capability


class Repo(Driver):
    env = ["GITLAB_TOKEN:secret", "GITLAB_URL"]

    @capability(read_only=True)
    def diff(self, mr: int) -> str: ...


class FakeRepo(Repo):
    def diff(self, mr: int) -> str:
        return "diff"
"""

STEPS = '''from skein import then


@then("read {mr:int}", drivers={"repo": ["diff"]}, env=["API_KEY:secret"])
def read(ctx, mr):
    """Read a diff."""
'''


def project(tmp_path: Path, toml: str) -> Skein:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/read.py").write_text(STEPS)
    (tmp_path / "repo_driver.py").write_text(DRIVER)
    (tmp_path / "skein.toml").write_text(
        '[drivers.repo]\nuse = "repo_driver:FakeRepo"\ncontract = "repo_driver:Repo"\n' + toml
    )
    (tmp_path / "test.feature").write_text("Feature: T\n  Scenario: Main\n    Then read 1\n")
    return Skein(tmp_path, env_file=tmp_path / ".env")


def codes(sk: Skein) -> list[str]:
    return [p.code for p in sk.plan(Path(sk.root) / "test.feature").problems]


def test_the_binding_env_map_and_the_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delenv("PUBLIC_GITLAB_TOKEN", raising=False)
    monkeypatch.delenv("API_KEY", raising=False)
    sk = project(
        tmp_path,
        '[drivers.repo.env]\nGITLAB_TOKEN = "PUBLIC_GITLAB_TOKEN"\n'
        '[env]\nGITLAB_URL = "https://gitlab.example.com"\n',
    )
    (tmp_path / ".env").write_text("API_KEY=key-value\n")
    assert codes(sk) == ["P017"]
    planned = sk.plan(tmp_path / "test.feature")
    assert "PUBLIC_GITLAB_TOKEN" in planned.problems[0].message
    monkeypatch.setenv("PUBLIC_GITLAB_TOKEN", "token-value")
    assert codes(sk) == []


def test_a_secret_with_a_default_in_env_is_a_plan_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv("GITLAB_TOKEN", "token-value")
    sk = project(tmp_path, '[env]\nAPI_KEY = "oops"\nGITLAB_URL = "https://gitlab.example.com"\n')
    (tmp_path / ".env").write_text("")
    assert codes(sk) == ["P027"]


def test_run_inputs_from_inputs_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "skein.toml").write_text('[inputs.env]\nmr = "CI_MR"\nrepo = "CI_REPO"\n')
    (tmp_path / ".env").write_text("CI_MR=7\nCI_REPO=from-file\n")
    monkeypatch.setenv("CI_REPO", "from-shell")
    sk = Skein(tmp_path, env_file=tmp_path / ".env")
    assert sk.input_values() == {"mr": "7", "repo": "from-shell"}
    assert sk.input_values({"mr": 9}) == {"mr": 9, "repo": "from-shell"}
