"""A run is named by the end of its id too, as `once list` shows it."""

from pathlib import Path

import pytest

from skein.cli.common import run_named

IDS = ["20261224-022447-fc96", "20261225-022447-fc96", "20261225-101502-a3f1"]


class Runs:
    def list_runs(self) -> list[dict[str, str]]:
        return [{"id": one} for one in IDS]

    def runs_dir(self) -> Path:
        return Path(".runs")


def test_the_end_of_one_run_names_it() -> None:
    assert run_named(Runs(), "101502-a3f1") == "20261225-101502-a3f1"
    assert run_named(Runs(), "a3f1") == "20261225-101502-a3f1"


def test_what_names_no_run_stays_as_it_is() -> None:
    for given in ("last", IDS[0], "0000", "20260101-000000-abcd"):
        assert run_named(Runs(), given) == given


def test_an_end_of_two_runs_names_them() -> None:
    with pytest.raises(ValueError, match=f"{IDS[0]}, {IDS[1]}"):
        run_named(Runs(), "022447-fc96")
