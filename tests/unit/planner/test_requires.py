"""`REQUIRES`: the tags of a line, and where each comes from (docs/16)."""

from dataclasses import replace
from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main
from skein.model.plan import plan_hash

CONFIG = """[needs]
default = ["container"]
[executors]
order = ["small", "large"]
[executors.small]
type = "local"
offers = ["container", "internal"]
[executors.large]
type = "local"
offers = ["container", "internal", "gpu", "eu", "slow"]
"""
STEPS = '''from skein import then, watch


@then("train", needs=["gpu"])
def train(ctx):
    """Train."""


@then("work")
def work(ctx):
    """Work."""


@watch("the time", events=["step.after"])
def the_time(ctx):
    """Watch."""
'''
FLOW = """FLOW: Placement
  REQUIRES the internal network [internal]

  BACKGROUND:
    WATCH the time
      REQUIRES [eu]

  RUN [Heavy]

  SCENARIO: Heavy
    REQUIRES a card [gpu] AND time [slow]
    THEN train
      REQUIRES [eu]
    THEN work
"""


def write(root: Path, text: str) -> Path:
    path = root / "flows/f.skein"
    path.write_text(text)
    return path


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "flows").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "skein.toml").write_text(CONFIG)
    return tmp_path


def test_the_tags_of_a_line_and_their_origins(root: Path) -> None:
    result = Skein(root).plan(write(root, FLOW))
    assert result.problems == ()
    lines = {bound.line.text: bound for bound in result.lines}
    assert lines["train"].tags == ("container", "gpu", "internal", "slow", "eu")
    assert lines["train"].tag_origins == {
        "container": ("project",),
        "gpu": ("step", "scenario"),
        "internal": ("flow",),
        "slow": ("scenario",),
        "eu": ("line",),
    }
    assert lines["work"].tags == ("container", "internal", "gpu", "slow")
    assert lines["the time"].tags == ("container", "internal", "eu")
    assert {name: bound.executor for name, bound in lines.items()} == {
        "[Heavy]": "small",
        "train": "large",
        "work": "large",
        "the time": "large",
    }


def test_the_plan_prints_where_each_tag_came_from(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = write(root, FLOW)
    assert main(["plan", str(path), "--root", str(root)]) == 0
    printed = capsys.readouterr().out
    assert (
        "container (project), gpu (step, scenario), internal (flow), slow (scenario), eu (line)"
        in printed
    )


def test_the_origins_do_not_change_the_hash_of_a_plan(root: Path) -> None:
    plan = Skein(root).plan(write(root, FLOW)).plan
    assert plan is not None
    bare = replace(plan, lines=tuple(replace(line, tag_origins={}) for line in plan.lines))
    assert plan_hash(bare) == plan.hash


def test_an_unknown_tag_is_reported_once_and_where_it_is_written(root: Path) -> None:
    flow = """FLOW: Placement
  REQUIRES [internl]
  THEN train
  THEN work
    REQUIRES [moon]
"""
    problems = Skein(root).plan(write(root, flow)).problems
    found = [(p.code, p.location.line if p.location else 0, p.hint) for p in problems]
    assert found == [
        ("P022", 2, "Did you mean [internal]?"),
        ("P022", 5, "Add the tag to the `offers` of an instance in [executors]."),
    ]


def test_tags_that_no_one_instance_offers_together(root: Path) -> None:
    text = CONFIG.replace('"container", "internal"]', '"container", "internal", "arm"]')
    (root / "skein.toml").write_text(text)
    flow = "FLOW: F\n  THEN train\n    REQUIRES [arm]\n"
    problems = Skein(root).plan(write(root, flow)).problems
    assert [p.code for p in problems] == ["P018"]
    assert problems[0].message == "no executor instance offers arm, container, gpu"
