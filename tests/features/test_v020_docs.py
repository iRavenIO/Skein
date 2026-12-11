"""Stage 12, T12.10: the example lines on the step pages run as features."""

import re
from pathlib import Path

from skein.testing import fake, run_feature
from skein.wiki import build_pages
from tests.features.support import SAMPLE, copy_sample, feature


def test_the_example_of_a_step_page_runs(tmp_path: Path) -> None:
    from skein_sample.drivers import GitLab

    page = build_pages([SAMPLE])["step-collect.md"]
    [example] = re.findall(r"```gherkin\n(.+)\n```", page)
    root = copy_sample(tmp_path)
    path = feature(root, f"\n  SCENARIO: Main\n    {example}\n")
    gitlab = fake(GitLab, {"changed_files": ["a.py"], "diff": "patch"})
    result = run_feature(path, drivers={"gitlab": gitlab}, root=root)
    assert result.status == "passed", result.explain()
