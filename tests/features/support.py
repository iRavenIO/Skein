"""Shared setup for feature tests: a copy of the sample project and local steps."""

import shutil
from pathlib import Path

SAMPLE = Path(__file__).resolve().parents[2] / "examples/skein_sample"
FIXTURES = SAMPLE / "fixtures"


def copy_sample(tmp_path: Path) -> Path:
    root = tmp_path / "sample"
    shutil.copytree(
        SAMPLE, root, ignore=shutil.ignore_patterns("__pycache__", "*.egg-info", ".runs", "tests")
    )
    return root


def feature(root: Path, body: str) -> Path:
    path = root / "features/test.feature"
    path.write_text("Feature: Test\n" + body)
    return path


def local_steps(root: Path, code: str) -> None:
    (root / "steps").mkdir(exist_ok=True)
    (root / "steps/local.py").write_text(code)
    config = root / "skein.toml"
    config.write_text(
        config.read_text().replace('steps = ["skein-sample"]', 'steps = ["steps/", "skein-sample"]')
    )
