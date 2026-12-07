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
FILES = {"toml": "skein.toml", "python": "steps/hello.py", "gherkin": "features/hello.feature"}


def section() -> str:
    readme = (ROOT / "README.md").read_text()
    return readme.split("## Quickstart\n", 1)[1].split("\n## ", 1)[0]


def blocks(text: str) -> list[tuple[str, str]]:
    parts = text.split("```")
    return [(body.split("\n", 1)[0], body.split("\n", 1)[1]) for body in parts[1::2]]


def test_the_section_is_short() -> None:
    assert len(section().strip().splitlines()) < 40


def test_the_section_shows_the_example_project() -> None:
    shown = {lang: body for lang, body in blocks(section()) if lang in FILES}
    assert shown.keys() == FILES.keys()
    for lang, name in FILES.items():
        assert shown[lang] == (EXAMPLE / name).read_text()


def test_the_commands_of_the_section_work(tmp_path: Path) -> None:
    project = tmp_path / "quickstart"
    shutil.copytree(EXAMPLE, project, ignore=shutil.ignore_patterns(".runs"))
    commands = [
        line for lang, body in blocks(section()) if lang == "console" for line in body.splitlines()
    ]
    assert commands[:2] == ["skein check", "skein run features/hello.feature --input name=Ada"]
    env = {**os.environ, "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}"}
    outputs = []
    for command in commands:
        done = subprocess.run(
            command, shell=True, cwd=project, env=env, capture_output=True, text=True, timeout=120
        )
        assert done.returncode == 0, f"{command}\n{done.stdout}{done.stderr}"
        outputs.append(done.stdout)
    assert "Run passed (exit status 0)" in outputs[1]
    assert "journal.jsonl" in outputs[2] and "run.json" in outputs[2]
    assert json.loads(outputs[3])["outputs"] == {"greeting": "Hello, Ada!"}
