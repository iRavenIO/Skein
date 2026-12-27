"""The extension point `skein.tracers` and its contract suite (docs/18 · Tracer packages)."""

import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

from skein.builtin.file_tracer import FileTracer
from skein.sdk.tracers import Span, SpansLost, Tracer, config_of, load_tracer
from skein.testing import tracer_contract

TestFile = tracer_contract(FileTracer, broken={"run_dir": "/dev/null/nowhere"})


def test_the_core_has_the_tracer_file() -> None:
    tracer, reason = load_tracer("file")
    assert isinstance(tracer, Tracer) and reason == ""
    assert config_of(tracer) is None


class Entry:
    def __init__(self, name: str, found: Any) -> None:
        self.name, self.found = name, found

    def load(self) -> Any:
        if isinstance(self.found, Exception):
            raise self.found
        return self.found


class Changes:
    """Breaks the contract: it changes what it gets."""

    name = "changes"

    def export(self, spans: Sequence[Span], settings: Mapping[str, Any]) -> None:
        for span in spans:
            span.attributes.clear()


class WrongConfig(FileTracer):
    Config = dict


@pytest.mark.parametrize(
    ("entries", "reason"),
    [
        ([], "no installed package registers the tracer 'x'"),
        ([Entry("x", FileTracer), Entry("x", FileTracer)], "two or more packages"),
        ([Entry("x", ImportError("no module"))], "ImportError: no module"),
        ([Entry("x", object)], "has no name and export"),
        ([Entry("x", WrongConfig)], "its Config is not a Settings class"),
    ],
)
def test_a_tracer_that_cannot_be_used(
    monkeypatch: pytest.MonkeyPatch, entries: list[Entry], reason: str
) -> None:
    monkeypatch.setattr("skein.sdk.tracers.entry_points", lambda group: entries)
    tracer, said = load_tracer("x")
    assert tracer is None and reason in said


def test_the_suite_finds_a_wrong_tracer(tmp_path: Path) -> None:
    suite = tracer_contract(Changes)()
    suite.test_it_has_a_name_and_export()
    with pytest.raises(AssertionError):
        suite.test_it_changes_nothing_that_it_gets({"run_dir": str(tmp_path)})


def test_spans_that_are_lost() -> None:
    """The error keeps the reason and the count."""
    lost = SpansLost("400: too large", 3)
    assert (lost.reason, lost.count) == ("400: too large", 3)
    assert str(lost) == "400: too large"
    with pytest.raises(ValueError, match="count"):
        SpansLost("nothing", -1)


def test_the_exporter_needs_its_arguments() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "skein.tracing"], capture_output=True, text=True, check=False
    )
    assert done.returncode == 2 and "--store" in done.stderr
