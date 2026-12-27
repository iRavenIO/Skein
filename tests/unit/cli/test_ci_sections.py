"""`skein run --ci-sections` (docs/11 · CI sections)."""

import re
from pathlib import Path

import pytest

from skein.cli import main
from skein.cli.ci import section_mode

LONG = "note " + "x" * 80
FEATURE = f"FLOW: F\n  THEN note one\n    AS [a]\n  THEN {LONG}\n    AS [b]\n  THEN note three\n"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/s.py").write_text(
        'from skein import then\n\n\n@then("note {text}")\ndef note(ctx, text):\n'
        '    """Note."""\n    ctx.log.info("noted %s", text)\n'
    )
    (tmp_path / "f.skein").write_text(FEATURE)
    monkeypatch.chdir(tmp_path)
    for name in ("GITHUB_ACTIONS", "GITLAB_CI"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


def printed(capsys: pytest.CaptureFixture[str], *options: str) -> str:
    assert main(["run", "f.skein", *options]) == 0
    return capsys.readouterr().out


@pytest.mark.parametrize(
    ("environ", "mode"),
    [
        ({}, "off"),
        ({"GITHUB_ACTIONS": "true"}, "github"),
        ({"GITLAB_CI": "true"}, "gitlab"),
        ({"GITHUB_ACTIONS": "false"}, "off"),
    ],
)
def test_auto(environ: dict[str, str], mode: str) -> None:
    assert section_mode("auto", environ) == mode
    assert section_mode("off", environ) == "off"
    assert section_mode("gitlab", environ) == "gitlab"


def test_off_prints_no_marker(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert "::" not in printed(capsys)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert "::group" not in printed(capsys, "--ci-sections", "off")


def test_github(
    root: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    out = printed(capsys)
    marks = [line for line in out.splitlines() if line.startswith("::")]
    assert marks == [
        "::group::line 2 · note one",
        "::endgroup::",
        f"::group::line 4 · {LONG[:60]}",
        "::endgroup::",
        "::group::line 6 · note three",
        "::endgroup::",
    ]
    assert out.index("::group::line 2") < out.index("noted one") < out.index("::endgroup::")
    assert out.rindex("::endgroup::") < out.index("Run passed")


def test_gitlab(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = printed(capsys, "--ci-sections", "gitlab")
    marks = re.findall(
        r"\x1b\[0Ksection_(start|end):\d+:(skein_line_\d+)(\[collapsed=true\])?\r\x1b\[0K(.*)", out
    )
    assert marks == [
        ("start", "skein_line_2", "[collapsed=true]", "line 2 · note one"),
        ("end", "skein_line_2", "", ""),
        ("start", "skein_line_4", "[collapsed=true]", f"line 4 · {LONG[:60]}"),
        ("end", "skein_line_4", "", ""),
        ("start", "skein_line_6", "[collapsed=true]", "line 6 · note three"),
        ("end", "skein_line_6", "", ""),
    ]


def test_a_line_that_runs_again_has_its_own_section(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: Main\n    RUN [Items]\n\n"
        "  SCENARIO OUTLINE: Items\n    THEN note {x}\n    PER [x] IN {config.xs}\n"
    )
    (root / "skein.toml").write_text('[config]\nxs = ["a", "b"]\n')
    out = printed(capsys, "--ci-sections", "gitlab")
    assert re.findall(r"section_start:\d+:(\w+)", out) == [
        "skein_line_3",
        "skein_line_6",
        "skein_line_6_2",
    ]
    assert out.count("section_end:") == 3
