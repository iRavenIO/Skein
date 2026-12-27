"""A mistake in the arguments, and `--color` before they are read."""

from collections.abc import Iterator

import pytest

from skein.cli import main
from skein.look.parser import Parser, color_in
from skein.look.screen import set_color
from tests.unit.look.support import plain, screen


@pytest.fixture(autouse=True)
def _choice() -> Iterator[None]:
    yield
    set_color("auto")


@pytest.mark.parametrize(
    ("words", "chosen"),
    [
        ([], "auto"),
        (["--color", "always", "run"], "always"),
        (["run", "a.skein", "--color=never"], "never"),
        (["--color"], "auto"),
        (["--color", "red"], "auto"),
        (["run", "--", "--color", "always"], "auto"),
    ],
)
def test_the_colour_is_known_before_the_arguments_are_read(words: list[str], chosen: str) -> None:
    assert color_in(words) == chosen


def test_a_mistake_is_a_failure_in_three_lines(capsys: pytest.CaptureFixture[str]) -> None:
    parser = Parser(prog="skein run")
    parser.add_argument("flow")
    with pytest.raises(SystemExit) as ended:
        parser.parse_args([])
    assert ended.value.code == 2
    assert capsys.readouterr().err.splitlines() == [
        "skein run: error: the following arguments are required: flow",
        "  The command cannot start without them.",
        "  See what it takes: skein run --help",
    ]


def test_an_own_option_of_a_package_stays() -> None:
    parser = Parser(prog="skein paint")
    parser.add_argument("--color")
    parser.add_color()
    assert parser.parse_args(["--color", "red"]).color == "red"


def test_the_flag_works_before_and_after_the_command(capsys: pytest.CaptureFixture[str]) -> None:
    for words in (["--color", "always", "lint", "none.skein"], ["lint", "none", "--color=always"]):
        assert main(words) == 2
        assert "\x1b[31mfailed\x1b[0m" in capsys.readouterr().err
    assert main(["lint", "none"]) == 2
    assert "\x1b" not in capsys.readouterr().err


def test_json_has_no_colour_of_its_own(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["lint", "none", "--json"]) == 2
    assert "\x1b" not in capsys.readouterr().out


def _seen(parser: Parser, words: list[str], monkeypatch: pytest.MonkeyPatch, width: int) -> str:
    """What a person sees of these arguments."""
    shown = screen(width)
    for name in ("skein.look.parser.out", "skein.look.parser.err", "skein.look.failures.err"):
        monkeypatch.setattr(name, lambda: shown)
    with pytest.raises(SystemExit):
        parser.parse_args(words)
    return plain(shown.stream.getvalue())  # type: ignore[attr-defined]


def test_a_person_reads_what_is_wrong_without_the_name_of_the_command_before_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parser = Parser(prog="skein run")
    parser.add_argument("flow")
    assert _seen(parser, [], monkeypatch, 80).splitlines()[0] == (
        "failed   the following arguments are required: flow"
    )


def test_a_command_with_a_mistake_in_it_names_the_right_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parser = Parser(prog="skein")
    nested = parser.add_subparsers(dest="command")
    for name in ("run", "resume", "catalog"):
        nested.add_parser(name)
    assert _seen(parser, ["resme"], monkeypatch, 80).splitlines()[:3] == [
        "failed   'resme' is not a command of skein",
        "         Closest commands:",
        "           resume",
    ]
    # `go` has one letter of `show`: that is not near.
    assert _seen(parser, ["go"], monkeypatch, 80).splitlines() == [
        "failed   'go' is not a command of skein",
        "         see all of them with: skein --help",
    ]


def test_every_command_and_every_choice_stands_in_a_help(monkeypatch: pytest.MonkeyPatch) -> None:
    """A command of a package is in no group of `skein`, and a new option may name no value."""
    parser = Parser(prog="skein")
    parser.groups = (("run", {"run": "run a flow", "gone": "is no command here"}),)
    parser.add_argument("--mode", choices=["a", "b", "c"], help="How it goes.")
    nested = parser.add_subparsers(dest="command")
    nested.add_parser("run", help="Run.")
    nested.add_parser("paint", help="Paint it. Twice.")
    monkeypatch.setattr("skein.look.parser.out", lambda: screen(80))
    text = plain(parser.format_help())
    assert "\nrun\n  run          run a flow\n\ncommands of packages\n" in text
    assert "\n  paint        paint it; twice\n" in text and "gone" not in text
    assert "\n  --mode MODE  how it goes: a, b or c\n" in text
