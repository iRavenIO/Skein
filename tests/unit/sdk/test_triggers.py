"""T20.7: trigger writers, the writer `crontab`, and `Skein.triggers` (docs/18 · Trigger
packages)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Skein
from skein.api.triggers import TriggerFiles
from skein.builtin.crontab import Crontab
from skein.sdk.triggers import (
    EVERY_DAY_ID,
    EVERY_ID,
    ProjectInfo,
    StartLine,
    Trigger,
    cron_of,
    load_triggers,
)
from skein.testing import trigger_contract
from tests.support.v021 import project, write


def every(seconds: float, flow: str = "flows/a.skein") -> StartLine:
    return StartLine(flow, "every", {"interval": seconds}, EVERY_ID)


def daily(time: str, flow: str = "flows/a.skein") -> StartLine:
    return StartLine(flow, "every_day", {"time": time}, EVERY_DAY_ID)


OPENED = '''from skein import Result, start


@start("when a request is opened in {repo}")
def opened(ctx, repo, event: str = ""):
    """A request."""
    return Result(0)
'''


class Forge:
    """A writer for the start step above."""

    name = "forge"

    def accepts(self, start: StartLine) -> bool:
        return start.step == "opened"

    def write(self, starts: Any, project: ProjectInfo) -> dict[str, str]:
        if not starts:
            return {}
        return {"ci/forge.yml": "".join(f"{s.params['repo']}: {s.flow}\n" for s in starts)}

    def listen(self, starts: Any, on_event: Any) -> None:
        raise NotImplementedError


TestCrontab = trigger_contract(Crontab)
TestForge = trigger_contract(
    Forge, starts=[StartLine("flows/a.skein", "opened", {"repo": "shop"}, "forge:opened")]
)


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (60, "* * * * *"),
        (300, "*/5 * * * *"),
        (1800, "*/30 * * * *"),
        (3600, "0 * * * *"),
        (7200, "0 */2 * * *"),
        (43200, "0 */12 * * *"),
        (86400, "0 0 * * *"),
        (604800, "0 0 * * 0"),
        (90, None),  # no whole minute
        (420, None),  # 7 min: the last round of an hour would be shorter
        (18000, None),  # 5 h: the same with a day
        (172800, None),  # 2 days: the same with a month
        (0, None),
    ],
)
def test_the_cron_text_of_an_interval(seconds: float, expected: str | None) -> None:
    assert cron_of(every(seconds)) == expected


def test_the_cron_text_of_other_lines() -> None:
    assert cron_of(daily("07:05")) == "5 7 * * *"
    assert cron_of(daily("00:00")) == "0 0 * * *"
    assert cron_of(StartLine("flows/a.skein", "opened", {}, "forge:opened")) is None
    # A step of a project may have the same name and take other parameters.
    assert cron_of(StartLine("flows/a.skein", "every", {"interval": 300}, "steps:every")) is None
    assert cron_of(StartLine("flows/a.skein", "every", {}, EVERY_ID)) is None


def test_the_crontab(tmp_path: Path) -> None:
    info = ProjectInfo("shop", Path("/srv/shop"), "Europe/Berlin")
    found = Crontab().write([daily("07:30", "flows/b.skein"), every(300)], info)
    assert list(found) == ["deploy/skein.crontab"]
    lines = found["deploy/skein.crontab"].splitlines()
    assert [line for line in lines if not line.startswith("#")] == [
        "CRON_TZ=Europe/Berlin",
        "*/5 * * * * cd /srv/shop && skein run flows/a.skein",
        "30 7 * * * cd /srv/shop && skein run flows/b.skein",
    ]
    assert found["deploy/skein.crontab"].endswith("\n")


def test_a_crontab_with_odd_names() -> None:
    """Cron ends a command at `%`, and the shell splits at a space or runs what follows `;`."""
    info = ProjectInfo("shop", Path("/srv/my shop"), "UTC")
    (text,) = Crontab().write([every(300, "flows/100% a;b.skein")], info).values()
    assert text.splitlines()[-1] == (
        "*/5 * * * * cd '/srv/my shop' && skein run 'flows/100\\% a;b.skein'"
    )


def test_a_line_break_starts_no_second_entry() -> None:
    assert not Crontab().accepts(every(300, "flows/a\n* * * * * rm.skein"))
    with pytest.raises(ValueError, match="line break"):
        Crontab().write([every(300)], ProjectInfo("shop", Path("/srv/a\nb"), "UTC"))


def test_the_core_offers_crontab() -> None:
    writers, problems = load_triggers()
    assert isinstance(writers["crontab"], Trigger) and problems == {}


def installed(monkeypatch: pytest.MonkeyPatch, **entries: Any) -> None:
    def entry(name: str, value: Any) -> Any:
        def load() -> Any:
            if isinstance(value, Exception):
                raise value
            return value

        return SimpleNamespace(name=name, load=load, dist=SimpleNamespace(name=f"pkg-{name}"))

    found = [entry("crontab", Crontab), *(entry(n, v) for n, v in entries.items())]
    monkeypatch.setattr("skein.sdk.triggers.entry_points", lambda group: found)


def test_a_writer_that_cannot_be_used(monkeypatch: pytest.MonkeyPatch) -> None:
    installed(monkeypatch, broken=ImportError("no module x"), empty=SimpleNamespace)
    writers, problems = load_triggers()
    assert list(writers) == ["crontab"]
    assert problems == {
        "broken": "pkg-broken: ImportError: no module x",
        "empty": "pkg-empty: it has no name, accepts, write and listen",
    }


def shop(tmp_path: Path, config: str = "") -> Path:
    root = project(tmp_path, OPENED, config)
    write(root, "  START every 5 minutes\n  THEN work one\n", "a.skein")
    write(root, "  START every day at 07:30\n  THEN work {input.what}\n", "b.skein")
    write(root, "  THEN work one\n", "c.skein")
    return root


def test_the_files_of_a_project(tmp_path: Path) -> None:
    root = shop(tmp_path)
    found = Skein(root).triggers()
    assert list(found) == ["deploy/skein.crontab"]
    assert found.problems == () and found.refused == ()
    text = found["deploy/skein.crontab"]
    assert f"*/5 * * * * cd {root.resolve()} && skein run flows/a.skein" in text
    assert "30 7 * * *" in text and "c.skein" not in text
    assert not (root / "deploy").exists()  # who asks writes the files


def test_a_line_that_no_writer_accepts(tmp_path: Path) -> None:
    root = shop(tmp_path)
    path = write(root, "  START when a request is opened in shop\n  THEN work one\n", "d.skein")
    write(root, "  START every 7 min\n  THEN work one\n", "e.skein")
    found = Skein(root).triggers()
    assert [(s.flow, s.step, s.params) for s in found.refused] == [
        ("flows/d.skein", "opened", {"repo": "shop"}),
        ("flows/e.skein", "every", {"interval": 420}),
    ]
    assert [p.code for p in found.problems] == ["R011", "R011"]
    first = found.problems[0]
    assert "START when a request is opened in shop" in first.message
    assert first.location is not None and first.location.file == str(path)
    assert "skein.triggers" in str(first.hint)
    assert "divides an hour or a day" in str(found.problems[1].hint)


def test_only_the_writers_that_are_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    installed(monkeypatch, forge=Forge)
    root = shop(tmp_path, '[config]\ngroup = "acme"\n')
    write(root, "  START when a request is opened in {config.group}/web\n  THEN work one\n")
    found = Skein(root).triggers()
    assert sorted(found) == ["ci/forge.yml", "deploy/skein.crontab"]
    assert found["ci/forge.yml"] == "acme/web: flows/test.skein\n"
    alone = Skein(root).triggers(["forge"])
    assert list(alone) == ["ci/forge.yml"]
    # `crontab` is installed and would take the two schedules, so nothing is missing.
    assert alone.problems == ()
    with pytest.raises(ValueError, match="'nomad'.*crontab, forge"):
        Skein(root).triggers(["nomad"])


class Five(Forge):
    """A platform that starts a schedule every 5 minutes at most."""

    def accepts(self, start: StartLine) -> bool:
        return start.step_id == EVERY_ID and start.params["interval"] >= 300

    def write(self, starts: Any, project: ProjectInfo) -> dict[str, str]:
        found = {"ci/five.yml": " ".join(start.flow for start in starts)}
        starts.clear()  # its list is its own
        return found


def flows(starts: Any) -> list[str]:
    return [start.flow for start in starts]


def test_which_lines_a_writer_took(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """R27: a line that one writer refuses and another accepts is not in `refused`."""
    installed(monkeypatch, five=Five)
    root = shop(tmp_path)
    write(root, "  START every 2 minutes\n  THEN work one\n", "often.skein")
    found = Skein(root).triggers(["five"])
    assert (list(found), found.refused, found.problems) == (["ci/five.yml"], (), ())
    assert list(found.accepted) == ["five"]  # those that were asked
    assert flows(found.accepted["five"]) == ["flows/a.skein"]
    missed = [start for start in found.starts if start not in found.accepted["five"]]
    assert flows(missed) == ["flows/b.skein", "flows/often.skein"]
    both = Skein(root).triggers()
    assert {name: flows(lines) for name, lines in both.accepted.items()} == {
        "crontab": ["flows/a.skein", "flows/b.skein", "flows/often.skein"],
        "five": ["flows/a.skein"],
    }


def test_a_writer_that_took_no_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    installed(monkeypatch, five=Five)
    root = project(tmp_path, OPENED)
    write(root, "  START every 2 minutes\n  THEN work one\n")
    found = Skein(root).triggers(["five"])
    assert (dict(found), found.accepted, flows(found.starts)) == (
        {},
        {"five": ()},
        ["flows/test.skein"],
    )


def test_a_line_that_nobody_takes_is_one_of_all_lines(tmp_path: Path) -> None:
    root = shop(tmp_path)
    write(root, "  START every 7 min\n  THEN work one\n", "e.skein")
    found = Skein(root).triggers()
    assert flows(found.starts) == ["flows/a.skein", "flows/b.skein", "flows/e.skein"]
    assert flows(found.refused) == ["flows/e.skein"]
    assert flows(found.accepted["crontab"]) == ["flows/a.skein", "flows/b.skein"]


def test_a_writer_that_cannot_say_what_it_takes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is not in `accepted`: an empty entry would say that it refused every line."""

    class Writer(Forge):
        def accepts(self, start: StartLine) -> bool:
            raise RuntimeError("no idea")

    installed(monkeypatch, forge=Writer, broken=ImportError("no module x"))
    found = Skein(shop(tmp_path)).triggers()
    assert list(found.accepted) == ["crontab"]
    assert [p.code for p in found.problems] == ["R012", "R012"]


