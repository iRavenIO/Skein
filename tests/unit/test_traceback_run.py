"""A step that raises: a person sees where, and every other reader gets the whole traceback."""

import io
from pathlib import Path

import pytest

from skein.api.skein import Skein
from skein.storage.logs import Console
from tests.look.picture import screen_of
from tests.unit.look.support import Terminal, plain

STEPS = """from skein import when


@when("the printer prints")
def prints(ctx):
    raise RuntimeError("the printer has no paper")
"""


def output(root: Path, stream: io.StringIO) -> str:
    (root / "steps").mkdir()
    (root / "steps" / "shop.py").write_text(STEPS)
    (root / "skein.toml").write_text("[project]\n")
    (root / "a.skein").write_text("FLOW: a\n\n  WHEN the printer prints\n")
    Skein(root).run("a.skein", console=Console(stream))
    return stream.getvalue()


def test_a_person_sees_where_it_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("CI", "NO_COLOR", "TERM"):
        monkeypatch.delenv(name, raising=False)
    seen = [plain(line).strip() for line in screen_of(output(tmp_path, Terminal()))]
    assert "steps/shop.py:6 in prints" in seen
    assert "try 1 failed: the printer has no paper" in seen
    assert not any(line.startswith("RuntimeError") for line in seen)
    assert not any(line.startswith(("Traceback", "File", "raise ")) for line in seen)


def test_a_pipe_gets_every_line(tmp_path: Path) -> None:
    text = output(tmp_path, io.StringIO())
    assert "| Traceback (most recent call last):" in text
    assert "| RuntimeError: the printer has no paper" in text
