"""A cached step over a file on remote storage (docs/19 · Remote storage)."""

from pathlib import Path

import pytest

from skein import Skein
from tests.support.sources import MemSource, register

STEPS = '''from skein import Result, then


@then("read {a:file}", outputs={"path": str}, cache=True)
def read(ctx, a):
    """Read."""
    return Result(0, outputs={"path": str(a.path)})
'''


@pytest.mark.own_executor
def test_row_96_the_fingerprint_is_in_the_cache_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "f.skein").write_text("FLOW: F\n  THEN read {input.a}\n    AS [x]\n")
    plugin = MemSource({"mem://a.txt": "v1", "mem://b.txt": "v1"})
    register(monkeypatch, plugin)

    def cached(uri: str = "mem://a.txt") -> bool:
        run = Skein(tmp_path).run("f.skein", inputs={"a": uri})
        assert run.outputs("x") == {"path": uri}
        return bool(run.executions[0]["attempts"][-1]["result"]["cached"])

    assert [cached(), cached()] == [False, True]
    plugin.objects["mem://a.txt"] = "v2"
    assert [cached(), cached()] == [False, True]
    assert cached("mem://b.txt") is False
