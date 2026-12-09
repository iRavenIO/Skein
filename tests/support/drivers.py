"""Stage 12 test support: a driver with settings, bound in a copy of the sample project.

`NotesImpl` has a `Config` with a required setting, a secret, a default and a group. It is
here, not in the sample package (stage rule 5).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from skein import Driver, Settings, Skein, capability, setting
from skein.api import Run
from tests.features.support import copy_sample, local_steps


class Notes(Driver):
    """The contract the test driver implements."""

    @capability(read_only=True)
    def describe(self, text: str) -> dict[str, Any]:
        """Say what the driver was configured with."""
        raise NotImplementedError

    @capability(read_only=True)
    def count(self, n: int) -> bool:
        """Log, add a metric and say whether the project root has a skein.toml."""
        raise NotImplementedError

    @capability()
    def remember(self, text: str) -> bool:
        """Write a note somewhere (not read-only: a dry run does not run it)."""
        raise NotImplementedError


class NotesImpl(Notes):
    class Config(Settings):
        url: str = setting(doc="Where the notes live.")
        token: str = setting(secret=True, doc="The access token.")
        timeout_s: float = setting(30.0, doc="Seconds before a request gives up.")

        class Retry(Settings):
            max: int = setting(3, doc="Attempts.")

        retry: Retry = setting(doc="Retries.")

    def describe(self, text: str) -> dict[str, Any]:
        config = self.config
        assert isinstance(config, NotesImpl.Config)
        return {
            "text": text,
            "url": config.url,
            "timeout_s": config.timeout_s,
            "retries": config.retry.max,
            "token": config.token,
        }

    def count(self, n: int) -> bool:
        assert self.log is not None and self.metrics is not None and self.project_root is not None
        self.log.info("counting %s notes", n, notes=n)
        self.metrics.add("notes", n)
        return (self.project_root / "skein.toml").exists()

    def remember(self, text: str) -> bool:
        return True


STEPS = r'''
from skein import Result, Retry, Then, then
from skein.sdk.driver import DriverError


@then(
    "describe the notes {text}",
    drivers={"notes": ["describe"]},
    outputs={"url": str, "timeout_s": float, "retries": int, "token": str, "token_length": int},
)
def describe_the_notes(ctx, text):
    """Ask the notes driver how it is configured."""
    answer = ctx.drivers.notes.describe(text)
    ctx.log.info("token is %s", answer["token"])
    return Result(
        0,
        outputs={
            "url": answer["url"],
            "timeout_s": answer["timeout_s"],
            "retries": answer["retries"],
            "token": answer["token"],
            "token_length": len(answer["token"]),
        },
    )


@then("count the notes {n:int}", drivers={"notes": ["count"]}, outputs={"seen": bool})
def count_the_notes(ctx, n):
    """Count notes through the driver."""
    ctx.metrics.add("notes", 1)
    return Result(0, outputs={"seen": ctx.drivers.notes.count(n)})


class CountThenFail(Then):
    """Count notes, then fail; the hooks count again."""

    pattern = "count {n:int} notes and fail"
    drivers = {"notes": ["count"]}

    def run(self, ctx, n):
        ctx.drivers.notes.count(n)
        return Result.fail("on purpose")

    def on_failure(self, ctx, n):
        ctx.drivers.notes.count(100)

    def cleanup(self, ctx, n):
        ctx.drivers.notes.count(1000)


@then("remember a note {text}", drivers={"notes": ["remember"]})
def remember_a_note(ctx, text):
    """Write a note through the driver."""
    ctx.drivers.notes.remember(text)


@then("list some numbers", outputs={"numbers": list})
def list_some_numbers(ctx):
    """Give a list to loop over."""
    return Result(0, outputs={"numbers": [1, 2]})


@then("flake once", retry=Retry(attempts=2, delay="1s"))
def flake_once(ctx):
    """Fail the first attempt, pass the second."""
    ctx.log.info("attempt %s", ctx.attempt)
    if ctx.attempt < 2:
        raise DriverError("busy")


@then("read the environment of the step", outputs={"names": list})
def read_the_environment(ctx):
    """List the variables the step can read."""
    return Result(0, outputs={"names": sorted(ctx.env)})
'''

SECRET = "tkn-s3cr3t-9f2a"
VARIABLES = {
    "SKEIN_DRIVERS__NOTES__URL": "https://env.example",
    "SKEIN_DRIVERS__NOTES__TOKEN": SECRET,
}
USE = '\n[drivers.notes]\nuse = "tests.support.drivers:NotesImpl"\n'
FEATURE = """
  Scenario: Main
    Then describe the notes hello
"""


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """No SKEIN_* variable of the machine reaches a test (import it into the test module)."""
    for name in [name for name in os.environ if name.startswith("SKEIN_")]:
        monkeypatch.delenv(name)


def set_environment(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    """The variables the test driver needs, and any others given."""
    for name in [name for name in os.environ if name.startswith("SKEIN_")]:
        monkeypatch.delenv(name)
    for name, value in {**VARIABLES, **values}.items():
        monkeypatch.setenv(name, value)


def run(root: Path, path: Path, env_file: Path | None = None) -> Run:
    """Run a feature of the project on the inline executor."""
    return Skein(root, runs=root.parent / "runs", env_file=env_file).run(path, executor="inline")


def settings_project(tmp_path: Path, binding: str = USE) -> Path:
    """A copy of the sample project with the test steps and a `notes` binding."""
    root = copy_sample(tmp_path)
    local_steps(root, STEPS)
    with (root / "skein.toml").open("a") as stream:
        stream.write(binding)
    return root


def write_settings(root: Path, binding: str, text: str, folder: str = "drivers") -> Path:
    """Write `config/<folder>/<binding>.yaml`."""
    path = root / "config" / folder / f"{binding}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path
