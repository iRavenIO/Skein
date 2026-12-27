"""A project whose second line needs a model driver with a secret setting."""

from pathlib import Path

VARIABLE = "SKEIN_DRIVERS__MODEL__API_KEY"

DRIVERS = '''from skein import Driver, Settings, capability, setting


class Model(Driver):
    class Config(Settings):
        model: str = setting(doc="The model.")
        api_key: str = setting(secret=True, doc="The key.")

    @capability(read_only=True)
    def ask(self, prompt: str) -> str:
        """Answer."""
        return f"{self.config.model}: {prompt}"
'''

STEPS = '''from skein import Result, then


@then("prepare", outputs={"text": str})
def prepare(ctx):
    """Prepare."""
    return Result(0, outputs={"text": "why"})


@then("ask {prompt}", drivers={"model": ["ask"]}, outputs={"text": str})
def ask(ctx, prompt):
    """Ask."""
    return Result(0, outputs={"text": ctx.drivers.model.ask(prompt)})
'''

FEATURE = """\
FLOW: Ask
  THEN prepare
    AS [question]
  THEN ask {question.text}
    AS [answer]
"""


def keyed_project(root: Path) -> Path:
    """The project; the key is in neither its files nor the environment."""
    for folder in ("flows", "steps", "config/drivers"):
        (root / folder).mkdir(parents=True)
    (root / "flows/f.skein").write_text(FEATURE)
    (root / "steps/s.py").write_text(STEPS)
    (root / "drivers.py").write_text(DRIVERS)
    (root / "config/drivers/model.yaml").write_text("model: x\n")
    (root / "skein.toml").write_text('[drivers.model]\nuse = "drivers:Model"\n')
    (root / "answers.yaml").write_text("answers:\n  ask: because\n")
    return root
