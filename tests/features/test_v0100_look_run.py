"""What `skein run` shows: a view for a person, and stable lines for a program (docs/11 · The
look of the output)."""

import io
import re
from dataclasses import replace
from pathlib import Path

import pytest

from skein import Skein, cli
from skein.look.screen import set_color
from skein.storage.logs import Console
from tests.look.picture import screen_of
from tests.unit.look.support import Terminal, plain

PLACEHOLDER = "tok-look-placeholder"
STEPS = '''
from pathlib import Path

from skein import Result, then, wait


@then("{word} is said", outputs={"word": str, "both": list}, env=["API_TOKEN:secret"])
def say(ctx, word):
    """Say a word."""
    if word == "never":
        raise ValueError("this word is not said")
    if word == "wrong":
        return Result(1, reason="failed", message="the word is wrong")
    ctx.log.info("said %s with %s", word, ctx.env["API_TOKEN"])
    return Result(0, outputs={"word": word, "both": [word, "two"]})


@wait("until there is {file}", poll="1 h", timeout="2 h")
def there(ctx, file):
    """The file is there."""
    return Path(file).exists()
'''
SAID = "FLOW: Words\n  THEN one is said\n    AS [first]\n  AND {first.word} is said\n"
FAILS = "FLOW: Words\n  THEN one is said\n  AND never is said\n    AS [second]\n"
WAITS = "FLOW: Words\n  THEN one is said\n  WAIT until there is {input.answer}\n"
AT_ONCE = """FLOW: Words
  THEN one is said
    AS [first]
  RUN all words [Each word]

  SCENARIO OUTLINE: Each word
    THEN {word} is said
    PER [word] IN {first.both}
      IN PARALLEL {2}
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("API_TOKEN", PLACEHOLDER)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/say.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text('[use]\nsteps = ["steps/"]\n')
    return tmp_path


def flow(root: Path, text: str) -> Path:
    path = root / "words.skein"
    path.write_text(text)
    return path


def seen(root: Path, text: str, inputs: dict[str, str] | None = None) -> list[str]:
    """What a person sees at the end, in a terminal of 100 columns."""
    stream = Terminal()
    console = Console(stream)
    console.screen = replace(console.screen, color=True, person=True, moves=True, width=100)
    assert console.view is not None
    console.view.screen = console.screen
    run = Skein(root, wait="exit").run(flow(root, text), console=console, inputs=inputs)
    assert not run.problems, run.explain()
    return [plain(line).rstrip() for line in screen_of(stream.getvalue())]


def test_a_person_sees_each_line_with_its_state_and_time(root: Path) -> None:
    lines = seen(root, SAID)
    assert lines[:2] == ["words.skein  2 lines", ""]
    assert re.fullmatch(r"ok       line 2 +one is said +\d\.\d s", lines[2])
    assert lines[3].startswith("         said one with ***")
    assert re.fullmatch(r"ok       line 4 +\{first\.word\} is said +\d\.\d s", lines[4])
    assert re.fullmatch(r"passed   2 lines in \d\.\d s", lines[7])
    assert not any("running" in line or PLACEHOLDER in line for line in lines)


def test_a_person_sees_why_a_line_failed(root: Path) -> None:
    lines = seen(root, "FLOW: Words\n  THEN wrong is said\n")
    assert lines[2].startswith("failed   line 2")
    assert lines[3] == "         try 1 failed: the word is wrong"
    assert lines[5].startswith("failed   1 line in ")


def test_a_line_that_waits_stays_with_its_deadline(root: Path) -> None:
    lines = seen(root, WAITS, {"answer": "no.txt"})
    waiting = next(n for n, line in enumerate(lines) if line.startswith("waiting  line 3"))
    assert re.fullmatch(r" {9}until \d+ \w+( \d{4})?, \d\d:\d\d at the latest", lines[waiting + 1])


def test_passes_at_once_have_a_row_each(root: Path) -> None:
    rows = [line for line in seen(root, AT_ONCE) if line.startswith("ok ")]
    told = [re.split(r" {2,}", row)[1:4] for row in rows]
    assert [words[:2] for words in told[:2]] == [
        ["line 2", "one is said"],
        ["line 4", "RUN all words [Each word]"],
    ]
    assert sorted(told[2:]) == [
        ["line 7", "{word} is said", "Each word 1"],
        ["line 7", "{word} is said", "Each word 2"],
    ]


def test_a_program_gets_a_line_when_a_line_ends(root: Path) -> None:
    stream = io.StringIO()
    Skein(root).run(flow(root, SAID), console=Console(stream))
    out = stream.getvalue().splitlines()
    begun = out.index("line 2: THEN one is said")
    ended = next(n for n, line in enumerate(out) if re.fullmatch(r"line 2: ok in \d+\.\d s", line))
    assert (
        begun
        < out.index("first | said one with ***")
        < ended
        < out.index("line 4: AND {first.word} is said")
    )


def test_a_failed_run_says_where_why_and_what_to_do(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = flow(root, FAILS)
    assert cli.main(["run", str(path)]) == 1
    captured = capsys.readouterr()
    run_id = Skein(root).last_run()
    assert captured.err.splitlines() == [
        f"{path}:3:3: error: this word is not said",
        "  The step ended with an error.",
        f"  Correct it, then run from this line: skein rerun {run_id} --from 3",
    ]
    assert "  failure: " in captured.out


def test_the_word_failed_stands_in_the_terminal_when_the_output_goes_to_a_file(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("NO_COLOR", "CI"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm-256color")
    terminal, file = Terminal(), io.StringIO()
    monkeypatch.setattr("sys.stderr", terminal)
    monkeypatch.setattr("sys.stdout", file)
    assert cli.main(["run", str(flow(root, FAILS))]) == 1
    assert "\x1b" not in file.getvalue() and "Run failed" in file.getvalue()
    assert terminal.getvalue().startswith("\x1b[31mfailed\x1b[0m   \x1b[1mwords.skein:3:3\x1b[0m")


def test_the_command_of_a_failure_goes_on_from_there(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = flow(root, FAILS)
    assert cli.main(["run", str(path)]) == 1
    command = capsys.readouterr().err.splitlines()[-1].partition("skein ")[2].split()
    flow(root, FAILS.replace("never", "two"))
    assert cli.main(command) == 0


def test_a_run_that_waits_says_how_to_go_on(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = flow(root, WAITS)
    try:
        assert cli.main(["run", str(path), "--input", "answer=no.txt", "--wait", "exit"]) == 3
        run_id = Skein(root).last_run()
        plainly = f"waiting at line 3; continue: skein resume {run_id}"
        assert capsys.readouterr().out.splitlines()[-1] == plainly
        arguments = ["run", str(path), "--input", "answer=no.txt", "--wait", "exit"]
        assert cli.main([*arguments, "--color", "always"]) == 3
        (other,) = {run["id"] for run in Skein(root).list_runs()} - {run_id}
        last = plain(capsys.readouterr().out.splitlines()[-1])
        said = f"nothing runs while it waits; go on later with: skein resume {other}"
        assert last == " " * 9 + said
    finally:
        set_color("auto")
