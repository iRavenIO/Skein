"""`WITH … [binding]` in a run: two bindings of one contract."""

from pathlib import Path

from skein import Skein

MODELS = '''from skein import Driver, capability


class Model(Driver):
    """Answers."""

    @capability(read_only=True)
    def ask(self, text: str) -> str:
        """Answer."""


class Small(Model):
    def ask(self, text: str) -> str:
        return "small: " + text


class Large(Model):
    def ask(self, text: str) -> str:
        return "large: " + text
'''
STEPS = '''from skein import Result, then


@then("{text} is answered", drivers={"model": ["ask"]}, outputs={"answer": str})
def answered(ctx, text):
    """Answer."""
    return Result(0, outputs={"answer": ctx.drivers.model.ask(text)})
'''
CONFIG = """[drivers.model]
use = "models:Small"
[drivers.model_smart]
use = "models:Large"
"""
FLOW = """FLOW: Two models

  WHEN a is answered
    AS [first]
  WHEN b is answered
    AS [second]
    WITH the careful model [model_smart]
"""


def project(root: Path, flow: str = FLOW) -> Path:
    (root / "steps").mkdir()
    (root / "flows").mkdir()
    (root / "steps/s.py").write_text(STEPS)
    (root / "models.py").write_text(MODELS)
    (root / "skein.toml").write_text(CONFIG)
    (root / "flows/two.skein").write_text(flow)
    return root


def test_each_line_uses_the_binding_it_names(tmp_path: Path) -> None:
    run = Skein(project(tmp_path)).run("flows/two.skein")
    assert run.status == "passed", run.explain()
    assert run.outputs("first") == {"answer": "small: a"}
    assert run.outputs("second") == {"answer": "large: b"}


def test_a_name_that_is_not_bound_stops_the_run_before_it_starts(tmp_path: Path) -> None:
    root = project(tmp_path, FLOW.replace("[model_smart]", "[model_clever]"))
    run = Skein(root).run("flows/two.skein")
    assert run.exit_status == 2
    assert [p.code for p in run.problems] == ["P015"]


PAIR = '''

@then("{text} is written", drivers={"writer": ["ask"], "judge": ["ask"]},
      using="[writer] writes and [judge] checks", outputs={"answer": str})
def written(ctx, text):
    """Write and check."""
    answer = ctx.drivers.judge.ask(ctx.drivers.writer.ask(text))
    return Result(0, outputs={"answer": answer})
'''


def test_a_step_with_two_drivers_of_one_contract(tmp_path: Path) -> None:
    flow = """FLOW: Two drivers

  WHEN a is written
    AS [first]
    WITH [model] writes and [model_smart] checks
  WHEN b is written
    AS [second]
    WITH [model_smart] writes and [model] checks
"""
    root = project(tmp_path, flow)
    (root / "steps/s.py").write_text(STEPS + PAIR)
    run = Skein(root).run("flows/two.skein")
    assert run.status == "passed", run.explain()
    assert run.outputs("first") == {"answer": "large: small: a"}
    assert run.outputs("second") == {"answer": "small: large: b"}
