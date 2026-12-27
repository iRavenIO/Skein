"""Stage 13, T13.13: the result cache."""

from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.cli import main
from skein.worker import cache as cache_module
from tests.features.support import feature
from tests.support.drivers import (  # noqa: F401
    SECRET,
    clean_environment,
    set_environment,
    settings_project,
    write_settings,
)

CODE = '''
from pathlib import Path

from skein import File, Result, then

CALLS = Path({calls!r})


def count(name):
    with CALLS.open("a") as stream:
        stream.write(name + "\\n")


@then(
    "cached describe {{text}}",
    drivers={{"notes": ["describe"]}},
    cache=True,
    outputs={{"url": str, "token": str, "file": File}},
)
def cached_describe(ctx, text):
    """Ask the driver, once per answer."""
    count("describe")
    answer = ctx.drivers.notes.describe(text)
    path = Path(ctx.workdir) / "answer.txt"
    path.write_text(answer["url"] + " " + text)
    ctx.metrics.add("answers", 1)
    return Result(0, outputs={{"url": answer["url"], "token": answer["token"], "file": File(path)}})


@then("cached read {{f:file}}", cache=True, outputs={{"size": int}})
def cached_read(ctx, f):
    """Read a file."""
    count("read")
    return Result(0, outputs={{"size": len(f.read_text())}})


@then("cached remember {{text}}", drivers={{"notes": ["remember"]}}, cache=True)
def cached_remember(ctx, text):
    """Write a note: not safe to repeat, so not cached."""
    count("remember")
'''


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    set_environment(monkeypatch)
    project = settings_project(tmp_path)
    calls = tmp_path / "calls.txt"
    with (project / "steps/local.py").open("a") as stream:
        stream.write(CODE.format(calls=str(calls)))
    return project


def calls(root: Path) -> list[str]:
    path = root.parent / "calls.txt"
    return path.read_text().splitlines() if path.exists() else []


def go(root: Path, body: str, *, cache: bool = True, dry_run: bool = False, **inputs: Any) -> Any:
    path = feature(root, "\n  SCENARIO: Main\n" + body)
    sk = Skein(root, runs=root.parent / "runs")
    return sk.run(path, inputs, executor="inline", cache=cache, dry_run=dry_run)


DESCRIBE = "    THEN cached describe hello\n      AS [d]\n"


@pytest.mark.own_executor
def test_a_second_run_does_not_call_the_step_and_has_the_same_outputs(root: Path) -> None:
    first = go(root, DESCRIBE)
    assert first.status == "passed", first.explain()
    assert calls(root) == ["describe"]
    second = go(root, DESCRIBE)
    assert second.status == "passed", second.explain()
    assert calls(root) == ["describe"]  # not called again
    a, b = first.outputs("d"), second.outputs("d")
    assert (a["url"], a["token"]) == (b["url"], b["token"])
    # The File output is copied into the new run's workdir.
    assert b["file"]["root"] == "run"
    assert second.dir != first.dir
    assert (second.dir / b["file"]["$file"]).read_text() == "https://env.example hello"
    assert (first.dir / a["file"]["$file"]).read_text() == "https://env.example hello"
    # A hit counts no metrics, and the attempt's result says it was cached.
    assert first.context is not None and first.context.metrics == {
        "answers": 1,
        "driver_calls": 1,
    }
    assert second.context is not None and second.context.metrics == {}
    result = (second.dir / "steps/0001-d/attempt-1/result.json").read_text()
    assert '"cached": true' in result


def test_a_changed_parameter_misses(root: Path) -> None:
    go(root, DESCRIBE)
    go(root, "    THEN cached describe other\n      AS [d]\n")
    assert calls(root) == ["describe", "describe"]


@pytest.mark.own_executor
def test_a_changed_input_file_misses_and_the_same_content_hits(root: Path) -> None:
    (root / "data").mkdir(exist_ok=True)
    body = "    THEN cached read data/a.txt\n      AS [r]\n"
    (root / "data/a.txt").write_text("one")
    go(root, body)
    (root / "data/a.txt").write_text("three")
    go(root, body)
    assert calls(root) == ["read", "read"]
    (root / "data/a.txt").write_text("one")
    again = go(root, body)
    assert calls(root) == ["read", "read"] and again.outputs("r") == {"size": 3}


def test_a_changed_driver_setting_misses(root: Path) -> None:
    go(root, DESCRIBE)
    write_settings(root, "notes", "url: https://other.example\n")
    go(root, DESCRIBE)
    assert calls(root) == ["describe", "describe"]


