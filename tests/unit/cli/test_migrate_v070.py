"""`skein migrate with` and `skein migrate requires` (docs/11 · Flow files)."""

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main

DRIVERS = '''from skein import Driver, capability


class Model(Driver):
    """A model."""

    @capability(read_only=True)
    def ask(self, text: str) -> str:
        """Ask."""
        return text


class Mail(Driver):
    """Mail."""

    @capability()
    def send(self, text: str) -> None:
        """Send."""
'''
STEPS = '''from skein import then

FLOW = """
FLOW: In a string
  THEN say a
    WITH model = fast
"""
SHORT = "FLOW: Short\\n  THEN say a\\n    WITH model = fast\\n"
TAGGED = "@needs:gpu\\nFLOW: Short\\n  THEN say a\\n"
code = {"WITH": 1}  # WITH model = fast stays in a comment


@then("say {x}", drivers={"model": ["ask"], "mail": ["send"]})
def say(ctx, x):
    """Say."""


@then("compare {x}", drivers={"writer": ["ask"], "judge": ["ask"]})
def compare(ctx, x):
    """Compare."""
'''
FLOW = """@needs:network:internal
FLOW: Old
  Some words.

  THEN say a
    AS [a]
    WITH model = fast
    WITH mail = post
  @needs:gpu @needs:size:large
  # why
  @needs:gpu
  THEN say b

  @needs:gpu
  SCENARIO: Next
    @needs:gpu
    THEN say c
      WITH model = fast
"""
NEW_WITH = """@needs:network:internal
FLOW: Old
  Some words.

  THEN say a
    AS [a]
    WITH [fast]
    WITH [post]
  @needs:gpu @needs:size:large
  # why
  @needs:gpu
  THEN say b

  @needs:gpu
  SCENARIO: Next
    @needs:gpu
    THEN say c
      WITH [fast]
"""
NEW = """FLOW: Old
  REQUIRES [network:internal]
  Some words.

  THEN say a
    AS [a]
    WITH [fast]
    WITH [post]
  # why
  THEN say b
    REQUIRES [gpu] AND [size:large]

  SCENARIO: Next
    REQUIRES [gpu]
    THEN say c
      REQUIRES [gpu]
      WITH [fast]
"""
README = """The old form is WITH model = fast in a sentence.

```gherkin
@needs:gpu
FLOW: In a document
  THEN say a
    WITH model = fast
```
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for folder in ("steps", "flows", "data"):
        (tmp_path / folder).mkdir()
    (tmp_path / "skein.toml").write_text(
        "".join(
            f'[drivers.{name}]\nuse = "tools:{cls}"\n'
            for name, cls in (
                ("model", "Model"),
                ("fast", "Model"),
                ("good", "Model"),
                ("mail", "Mail"),
                ("post", "Mail"),
            )
        )
        + '[executors.local]\ntype = "local"\n'
        'offers = ["network:internal", "gpu", "size:large"]\n'
    )
    (tmp_path / "tools.py").write_text(DRIVERS)
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "flows/old.skein").write_text(FLOW)
    (tmp_path / "README.md").write_text(README)
    (tmp_path / "data/rows.txt").write_text(FLOW)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_with(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["migrate", "with"]) == 0
    assert (root / "flows/old.skein").read_text() == NEW_WITH
    steps = (root / "steps/s.py").read_text()
    assert steps == STEPS.replace("    WITH model = fast", "    WITH [fast]")
    assert "# WITH model = fast stays" in steps
    assert (root / "README.md").read_text() == README.replace(
        "    WITH model = fast", "    WITH [fast]"
    )
    assert (root / "data/rows.txt").read_text() == FLOW
    out = capsys.readouterr().out
    assert "changed flows/old.skein: line 7, 8, 18" in out
    assert "changed README.md: line 7" in out and "not changed" not in out


def test_requires(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["migrate", "requires"]) == 0
    assert main(["migrate", "with"]) == 0
    assert (root / "flows/old.skein").read_text() == NEW
    assert (
        "```gherkin\nFLOW: In a document\n  REQUIRES [gpu]\n  THEN say a\n"
        in (root / "README.md").read_text()
    )
    assert '"FLOW: Short\\n  REQUIRES [gpu]\\n  THEN say a\\n"' in (root / "steps/s.py").read_text()
    assert (root / "data/rows.txt").read_text() == FLOW
    out = capsys.readouterr().out
    assert "changed flows/old.skein: line 1, 9, 11, 14, 16" in out


def test_the_new_project_plans(root: Path) -> None:
    file = root / "flows/old.skein"
    file.write_text(FLOW.replace("  THEN say b\n", "  THEN say b\n    AS [b]\n"))
    assert Skein(root).plan(file).problems
    main(["migrate", "with"])
    main(["migrate", "requires"])
    planned = Skein(root).plan(file)
    assert planned.problems == () and planned.plan is not None
    first = planned.plan.lines[0]
    assert first.drivers == {"model": "fast", "mail": "post"}


@pytest.mark.parametrize("what", ["with", "requires"])
def test_twice_changes_nothing_more(
    root: Path, capsys: pytest.CaptureFixture[str], what: str
) -> None:
    main(["migrate", what])
    texts = {p: p.read_bytes() for p in root.rglob("*") if p.is_file() and p.suffix != ".pyc"}
    capsys.readouterr()
    assert main(["migrate", what]) == 0
    assert "nothing to do" in capsys.readouterr().out
    assert texts == {p: p.read_bytes() for p in texts}


def test_two_drivers_of_one_contract_need_a_sentence(
    root: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    text = "FLOW: Two\n  THEN compare a\n    WITH writer = good\n    WITH judge = fast\n"
    (root / "flows/old.skein").write_text(text)
    assert main(["migrate", "with"]) == 2
    assert (root / "flows/old.skein").read_text() == text
    err = capsys.readouterr().err
    assert "not changed: flows/old.skein:3: the step compare has" in err and "`using`" in err


def test_one_of_two_drivers_of_one_contract(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`WITH [good]` would fit both drivers, so the new form cannot say it."""
    text = "FLOW: Two\n  THEN compare a\n    WITH writer = good\n"
    (root / "flows/old.skein").write_text(text)
    assert main(["migrate", "with"]) == 2
    assert (root / "flows/old.skein").read_text() == text
    assert "the step compare" in capsys.readouterr().err


