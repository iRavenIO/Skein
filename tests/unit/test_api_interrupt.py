import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.engine import controller


def test_ctrl_c_fails_the_run_and_keeps_it_resumable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/work.py").write_text(
        'from skein import then\n@then("work")\ndef work(ctx):\n    """Work."""\n'
    )
    (tmp_path / "skein.toml").write_text("")
    feature = tmp_path / "test.feature"
    feature.write_text("Feature: T\n  Scenario: Main\n    Then work\n")

    def interrupted(*args: Any) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(controller, "run", interrupted)
    run = Skein(tmp_path).run(feature, executor="inline")
    assert (run.status, run.exit_status) == ("failed", 1)
    assert run.failure is not None and run.failure.reason == "interrupted"
    assert run.dir is not None
    data = json.loads((run.dir / "run.json").read_text())
    assert data["status"] == "failed" and data["failure"]["reason"] == "interrupted"
    journal = (
        (run.dir / "journal.jsonl").read_text() if (run.dir / "journal.jsonl").exists() else ""
    )
    assert "run.finished" not in journal


def test_driver_overrides_replace_the_binding(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text("")
    with pytest.raises(ValueError, match="unknown driver"):
        Skein(tmp_path, drivers={"nope": "fake:x.yaml"})
