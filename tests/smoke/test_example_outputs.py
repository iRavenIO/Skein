"""An output that a README shows is that of a real run, in a terminal of 80 columns. Only the id of
the run and the times are another one each time."""

import re
import shutil
from pathlib import Path

import pytest

from skein.testing.services import free_port
from tests.look.capture import Case, command, environment, settled
from tests.look.picture import screen, written

pytestmark = pytest.mark.smoke

ROOT = Path(__file__).parents[2]
EXAMPLES = sorted((ROOT / "examples").glob("*/README.md"))
# The README of the repository shows the output of the quickstart.
PAGES = [(ROOT / "README.md", ROOT / "examples/quickstart"), *((p, p.parent) for p in EXAMPLES)]


def outputs(page: Path) -> list[tuple[str, str]]:
    """The commands of a page and what the page says they write."""
    return re.findall(r"^```text\n\$ skein ([^\n]*)\n(.*?)^```$", page.read_text(), re.M | re.S)


SHOWN = [
    pytest.param(project, line, text, id=f"{page.parent.name}-{number}")
    for page, project in PAGES
    for number, (line, text) in enumerate(outputs(page), 1)
]


@pytest.mark.parametrize("page", [page for page, _ in PAGES], ids=lambda page: page.parent.name)
def test_the_readme_shows_an_output(page: Path) -> None:
    assert outputs(page)


@pytest.mark.parametrize(("project", "line", "text"), SHOWN)
def test_the_output_is_that_of_a_real_run(
    project: Path, line: str, text: str, tmp_path: Path
) -> None:
    copy = tmp_path / project.name
    left_out = shutil.ignore_patterns(".runs", "logs", ".venv", "__pycache__")
    shutil.copytree(project, copy, ignore=left_out)
    port = str(free_port())  # another program may have the one of the example
    env = environment(Case(project.name, (), env={"SKEIN_SERVICES__TREND__PORT": port}), copy)
    real = screen(written(command(line.split()), copy, env, 80), tmp_path)
    assert settled(text, tmp_path) == real.replace(f"127.0.0.1:{port}", "127.0.0.1:18931")
