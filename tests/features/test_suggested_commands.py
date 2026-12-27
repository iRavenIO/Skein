"""A command that Skein suggests runs as it stands, from where the person is (docs/11)."""

from __future__ import annotations

import argparse
import importlib
import json
import re
import shlex
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from skein import look
from skein.cli import main
from skein.cli.arguments import parser_of
from skein.look.command import ROOT, UV, started
from skein.look.screen import CODE, set_color

STEPS = """from pathlib import Path

from skein import Result, when


@when("put {word}", outputs={"word": str})
def put(ctx, word):
    \"\"\"Put a word down.\"\"\"
    return Result(0, outputs={"word": word})


@when("check {word}", outputs={})
def check(ctx, word):
    \"\"\"Fail for the word `bad`.\"\"\"
    return Result(1 if word == "bad" else 0, message="a bad word")
"""
FLOW = """FLOW: f
  WHEN put one
    AS [one]
  WHEN check {input.word}
    AS [checked]
"""
ONCE = """FLOW: o
  WHEN put two
    ONCE for {input.word}
    AS [two]
"""


@pytest.fixture
def parent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A folder that is no project, with one in `play/`."""
    files = {"skein.toml": "", "steps/s.py": STEPS, "flows/f.skein": FLOW, "flows/o.skein": ONCE}
    for name, text in files.items():
        (tmp_path / "play" / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "play" / name).write_text(text)
    monkeypatch.chdir(tmp_path)
    for name in ("CI", "GITHUB_ACTIONS", "GITLAB_CI", "NO_COLOR", "GITHUB_OUTPUT", UV):
        monkeypatch.delenv(name, raising=False)
    yield tmp_path
    set_color()
    started()


def said(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str]:
    status = main([*arguments, "--color", "always"])
    out, err = capsys.readouterr()
    return status, CODE.sub("", out + err)


def suggested(text: str, command: str) -> list[str]:
    """The arguments of the one command of this kind that the text suggests."""
    found = re.findall(rf"skein (?:[a-z]+ --root \S+ )?{command}\b.*", text)
    found = [one for one in found if "--help" not in one]
    assert found, text
    return shlex.split(found[-1])[1:]


def test_show_and_rerun_run_from_the_parent_folder(
    parent: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    status, text = said(capsys, "run", "play/flows/f.skein", "--input", "word=bad")
    assert status == 1
    status, shown = said(capsys, *suggested(text, "rerun"))
    assert status == 1, shown  # it ran, and the word is still bad
    status, shown = said(capsys, *suggested(text, "show"))
    assert status == 0, shown


def test_once_forget_and_part_next_run(parent: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, text = said(capsys, "run", "play/flows/o.skein", "--input", "word=ann")
    assert status == 0, text
    status, text = said(capsys, "once", "--root", "play", "forget", "ann")
    status, gone = said(capsys, *suggested(text, "forget"))
    assert status == 0 and "removed" in gone, gone

    status, text = said(
        capsys, "part", "start", "play/flows/f.skein", "--to", "one", "--input", "word=ok"
    )
    assert status == 0, text
    status, text = said(capsys, *suggested(text, "part next"))
    assert status == 0, text


@pytest.mark.parametrize(
    "arguments", [["rerun", "--from", "3"], ["resume"], ["export", "out"]], ids=lambda a: a[0]
)
def test_an_end_that_two_runs_share_is_refused(
    parent: Path, capsys: pytest.CaptureFixture[str], arguments: list[str]
) -> None:
    said(capsys, "run", "play/flows/f.skein", "--input", "word=ok")
    (run,) = (parent / "play/.runs").glob("2*")
    end = run.name.split("-", 1)[1]
    shutil.copytree(run, run.with_name(f"20200101-{end}"))
    (run.with_name(f"20200101-{end}") / "run.json").write_text("not json")  # damaged

    name, *rest = arguments
    status, text = said(capsys, name, end, *rest, "--root", "play")

    assert status == 2 and "2 runs end in" in text, text


def commands(parser: argparse.ArgumentParser, words: tuple[str, ...]) -> Iterator[tuple[str, ...]]:
    nested = [one for one in parser._actions if isinstance(one, argparse._SubParsersAction)]
    if not nested:
        yield words
        return
    for name, sub in nested[0].choices.items():
        yield from commands(sub, (*words, name))


def filled(parser: argparse.ArgumentParser, words: tuple[str, ...]) -> list[str]:
    """What a command needs at least."""
    needed: list[str] = []
    for word in words:
        (nested,) = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
        parser = nested.choices[word]
        needed.append(word)
    for action in parser._actions:
        required = action.required if action.option_strings else action.nargs not in ("?", "*")
        if required:
            value = str(next(iter(action.choices))) if action.choices else "x"
            needed += [*action.option_strings[:1], value]
    return needed


def test_every_command_takes_what_is_written_into_it() -> None:
    parser = parser_of(lambda builtins: {})
    started("play", ".env.test")
    try:
        for words in commands(parser, ()):
            text = look.command(shlex.join(["skein", *filled(parser, words)]))
            args = parser.parse_args(shlex.split(text)[1:])
            if words[0] in ROOT:
                assert args.root == "play", text
    finally:
        started()


def test_a_command_of_a_package_is_left_its_own_options(
    parent: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def arguments(parser: argparse.ArgumentParser) -> None:
        parser.add_argument("--root", type=Path)
        parser.add_argument("--env", action="append")

    def run(args: argparse.Namespace) -> int:
        print(look.command("skein show last"))
        return 0

    class Say:
        help = "say a command"

    command = Say()
    command.arguments, command.run = arguments, run  # type: ignore[attr-defined]
    monkeypatch.setattr(importlib.import_module("skein.cli"), "_commands", lambda b: {"x": command})

    assert main(["x", "--root", "a", "--env", "b"]) == 0
    assert capsys.readouterr().out == "skein show last\n"


def missing(parent: Path) -> None:
    (parent / "play/flows/g.skein").write_text(
        "FLOW: g\n  WHEN put {input.first}\n    AS [a]\n  WHEN put {input.name}\n    AS [b]\n"
    )


@pytest.mark.parametrize("words", [["run"], ["part", "start"]], ids=" ".join)
def test_a_missing_input_repeats_the_command_that_was_given(
    parent: Path, capsys: pytest.CaptureFixture[str], words: list[str]
) -> None:
    missing(parent)

    status, text = said(capsys, *words, "play/flows/g.skein", "--input", "first=one two")

    assert status == 2
    line = next(x for x in text.splitlines() if "run it with:" in x)
    given = f"skein {' '.join(words)} play/flows/g.skein --input first=<value>"
    assert f"{given} --color always --input name=<value>" in line, text


SECRET = "s3cret-of-the-mailbox"


@pytest.mark.parametrize(
    ("given", "written", "value"),
    [
        (["--input", "password=hunter2x"], "--input password=<value>", "hunter2x"),
        (["--input=password=hunter2x"], "--input=password=<value>", "hunter2x"),
        (["--inp", "password=hunter2x"], "--inp password=<value>", "hunter2x"),
        (["--input", f"box={SECRET}"], "--input box=<value>", SECRET),
        (["--input", "file={root}/flows/f.skein"], "--input file=<value>", "flows/f.skein"),
        (["--input", "my name=hunter2x"], "--input 'my name'=<value>", "hunter2x"),
        (["--input", "first=@a file.txt"], "--input 'first=@a file.txt'", "hunter2x"),
        (["--input", "first=@{root}/a.txt"], "--input 'first=@{root}/a.txt'", "hunter2x"),
    ],
    ids=["password", "equals", "short", "secret", "path", "space", "file", "file-path"],
)
def test_no_value_that_was_given_is_written_again(
    parent: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    given: list[str],
    written: str,
    value: str,
) -> None:
    missing(parent)
    monkeypatch.setenv("MAILBOX", SECRET)  # a secret whose name does not say so
    root = str(parent / "play")
    for name in ("a file.txt", "play/a.txt"):
        (parent / name).write_text("hunter2x\n")
    given = [word.replace("{root}", root) for word in given]

    status, text = said(capsys, "run", "play/flows/g.skein", *given)
    main(["run", "play/flows/g.skein", *given, "--json"])
    json_out = "".join(capsys.readouterr())
    logs = "".join(f.read_text() for f in parent.rglob("*.log"))

    assert status == 2 and written.replace("{root}", root) in text, text
    for where in (text, json_out, logs):
        assert value not in where and "hunter2x" not in where, where


def test_a_wrong_input_names_the_form_as_the_helps_do(
    parent: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit):
        main(["run", "play/flows/f.skein", "--input", "word"])

    assert "--input must be name=value or name=@file" in capsys.readouterr().err


def test_part_speaks_of_the_json_line_only_where_it_writes_it(
    parent: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    module = importlib.import_module("skein.cli.part")
    monkeypatch.setattr(module, "is_terminal", lambda stream: True)

    def fail(*given: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(module, "_write", fail)
    start = ["part", "start", "play/flows/f.skein", "--to", "one", "--input", "word=ok"]

    status, text = said(capsys, *start)
    assert status == 2 and "disk full" in text and "last line" not in text, text
    assert main([*start, "--json"]) == 2
    out, err = capsys.readouterr()
    assert "last line" in err and json.loads(out.rstrip().splitlines()[-1]), out + err
