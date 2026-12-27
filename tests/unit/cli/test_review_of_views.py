"""What a person reads of a handler, a shared end, a quoted text and a command in a job."""

import io
from pathlib import Path

import pytest

from skein import look
from skein.cli.common import run_named
from skein.look.command import UV
from skein.look.run import Row
from skein.look.screen import CODE, set_color
from skein.storage.logs import Console, Ending


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


def result(monkeypatch: pytest.MonkeyPatch, handled: bool) -> str:
    for name in ("CI", "NO_COLOR"):
        monkeypatch.delenv(name, raising=False)
    stream = Terminal()
    console = Console(stream)
    console.end_line(Row(("a", 9), 9, "Write letters 1", "the letter"), "failed", 0.1)
    console.end_line(Row(("b", 14), 14, "Write letters 2", "the letter"), "ok", 0.1)
    if handled:
        console.handled(9, "Note")
    console.ended(Ending("r", "passed", 0, (), 2, 0, {}, "/tmp/r"))
    return CODE.sub("", stream.getvalue())


def test_only_what_the_engine_recorded_is_a_handler(monkeypatch: pytest.MonkeyPatch) -> None:
    assert ", so [" not in result(monkeypatch, handled=False)
    assert "line 9 failed, so [Note] ran" in result(monkeypatch, handled=True)


def test_a_damaged_run_still_shares_its_end(tmp_path: Path) -> None:
    for name in ("20261224-022447-fc96", "20261225-022447-fc96"):
        (tmp_path / name).mkdir()

    class Runs:
        def list_runs(self) -> list[dict[str, str]]:
            return [{"id": "20261225-022447-fc96"}]  # the other one cannot be read

        def runs_dir(self) -> Path:
            return tmp_path

    with pytest.raises(ValueError, match="2 runs end in"):
        run_named(Runs(), "fc96")


def test_a_text_in_quotes_keeps_its_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    here = Path.cwd()
    set_color("always")
    try:
        look.failure(f"the value '{here}/a' is not {here}/b", "", "")
    finally:
        set_color()

    assert f"the value '{here}/a' is not b" in CODE.sub("", capsys.readouterr().err)


def test_a_job_of_a_ci_keeps_the_plain_words(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(UV, "1")
    monkeypatch.setenv("CI", "true")

    assert look.command("skein show last") == "skein show last"
