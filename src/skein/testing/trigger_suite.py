"""`trigger_contract`: what every trigger writer must do (docs/18 · Trigger packages)."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest

from skein.api.triggers import file_fault
from skein.sdk.triggers import EVERY_DAY_ID, EVERY_ID, ProjectInfo, StartLine, Trigger

SCHEDULES = (
    StartLine("flows/hourly.skein", "every", {"interval": 3600}, EVERY_ID),
    StartLine("flows/daily.skein", "every_day", {"time": "07:30"}, EVERY_DAY_ID),
)
UNKNOWN = StartLine("flows/other.skein", "no_such_step", {}, "no_such_package:NoSuchStep")
PROJECT = ProjectInfo("contract", Path("/srv/contract"), "UTC")


def trigger_contract(
    make_trigger: Callable[[], Trigger], *, starts: Sequence[StartLine] = SCHEDULES
) -> type:
    """A test class for a writer. `starts`: lines that it accepts, each of another flow; without
    them two schedules of the core."""
    lines = list(starts)

    class Contract:
        def test_it_has_all_methods(self) -> None:
            writer = make_trigger()
            assert isinstance(writer, Trigger), "it has no name, accepts, write and listen"
            assert isinstance(writer.name, str) and writer.name
            assert len(inspect.signature(writer.listen).parameters) == 2

        def test_it_accepts_its_own_lines(self) -> None:
            writer = make_trigger()
            refused = [start for start in lines if writer.accepts(start) is not True]
            assert lines and not refused

        def test_it_refuses_a_step_it_does_not_know(self) -> None:
            assert make_trigger().accepts(UNKNOWN) is False

        def test_every_flow_is_in_a_file(self) -> None:
            text = "\n".join(make_trigger().write(lines, PROJECT).values())
            missing = [start.flow for start in lines if start.flow not in text]
            assert not missing, f"no file starts {', '.join(missing)}"

        def test_its_files_are_in_the_project(self) -> None:
            files = make_trigger().write(lines, PROJECT)
            faults = {path: file_fault(path, content) for path, content in files.items()}
            assert files and not any(faults.values()), faults

        def test_the_same_lines_give_the_same_files(self) -> None:
            first = make_trigger().write(lines, PROJECT)
            assert make_trigger().write(lines, PROJECT) == first
            assert make_trigger().write(lines[::-1], PROJECT) == first, "the order counts"

        def test_no_line_gives_no_file(self) -> None:
            assert make_trigger().write([], PROJECT) == {}

        def test_it_writes_nothing_itself(
            self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            monkeypatch.chdir(tmp_path)
            make_trigger().write(lines, ProjectInfo("contract", tmp_path, "UTC"))
            assert not list(tmp_path.iterdir()), "write() made a file; it only returns texts"

    return Contract