def test_a_step_that_is_not_known(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Text of flows in documents and tests: one line is clear, two of one contract are not."""
    one = "FLOW: F\n  THEN other\n    WITH x = y\n"
    differ = "FLOW: F\n  THEN other\n    WITH x = fast\n    WITH y = post\n"
    same = "FLOW: F\n  THEN other\n    WITH x = fast\n    WITH y = good\n"
    for name, text in (("one", one), ("differ", differ), ("same", same)):
        (root / f"flows/{name}.skein").write_text(text)
    assert main(["migrate", "with"]) == 2
    assert "WITH [y]" in (root / "flows/one.skein").read_text()
    assert "WITH [fast]\n    WITH [post]" in (root / "flows/differ.skein").read_text()
    assert (root / "flows/same.skein").read_text() == same
    assert "flows/same.skein:3: two WITH lines under 'THEN other'" in capsys.readouterr().err


def test_tags_that_have_no_new_place(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    text = "FLOW: F\n  @needs:gpu\n\n  RUN [S]\n  SCENARIO: S\n    THEN say a\n    @needs:gpu\n"
    (root / "flows/old.skein").write_text(text)
    assert main(["migrate", "requires"]) == 2
    assert (root / "flows/old.skein").read_text() == text
    err = capsys.readouterr().err
    assert "flows/old.skein:2: @needs:gpu: it stands above no" in err
    assert "flows/old.skein:7: @needs:gpu: no line stands below it" in err


def test_a_project_that_does_not_load(root: Path) -> None:
    """Its steps cannot be read, its texts are changed all the same."""
    (root / "skein.toml").write_text('[skein]\nfeatures = "flows/"\n[drivers.a]\nuse = "no:No"\n')
    (root / "steps/s.py").write_text("def broken(:\n")
    (root / "flows/old.skein").write_text("FEATURE: F\n  THEN a\n    WITH x = y\n")
    assert main(["migrate", "with"]) == 0
    assert "WITH [y]" in (root / "flows/old.skein").read_text()


@pytest.mark.parametrize("command", ["with", "requires"])
def test_a_file_with_the_old_extension_is_changed_too(root: Path, command: str) -> None:
    (root / "flows/old.skein").rename(root / "flows/old.feature")
    assert main(["migrate", command]) == 0
    assert (root / "flows/old.feature").read_text() != FLOW
