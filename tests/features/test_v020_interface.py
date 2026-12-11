"""Stage 12, T12.8: a package of another interface is refused before anything runs."""

import importlib
from pathlib import Path

import pytest

from skein.testing import run_feature
from tests.features.support import copy_sample, feature

BODY = "\n  SCENARIO: Main\n    THEN collect the changed files of 7\n"


def test_the_sample_package_declares_interface_0() -> None:
    assert importlib.import_module("skein_sample").SKEIN_INTERFACE == 0


def test_a_package_of_another_interface_stops_the_run_with_r008(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = copy_sample(tmp_path)
    # The module the registry will import, which earlier projects may have replaced.
    monkeypatch.setattr(importlib.import_module("skein_sample"), "SKEIN_INTERFACE", 1)
    result = run_feature(feature(root, BODY), root=root)
    assert (result.status, result.exit_status) == ("invalid", 2)
    assert "R008" in [p.code for p in result.problems]
    assert result.dir is None  # nothing ran
