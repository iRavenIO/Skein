"""Command packages: the entry point group `skein.commands` (T14.6, docs/21)."""

from __future__ import annotations

import argparse
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from skein import cli
from skein.cli import main
from skein.look.screen import set_color
from skein.sdk import Command
from tests.unit.look.support import plain


class Hello:
    help = "Say hello."

    def arguments(self, parser: argparse.ArgumentParser) -> None:
        parser.add_argument("name")

    def run(self, args: argparse.Namespace) -> int:
        print(f"hello {args.name}")
        return 0


class Broken(Hello):
    help = "Raise."

    def run(self, args: argparse.Namespace) -> int:
        raise RuntimeError("the command broke")


@dataclass
class Dist:
    name: str


@dataclass
class Entry:
    """Stands in for an `importlib.metadata.EntryPoint`."""

    name: str
    target: Callable[[], Any]
    dist: Dist

    def load(self) -> Any:
        return self.target()


def install(monkeypatch: pytest.MonkeyPatch, *entries: Entry) -> list[str]:
    calls: list[str] = []

    def entry_points(group: str) -> list[Entry]:
        calls.append(group)
        return list(entries)

    monkeypatch.setattr(cli, "entry_points", entry_points)
    return calls


def failing_import() -> Any:
    raise ImportError("No module named 'missing_package'")


def test_hello_is_a_command() -> None:
    assert isinstance(Hello(), Command)
    assert not isinstance(object(), Command)


def test_a_command_is_added_runs_and_returns_its_status(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = install(monkeypatch, Entry("hello", Hello, Dist("skein-tools")))
    assert main(["hello", "world"]) == 0
    assert capsys.readouterr().out == "hello world\n"
    assert calls == ["skein.commands"]


def test_a_command_named_like_a_built_in_is_not_added(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(monkeypatch, Entry("run", Hello, Dist("bad-tools")), Entry("hello", Hello, Dist("t")))
    assert main(["hello", "x"]) == 0
    err = capsys.readouterr().err
    assert err.count("is not added") == 1
    assert 'skein: command "run" of bad-tools is not added: it is a built-in command' in err


def test_two_packages_with_one_name_add_neither(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(monkeypatch, Entry("hello", Hello, Dist("a")), Entry("hello", Hello, Dist("b")))
    with pytest.raises(SystemExit):
        main(["hello", "x"])
    err = capsys.readouterr().err
    assert err.count('skein: command "hello" of a and b is not added') == 1
    assert "more than one package registers it" in err


def test_a_command_whose_module_fails_to_load_is_not_added(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(
        monkeypatch,
        Entry("broken", failing_import, Dist("broken-tools")),
        Entry("hello", Hello, Dist("skein-tools")),
    )
    assert main(["hello", "x"]) == 0  # the other commands still work
    err = capsys.readouterr().err
    assert 'command "broken" of broken-tools is not added: it cannot be loaded' in err
    assert "missing_package" in err


def test_an_object_that_is_not_a_command_is_not_added(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(monkeypatch, Entry("odd", object, Dist("odd-tools")))
    assert main(["runs"]) == 0
    assert "it is not a skein.sdk.Command" in capsys.readouterr().err


def test_an_exception_from_run_is_exit_4_with_the_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(monkeypatch, Entry("broken", Broken, Dist("t")))
    assert main(["broken", "x"]) == 4
    err = capsys.readouterr().err
    assert "Traceback" in err and "RuntimeError: the command broke" in err


def test_the_text_of_an_exception_forges_no_state(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """It may hold what a server said, with the colours of the core."""

    class Forged(Hello):
        def run(self, args: argparse.Namespace) -> int:
            raise RuntimeError("no\n\x1b[32mok\x1b[0m       all 3 lines passed")

    install(monkeypatch, Entry("forged", Forged, Dist("t")))
    try:
        assert main(["forged", "x", "--color", "always"]) == 4
    finally:
        set_color()  # the choice holds for the process
    err = capsys.readouterr().err
    shown = err.splitlines()
    assert "all 3 lines passed" in err and "\x1b[32m" not in err
    assert not any(plain(line).startswith("ok") for line in shown)
    assert all(line.startswith("\x1b[2m") for line in shown[: shown.index("")] if plain(line))


def test_help_lists_the_added_commands_after_the_built_in_ones(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    install(monkeypatch, Entry("hello", Hello, Dist("skein-tools")))
    with pytest.raises(SystemExit) as stopped:
        main(["--help"])
    assert stopped.value.code == 0
    out = capsys.readouterr().out
    choices = out[out.index("{") : out.index("}")]
    assert choices.split(",")[-1] == "hello" and choices.startswith("{run,")
    assert "Say hello." in out


def test_version_loads_no_entry_point(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = install(monkeypatch, Entry("hello", failing_import, Dist("t")))
    with pytest.raises(SystemExit) as stopped:
        main(["--version"])
    assert stopped.value.code == 0
    assert calls == []
    assert capsys.readouterr().out.startswith("skein ")
