"""A command to copy is the one that the person can run: `skein.look.command`."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from skein import look
from skein.look.command import UV, started

PRINT = "from skein import look; print(look.command('skein show last'))"


@pytest.fixture(autouse=True)
def nothing_given(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(UV, raising=False)
    started()


def test_the_options_of_the_command_in_hand_are_repeated() -> None:
    started("my play", ".env.test")

    assert look.command("skein show last") == "skein show last --root 'my play'"
    assert look.command("skein resume 1") == "skein resume 1 --root 'my play' --env .env.test"
    assert look.command("skein show last --root x") == "skein show last --root x"
    assert look.command("skein run --help") == "skein run --help"
    assert look.command("skein lint .") == "skein lint ."
    assert look.command("uv sync") == "uv sync"
    started()
    assert look.command("skein show last") == "skein show last"


def test_under_uv_run_the_command_begins_with_it() -> None:
    env = {name: value for name, value in os.environ.items() if name != UV}
    root = Path(__file__).parents[3]
    said = subprocess.run(
        ["uv", "run", "--no-sync", "--project", str(root), "python", "-c", PRINT],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    plain = subprocess.run(
        [sys.executable, "-c", PRINT], capture_output=True, text=True, env=env, check=True
    )

    assert said.stdout == "uv run skein show last\n"
    assert plain.stdout == "skein show last\n"
