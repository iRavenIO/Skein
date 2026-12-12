"""The run-control code lives in its own modules beside the CLI and the API; every name
stays where it was (docs/13)."""

from __future__ import annotations

import importlib
import inspect
from pathlib import Path

import pytest

LIMIT = 800  # lines: no module grows back; the guide of about 300 is not reached by api yet


def test_the_cli_run_controls_have_their_own_module() -> None:
    cli = importlib.import_module("skein.cli")
    controls = importlib.import_module("skein.cli.controls")
    for name in ("PROMPT", "_after_stop", "_answer", "_line_row", "_line_text", "_stop_message"):
        assert getattr(cli, name) is getattr(controls, name), name
    for name in ("_show", "_rerun", "_resume"):
        assert inspect.getmodule(getattr(controls, name)) is controls, name
    assert callable(cli.main) and callable(cli._is_terminal)


def test_the_api_run_controls_have_their_own_module() -> None:
    api = importlib.import_module("skein.api")
    controls = importlib.import_module("skein.api.controls")
    for name in ("rerun", "show", "last_run", "resolve_stop"):
        assert callable(getattr(controls, name)), name
        assert callable(getattr(api.Skein, name)), name
    for name in ("Run", "PlanResult", "Description", "ConfigReport", "Skein"):
        assert hasattr(api, name), name


@pytest.mark.parametrize("package", ["skein.cli", "skein.api"])
def test_no_module_of_the_cli_or_the_api_is_past_the_limit(package: str) -> None:
    folder = Path(importlib.import_module(package).__file__ or "").parent
    assert folder.name == package.rsplit(".", 1)[1], "a package, not one long module"
    sizes = {p.name: len(p.read_text().splitlines()) for p in folder.glob("*.py")}
    assert all(size <= LIMIT for size in sizes.values()), sizes