def test_an_answer_made_as_before_has_the_new_parts_empty() -> None:
    found = TriggerFiles({"a": "b"}, (every(300),), ())
    assert (found.accepted, found.starts) == ({}, ())


def test_a_parameter_that_only_a_run_knows_is_left_out(tmp_path: Path) -> None:
    root = project(tmp_path, OPENED)
    write(root, "  START when a request is opened in {input.repo}\n  THEN work one\n")
    (start,) = Skein(root).triggers().refused
    assert start.params == {}


def test_a_secret_is_no_parameter(tmp_path: Path) -> None:
    root = project(tmp_path, OPENED)
    (root / "config").mkdir()
    (root / "config/schema.py").write_text(
        "from skein import Settings, setting\n\n\n"
        'class Project(Settings):\n    token: str = setting(secret=True, doc="A token.")\n'
    )
    write(root, "  START when a request is opened in {config.token}\n  THEN work one\n")
    (start,) = Skein(root).triggers().refused
    assert start.params == {}


class Bad(Forge):
    def accepts(self, start: StartLine) -> bool:
        return True


@pytest.mark.parametrize(
    ("path", "content", "message"),
    [
        ("/etc/crontab", "x", "outside the project"),
        ("../x", "x", "outside the project"),
        ("deploy/skein.crontab", "x", "crontab writes it too"),
        ("a.yml", b"x", "no text"),
    ],
)
def test_a_file_that_a_writer_may_not_give(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str, content: Any, message: str
) -> None:
    class Writer(Bad):
        def write(self, starts: Any, project: ProjectInfo) -> dict[str, str]:
            return {path: content}

    installed(monkeypatch, forge=Writer)
    found = Skein(shop(tmp_path)).triggers()
    (problem,) = found.problems
    assert problem.code == "R012" and message in problem.message
    assert list(found) == ["deploy/skein.crontab"]


