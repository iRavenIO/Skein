from pathlib import Path

import pytest

from skein.cli import main


def test_lint_on_a_feature_file_points_to_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    feature = tmp_path / "f.skein"
    feature.write_text("FLOW: T\n")
    assert main(["lint", str(feature)]) == 2
    printed = capsys.readouterr()
    assert printed.err.splitlines() == [
        "lint takes a package folder, not a flow file",
        "  A package is a folder with a pyproject.toml.",
        f"  Check the flow with: skein check {feature}",
    ]
    assert printed.out == ""


def test_lint_on_a_missing_path_reports_the_package(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["lint", str(tmp_path / "missing")]) == 2
    printed = capsys.readouterr()
    assert "missing" in printed.err and "lint takes" not in printed.err and not printed.out
