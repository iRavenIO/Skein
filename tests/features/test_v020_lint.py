"""Stage 12, T12.9: a package that passes skein lint runs in a feature."""

from pathlib import Path

from skein.lint import lint_folder
from skein.testing import fake, run_feature
from tests.features.support import SAMPLE, copy_sample, feature


def test_a_linted_package_runs_a_feature(tmp_path: Path) -> None:
    assert lint_folder(SAMPLE) == []
    root = copy_sample(tmp_path)
    from skein_sample.drivers import GitLab

    path = feature(root, "\n  SCENARIO: Main\n    THEN collect the changed files of 7\n")
    gitlab = fake(GitLab, {"changed_files": ["a.py"], "diff": "patch"})
    result = run_feature(path, drivers={"gitlab": gitlab}, root=root)
    assert result.status == "passed", result.explain()
    assert result.outputs("collect")["files"] == ["a.py"]