def test_a_writer_that_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    class Writer(Bad):
        def write(self, starts: Any, project: ProjectInfo) -> dict[str, str]:
            raise RuntimeError("no image")

    installed(monkeypatch, forge=Writer, broken=ImportError("no module x"))
    found = Skein(shop(tmp_path)).triggers()
    assert [p.code for p in found.problems] == ["R012", "R012"]
    assert "broken" in found.problems[0].message and "no module x" in found.problems[0].message
    assert "RuntimeError: no image" in found.problems[1].message
    assert list(found) == ["deploy/skein.crontab"]


def test_a_flow_that_cannot_be_read(tmp_path: Path) -> None:
    root = shop(tmp_path)
    write(root, "  START every 5 lightyears\n  THEN work one\n", "d.skein")
    found = Skein(root).triggers()
    assert [p.code for p in found.problems] == ["P004"] and found.refused == ()
    assert "flows/a.skein" in found["deploy/skein.crontab"]


def test_the_contract_finds_faults(tmp_path: Path) -> None:
    def refuses(cls: type, test: str, *given: Any) -> None:
        contract = trigger_contract(cls, starts=[every(300)])
        with pytest.raises((AssertionError, pytest.fail.Exception)):
            getattr(contract(), test)(*given)

    def giving(files: dict[Any, Any]) -> type:
        return type("Giving", (Bad,), {"write": lambda self, starts, project: files})

    refuses(Bad, "test_it_refuses_a_step_it_does_not_know")
    refuses(giving({}), "test_every_flow_is_in_a_file")
    refuses(giving({"/etc/crontab": "x"}), "test_its_files_are_in_the_project")
    refuses(giving({"a": b"x"}), "test_its_files_are_in_the_project")
    refuses(Forge, "test_it_accepts_its_own_lines")
