from pathlib import Path

from skein_sample.drivers import Model

from skein.testing import fake, run_feature
from tests.features.support import FIXTURES, feature


def test_row_11_same_step_twice(sample: Path) -> None:
    model = fake(Model, from_yaml=FIXTURES / "model.yaml")
    path = feature(
        sample,
        "  Scenario: Main\n"
        "    Then score the check tests pass\n"
        "    Then score the check docs exist\n"
        "      As: second_score\n",
    )
    run = run_feature(path, drivers={"model": model}, root=sample)
    assert run.status == "passed", run.explain()
    assert run.outputs("score") == {"value": 8}
    assert run.outputs("second_score") == {"value": 5}
    assert [name for name, _ in model.calls] == ["score", "score"]
    assert (run.dir / "steps/0002-second_score/attempt-1/result.json").exists()