@pytest.mark.own_executor
def test_a_changed_step_misses(root: Path) -> None:
    go(root, DESCRIBE)
    go(root, DESCRIBE)
    assert calls(root) == ["describe"]
    local = root / "steps/local.py"
    local.write_text(local.read_text().replace("Ask the driver, once per answer.", "Ask it."))
    changed = go(root, DESCRIBE)
    assert changed.status == "passed", changed.explain()
    assert calls(root) == ["describe", "describe"]  # the description is part of the step hash
    go(root, DESCRIBE)
    assert calls(root) == ["describe", "describe"]


@pytest.mark.own_executor
def test_a_secret_is_not_part_of_the_key_and_is_in_no_cache_file(
    root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    go(root, DESCRIBE)
    set_environment(monkeypatch, SKEIN_DRIVERS__NOTES__TOKEN="a-different-token-4711")
    second = go(root, DESCRIBE)
    assert second.status == "passed", second.explain()
    assert calls(root) == ["describe"]  # another secret value still hits
    folder = root.parent / "runs/.cache"
    texts = [p.read_text() for p in folder.rglob("*") if p.is_file()]
    assert texts and not any(SECRET in t or "a-different-token-4711" in t for t in texts)


def test_no_cache_and_the_default_of_run_flow(root: Path) -> None:
    go(root, DESCRIBE)
    go(root, DESCRIBE, cache=False)
    assert calls(root) == ["describe", "describe"]
    from skein.testing import run_flow

    path = feature(root, "\n  SCENARIO: Main\n" + DESCRIBE)
    run_flow(path, root=root)
    run_flow(path, root=root)
    assert calls(root) == ["describe"] * 4  # run_flow does not cache unless asked


def test_a_step_that_is_not_safe_on_its_line_is_p032(root: Path) -> None:
    path = feature(root, "\n  SCENARIO: Main\n    THEN cached remember hello\n")
    problems = Skein(root).plan(path).problems
    assert [p.code for p in problems] == ["P032"]


@pytest.mark.own_executor
def test_a_dry_run_neither_reads_nor_writes_the_cache(root: Path) -> None:
    go(root, DESCRIBE, dry_run=True)
    assert not (root.parent / "runs/.cache").exists()  # a dry run writes nothing
    assert calls(root) == ["describe"]  # a read-only step runs in a dry run
    go(root, DESCRIBE)
    assert (root.parent / "runs/.cache").is_dir()
    go(root, DESCRIBE, dry_run=True)
    assert calls(root) == ["describe"] * 3  # and it does not read what was written


@pytest.mark.own_executor
def test_skein_cache_clear_and_the_cache_is_not_a_run(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    go(root, DESCRIBE)
    sk = Skein(root, runs=root.parent / "runs")
    assert (root.parent / "runs/.cache").is_dir()
    assert all(r["id"] != ".cache" for r in sk.list_runs())
    assert sk.clear_cache() == root.parent / "runs/.cache"
    assert not (root.parent / "runs/.cache").exists() and sk.clear_cache() is None
    go(root, DESCRIBE)
    assert calls(root) == ["describe", "describe"]
    monkeypatch.chdir(root)
    config = root / "skein.toml"
    config.write_text(config.read_text() + '\n[store]\nurl = "file://../runs"\n')
    assert main(["cache", "clear"]) == 0
    assert not (root.parent / "runs/.cache").exists()
    assert "removed" in capsys.readouterr().out


def test_the_cache_setting_and_a_broken_entry(root: Path) -> None:
    config = root / "skein.toml"
    config.write_text(config.read_text().replace("[skein]\n", "[skein]\ncache = false\n", 1))
    sk = Skein(root, runs=root.parent / "runs")
    assert sk.config.cache is False
    path = feature(root, "\n  SCENARIO: Main\n" + DESCRIBE)
    sk.run(path, executor="inline")
    sk.run(path, executor="inline")
    assert calls(root) == ["describe", "describe"]  # off by the project setting
    sk.run(path, executor="inline", cache=True)
    # A broken entry is a miss, not a failure.
    for entry in (root.parent / "runs/.cache").rglob("result.json"):
        entry.write_text("{not json")
    again = sk.run(path, executor="inline", cache=True)
    assert again.status == "passed" and calls(root).count("describe") == 4
    assert cache_module.FOLDER == ".cache"
