"""Source plugins and the URIs of a run (docs/19 · Remote storage)."""

import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.sdk import Source
from tests.support.sources import MemSource, register

STEPS = '''from pathlib import Path
from skein import File, Result, then


@then("name {a:file}", outputs={"path": str, "name": str, "error": str})
def name(ctx, a):
    """Name it."""
    try:
        a.read_text()
        error = ""
    except ValueError as found:
        error = str(found)
    return Result(0, outputs={"path": str(a.path), "name": a.name, "error": error})


@then("count {all:files}", outputs={"count": int})
def count(ctx, all):
    """Count."""
    return Result(0, outputs={"count": len(all)})


@then("point at {uri}", outputs={"file": File})
def point(ctx, uri):
    """Give a remote file."""
    return Result(0, outputs={"file": File(uri)})


@then("open {f:folder}")
def opened(ctx, f):
    """Open."""
    return Result(0)
'''
DRIVER = '''from skein import Driver, Settings, capability, setting


class Mem(Driver):
    """A store."""

    name = "store"

    class Config(Settings):
        endpoint: str = setting("http://a", doc="Where.")
        token: str = setting(secret=True, doc="The token.")

    @capability(read_only=True)
    def read(self, uri: str) -> str:
        """Read."""
'''
TWO = (
    "FLOW: F\n  THEN name {input.a}\n    AS [x]\n  THEN name {input.a}\n    AS [y]\n"
    "  THEN count {input.a}\n    AS [z]\n"
)


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "f.skein").write_text(TWO)
    return tmp_path


def codes(root: Path, **inputs: Any) -> list[str]:
    return [p.code for p in Skein(root).plan("f.skein", inputs).problems]


def test_a_plugin_is_a_source() -> None:
    assert isinstance(MemSource({}), Source)


