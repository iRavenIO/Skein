import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.smoke

ROOT = Path(__file__).parents[2]
EXAMPLE = ROOT / "examples/quickstart"
FILES = {"toml": "skein.toml", "python": "steps/hello.py", "skein": "flows/hello.skein"}


def readme() -> str:
    return (ROOT / "README.md").read_text()


def section() -> str:
    return readme().split("## Quickstart\n", 1)[1].split("\n## ", 1)[0]


def blocks(text: str) -> list[tuple[str, str]]:
    parts = text.split("```")
    return [(body.split("\n", 1)[0], body.split("\n", 1)[1]) for body in parts[1::2]]


def test_the_section_is_short() -> None:
    assert len(section().strip().splitlines()) < 40


def test_the_readme_shows_the_example_project() -> None:
    """The flow stands at the top of the README, the other two files in the section."""
    top = readme().split("## Quickstart\n", 1)[0]
    shown = {lang: body for lang, body in blocks(top + section()) if lang in FILES}
    assert shown.keys() == FILES.keys()
    for lang, name in FILES.items():
        assert shown[lang] == (EXAMPLE / name).read_text()


def test_the_output_at_the_top_is_that_of_the_command_of_the_section() -> None:
    """That it is a real one is tested in `test_example_outputs.py`."""
    first = dict(blocks(readme()))["text"].split("\n", 1)[0]
    assert first == "$ skein run flows/hello.skein --input name=Ada"
    assert first.removeprefix("$ ") in dict(blocks(section()))["console"].splitlines()


def test_the_commands_of_the_section_work(tmp_path: Path) -> None:
    project = tmp_path / "quickstart"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".runs"))
    commands = [
        line for lang, body in blocks(section()) if lang == "console" for line in body.splitlines()
    ]
    assert commands[:2] == ["skein check", "skein run flows/hello.skein --input name=Ada"]
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    outputs = []
    for line in commands:
        done = subprocess.run(
            line, shell=True, cwd=project, env=env, capture_output=True, text=True, timeout=120
        )
        assert done.returncode == 0, f"{line}\n{done.stdout}{done.stderr}"
        outputs.append(done.stdout)
    assert "Run passed (exit status 0)" in outputs[1]
    assert "journal.jsonl" in outputs[2] and "run.json" in outputs[2]
    assert json.loads(outputs[3])["outputs"] == {"greeting": "Hello, Ada!"}
