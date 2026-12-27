"""`check --text`, `scope --text` and the source of a step (docs/11): what an editor asks while
the text is not saved."""

import io
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main

STEP = '''from skein import Result, then


@then("say {x}", outputs={"n": int})
def say(ctx, x):
    """Say."""
    return Result(0)
'''
GOOD = "FLOW: F\n  THEN say a\n"
BAD = "FLOW: F\n  THEN no such step\n"


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "project"
    for name in ("steps", "flows"):
        (root / name).mkdir(parents=True)
    (root / "skein.toml").write_text("")
    (root / "steps/s.py").write_text(STEP)
    (root / "flows/f.skein").write_text(GOOD)
    monkeypatch.chdir(root)
    return root


def given_text(monkeypatch: pytest.MonkeyPatch, text: str | bytes) -> None:
    data = text.encode() if isinstance(text, str) else text
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(data)))


def answer(capsys: pytest.CaptureFixture[str], argv: list[str]) -> tuple[int, Any]:
    capsys.readouterr()
    status = main(argv)
    return status, json.loads(capsys.readouterr().out)


def check(capsys: pytest.CaptureFixture[str], flow: str, *more: str) -> tuple[int, Any]:
    return answer(capsys, ["check", "--text", flow, "--json", *more])


def test_the_text_is_checked_instead_of_the_file(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    given_text(monkeypatch, BAD)
    status, found = check(capsys, "flows/f.skein")
    assert status == 2
    (problem,) = found["problems"]
    assert problem["file"] == str(root / "flows/f.skein")
    assert (problem["line"], problem["end_column"]) == (2, len("  THEN no such step") + 1)
    assert (root / "flows/f.skein").read_text() == GOOD


def test_the_other_flows_are_checked_too(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "flows/g.skein").write_text(BAD)
    given_text(monkeypatch, GOOD)
    status, found = check(capsys, "flows/f.skein")
    assert status == 2
    assert [p["file"] for p in found["problems"]] == [str(root / "flows/g.skein")]


@pytest.mark.parametrize("flow", ["flows/new.skein", "new/deeper/n.skein", "beside.skein"])
def test_a_flow_that_is_not_saved(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], flow: str
) -> None:
    given_text(monkeypatch, BAD)
    status, found = check(capsys, flow)
    assert status == 2
    assert [p["file"] for p in found["problems"]] == [str(root / flow)]
    assert found["problems"][0]["end_column"] == len("  THEN no such step") + 1
    assert not (root / flow).exists()


def test_the_root_is_found_from_the_flow(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(root.parent)
    given_text(monkeypatch, GOOD)
    status, found = check(capsys, str(root / "flows/new.skein"))
    assert (status, found["problems"]) == (0, [])


@pytest.mark.parametrize("command", ["check", "scope"])
@pytest.mark.parametrize("flow", ["../out.skein", "flows/f.txt", "flows"])
def test_a_flow_that_cannot_be_one_of_the_project(
    monkeypatch: pytest.MonkeyPatch, command: str, flow: str
) -> None:
    given_text(monkeypatch, GOOD)
    argv = [command, "--text", flow]
    if command == "scope":
        argv += ["2", "--root", "."]
    else:
        argv += ["--root", "."]
    with pytest.raises(SystemExit) as stop:
        main(argv)
    assert stop.value.code == 2


@pytest.mark.parametrize("newline", ["\r\n", "\r"])
def test_other_line_ends(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], newline: str
) -> None:
    given_text(monkeypatch, BAD.replace("\n", newline))
    _, found = check(capsys, "flows/f.skein")
    (problem,) = found["problems"]
    assert (problem["line"], problem["end_column"]) == (2, len("  THEN no such step") + 1)


def test_a_text_that_is_not_utf8(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    given_text(monkeypatch, b"FLOW: \xff\n")
    status, found = check(capsys, "flows/f.skein")
    assert status == 2
    assert [p["code"] for p in found["problems"]] == ["P005"]
    given_text(monkeypatch, b"FLOW: \xff\n")
    assert main(["scope", "--text", "flows/f.skein", "1"]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_the_scope_of_a_text_with_a_syntax_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    given_text(monkeypatch, "FLOW: F\r\n  THEN say a\r\n    AS [first]\r\n  THEN say b\r\n :\r\n")
    status, found = answer(capsys, ["scope", "--text", "flows/new.skein", "4", "--json"])
    assert status == 0
    assert [name["name"] for name in found["names"]] == ["first"]
    assert found["partial_from"] == 5


def test_the_python_api(root: Path) -> None:
    sk = Skein(root)
    assert [p.code for p in sk.check(text=("flows/new.skein", BAD))] == [
        p.code for p in sk.check(text=(root / "flows/f.skein", BAD))
    ]
    assert sk.check() == []
    text = "FLOW: F\n  THEN say a\n    AS [first]\n  THEN say b\n"
    assert [n.name for n in sk.scope_at("flows/new.skein", 4, text=text).names] == ["first"]
    with pytest.raises(ValueError):
        sk.check(text=("../out.skein", BAD))
    with pytest.raises(ValueError):
        sk.scope_at("../out.skein", 1, text=BAD)


PACKAGED = """from skein import Result, then

SKEIN_INTERFACE = 1


def quiet(fn):
    return fn


@then("pack {x}")
@quiet
def pack(ctx, x):
    \"\"\"Pack.\"\"\"
    return Result(0)
"""

DECORATED = '''import functools

from skein import Result, Then, then


def loud(fn):
    @functools.wraps(fn)
    def call(*args, **kwargs):
        return fn(*args, **kwargs)

    return call


@then("shout {x}")
@loud
def shout(ctx, x):
    """Shout."""
    return Result(0)


class Sing(Then):
    """Sing."""

    pattern = "sing {x}"

    def run(self, ctx, x):
        return Result(0)
'''


def test_the_source_of_each_step(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (root / "steps/d.py").write_text(DECORATED)
    package = root / ".venv/lib/site-packages"
    package.mkdir(parents=True)
    (package / "pack_of_the_editor.py").write_text(PACKAGED)
    info = package / "pack_of_the_editor-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Name: pack_of_the_editor\nVersion: 1.0\n")
    (info / "entry_points.txt").write_text("[skein.steps]\npack = pack_of_the_editor\n")
    monkeypatch.syspath_prepend(str(package))
    (root / "skein.toml").write_text('[use]\nsteps = ["steps/", "pack_of_the_editor"]\n')
    status = main(["list", "steps", "--json"])
    out, err = capsys.readouterr()
    assert status == 0, err
    found = json.loads(out)
    places = {e["pattern"]: (e["file"], e["line"]) for e in found}
    assert places["say {x}"] == ("steps/s.py", 4)
    assert places["shout {x}"] == ("steps/d.py", 14)
    assert places["sing {x}"] == ("steps/d.py", 21)
    assert places["pack {x}"] == (str(package / "pack_of_the_editor.py"), 10)
    built_in = places["pick {value:json}"]
    assert Path(built_in[0]).is_absolute() and built_in[1] > 0