def test_a_uri_is_asked_at_the_start_and_the_end_of_a_run(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    plugin = MemSource({"mem://b/a.txt": "v1"})
    register(monkeypatch, plugin)
    sk = Skein(root)
    run = sk.run("f.skein", inputs={"a": "mem://b/a.txt"})
    assert run.status == "passed", run.explain()
    asked = [("exists", "mem://b/a.txt"), ("fingerprint", "mem://b/a.txt")]
    assert plugin.calls == asked * 2
    assert run.outputs("x")["path"] == "mem://b/a.txt" and run.outputs("x")["name"] == "a.txt"
    assert "read it through a driver" in run.outputs("x")["error"]
    assert run.outputs("z") == {"count": 1}
    assert run.dir is not None
    job = json.loads(next((run.dir / "steps").glob("0001-*/**/job.json")).read_text())
    assert job["params"]["a"] == {"$file": "mem://b/a.txt", "root": "uri", "fingerprint": "v1"}
    sk.run("f.skein", inputs={"a": "mem://b/a.txt"})
    assert len(plugin.calls) == 8  # a new run asks again


def test_problems(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    register(monkeypatch, MemSource({}))
    assert codes(root, a="mem://b/gone.txt") == ["P037"]
    assert codes(root, a="other://b/a.txt") == ["P038"]
    (root / "f.skein").write_text("FLOW: F\n  THEN open mem://b\n")
    (problem,) = Skein(root).plan("f.skein").problems
    assert problem.code == "P037" and "not supported yet" in problem.message
    assert problem.location is not None and problem.location.line == 2


@pytest.mark.parametrize("plugins", [(MemSource({}), MemSource({})), (OSError("no lib"),), (3,)])
def test_a_plugin_that_cannot_be_used(
    root: Path, monkeypatch: pytest.MonkeyPatch, plugins: tuple[Any, ...]
) -> None:
    register(monkeypatch, *plugins)
    with pytest.warns(UserWarning, match="source plugin 'mem' is not used") as found:
        assert codes(root, a="mem://b/a.txt") == ["P038"]
    assert len(found) == 1


@pytest.mark.parametrize(
    ("toml", "binding"),
    [("", "mem"), ('[sources.mem]\nbinding = "store"\n', "store")],
)
def test_the_settings_of_the_binding(
    root: Path, monkeypatch: pytest.MonkeyPatch, toml: str, binding: str
) -> None:
    (root / "stores.py").write_text(DRIVER)
    monkeypatch.syspath_prepend(str(root))
    (root / "skein.toml").write_text(f'[drivers.{binding}]\nuse = "stores:Mem"\n{toml}')
    plugin = MemSource({"mem://b/a.txt": "v1"})
    register(monkeypatch, plugin)
    planned = Skein(root).plan("f.skein", {"a": "mem://b/a.txt"})
    assert planned.problems == () and [p.code for p in planned.warnings] == ["C003"]
    assert plugin.calls == []  # a plugin without its secret is not asked
    monkeypatch.setenv(f"SKEIN_DRIVERS__{binding.upper()}__TOKEN", "hush-hush")
    run = Skein(root).run("f.skein", inputs={"a": "mem://b/a.txt"})
    assert run.status == "passed", run.explain()
    assert plugin.settings["token"] == "hush-hush" and plugin.settings["endpoint"] == "http://a"
    assert run.dir is not None
    texts = [p.read_text() for p in run.dir.rglob("*") if p.is_file()]
    assert not [text for text in texts if "hush-hush" in text]


def test_an_error_of_the_plugin_hides_the_secret(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (root / "stores.py").write_text(DRIVER)
    monkeypatch.syspath_prepend(str(root))
    (root / "skein.toml").write_text('[drivers.mem]\nuse = "stores:Mem"\n')
    monkeypatch.setenv("SKEIN_DRIVERS__MEM__TOKEN", "hush-hush")

    class Broken(MemSource):
        def exists(self, uri: str, settings: Any) -> bool:
            raise OSError(f"denied for {settings['token']}")

    register(monkeypatch, Broken({}))
    (problem,) = Skein(root).plan("f.skein", {"a": "mem://b/a.txt"}).problems
    assert problem.code == "P037" and "denied for ***" in problem.message


def test_a_faked_binding_asks_nothing(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / "stores.py").write_text(DRIVER)
    (root / "answers.yaml").write_text("{}\n")
    monkeypatch.syspath_prepend(str(root))
    (root / "skein.toml").write_text('[drivers.mem]\nuse = "stores:Mem"\n')
    plugin = MemSource({})
    register(monkeypatch, plugin)
    sk = Skein(root, drivers={"mem": "fake:answers.yaml"})
    run = sk.run("f.skein", inputs={"a": "mem://b/a.txt"})
    assert run.status == "passed", run.explain()
    assert plugin.calls == []


def test_a_remote_file_a_step_gives(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    register(monkeypatch, MemSource({"mem://b/a.txt": "v1"}))
    (root / "f.skein").write_text(
        "FLOW: F\n  THEN point at {input.uri}\n    AS [p]\n  THEN name {p.file}\n    AS [x]\n"
    )
    assert Skein(root).run("f.skein", inputs={"uri": "mem://b/a.txt"}).status == "passed"
    failed = Skein(root).run("f.skein", inputs={"uri": "mem://b/gone.txt"})
    assert failed.failure is not None and "P037" in (failed.failure.message or "")


def test_an_outline_over_a_uri_says_what_to_write(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    plugin = MemSource({"mem://b/a.csv": "v1"})
    register(monkeypatch, plugin)
    (root / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: Main\n    RUN [Items]\n\n"
        "  SCENARIO OUTLINE: Items\n    THEN name {x.a}\n    PER [x] IN {input.a}\n"
    )
    monkeypatch.chdir(root)
    assert main(["run", "f.skein", "--input", "a=mem://b/a.csv"]) == 1
    assert "write PER over the Rows of that step" in capsys.readouterr().out
    assert len(plugin.calls) == 4  # at the start and the end


def test_an_unknown_binding(root: Path) -> None:
    (root / "skein.toml").write_text('[sources.mem]\nbinding = "nope"\n')
    assert "unknown driver binding 'nope'" in str(Skein(root).problems)
