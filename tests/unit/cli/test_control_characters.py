"""A text of others cannot move the cursor of a terminal (docs/10 · Control characters)."""

import json
import re
from pathlib import Path

import pytest

from skein.cli import main
from skein.look.screen import OWN, one_line

FOREIGN = "\x1b]0;title\x07\x00\x9b2J\x7f over\rwritten \u202eback \ud800 می\u200cشود"
UNSAFE = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069\ud800-\udfff]"
)

STEPS = f"""from skein import then
from skein.sdk import DriverError


@then("ask it")
def ask(ctx):
    'One step.'
    raise DriverError("the service said " + {FOREIGN!r} + "\\nand more", kind="unavailable")


@then("break it")
def broken(ctx):
    'One step.'
    raise RuntimeError("the service said " + {FOREIGN!r})


@then("print it")
def says(ctx):
    'One step.'
    print("own \\x1b[35mcolour\\x1b[0m")
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("CI", "GITLAB_CI", "GITHUB_ACTIONS", "FORCE_COLOR", "NO_COLOR"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "steps").mkdir()
    (tmp_path / "flows").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text("")
    for name, step in (("ask", "ask it"), ("broken", "break it"), ("says", "print it")):
        (tmp_path / f"flows/{name}.skein").write_text(f"FLOW: F\n  THEN {step}\n")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def printed(capsys: pytest.CaptureFixture[str], *args: str) -> str:
    main(list(args))
    both = capsys.readouterr()
    return both.out + both.err


def safe(text: str) -> None:
    """No control character but the codes of Skein."""
    assert not UNSAFE.findall(OWN.sub("", text)), ascii(text)


@pytest.mark.parametrize("color", ["never", "always"])
@pytest.mark.parametrize("flow", ["ask", "broken"])
def test_run_and_show(
    root: Path, capsys: pytest.CaptureFixture[str], color: str, flow: str
) -> None:
    for args in (["run", f"flows/{flow}.skein"], ["show", "last"], ["show", "last", "2"]):
        text = printed(capsys, *args, "--color", color)
        safe(text)
        if args == ["show", "last"] and color == "never":
            continue  # for a program it has no message of an error
        assert "the service said" in text and "می\u200cشود" in text
        if color == "never":
            assert "\\x1b]0;title\\x07\\x00\\x9b2J\\x7f" in text and "\\u202e" in text


def test_a_new_line_of_an_error_stays(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert re.search(r"\\ud800 می\u200cشود\n\s*and more", printed(capsys, "run", "flows/ask.skein"))


def test_what_a_step_prints_stays(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "own \x1b[35mcolour\x1b[0m" in printed(capsys, "run", "flows/says.skein")


@pytest.mark.parametrize("color", ["never", "always"])
def test_check(root: Path, capsys: pytest.CaptureFixture[str], color: str) -> None:
    (root / "steps/bad.py").write_text(f"raise RuntimeError({FOREIGN!r})\n")
    text = printed(capsys, "check", "--color", color)
    safe(text)
    assert "title" in text


def test_half_a_surrogate_pair_does_not_end_the_job(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["run", "flows/ask.skein"]) == 1
    assert "\\ud800" in capsys.readouterr().out


def test_json_escapes_them(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for args in (["run", "flows/ask.skein", "--json"], ["show", "last", "--json"]):
        main(args)
        out = capsys.readouterr().out
        safe(out)
        assert "\\u009b" in out and "\\u202e" in out and "\\u007f" in out
        data = json.loads(out)
        assert "the service said" in json.dumps(data)


def test_one_line_keeps_the_joiners() -> None:
    assert one_line("می\u200cشود 👩\u200d💻\x1b") == "می\u200cشود 👩\u200d💻 "


def test_no_command_prints_past_the_screen() -> None:
    """`print` in a command takes only what `json_text` or the catalog made; else use `emit`."""
    source = Path(__file__).parents[3] / "src/skein"
    for path in [*(source / "cli").glob("*.py"), source / "api/probing.py"]:
        for found in re.finditer(r"(?<![\w.])print\(\s*(\w+)", path.read_text()):
            assert found[1] in ("json_text", "catalog_json"), f"{path.name}: {found[0]}"
