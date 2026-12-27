"""`skein export` of a run whose files were in a `memory://` store."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.testing import MemoryStore

STEP = '''from skein import Result, then
from skein.sdk.step import File


@then("write", outputs={"f": File})
def write(ctx):
    """Write a file."""
    (ctx.workdir / "a.txt").write_text("x")
    return Result(0, outputs={"f": File(ctx.workdir / "a.txt")})
'''


def test_it_says_where_the_files_were(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEP)
    (tmp_path / "skein.toml").write_text(
        '[store]\nurl = "memory://export"\n'
        '[executors.far]\ntype = "remote-test"\nstore = "sync"\nproject = "snapshot"\n'
    )
    (tmp_path / "f.skein").write_text("FLOW: F\n  THEN write\n  RETURN {write.f} AS [f]\n")
    monkeypatch.chdir(tmp_path)
    run = Skein(tmp_path).run("f.skein", on="far", follow=True)
    assert run.status == "passed", run.explain()
    MemoryStore.roots.clear()  # the process that had the objects has ended
    assert main(["export", "last", "out"]) == 2
    said = capsys.readouterr().err
    assert "memory://export" in said and "[store] url" in said
