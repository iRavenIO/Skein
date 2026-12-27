"""A run in parts is the same run (D99): flows that level 2 splits, run whole and in parts."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from skein import Skein
from skein.testing import parts_conformance

STEPS = """from pathlib import Path

from skein import File, Result, Skip, otherwise, start, then, when


@start("the word is not {word}")
def begin(ctx, word):
    \"\"\"Skip the run for one word.\"\"\"
    return Result.skip("nothing to do") if word == "stop" else Result(0)


@when("put {word}", outputs={"word": str, "file": File})
def put(ctx, word):
    \"\"\"Put a word down.\"\"\"
    path = Path(ctx.workdir) / "word.txt"
    path.write_text(word)
    return Result(0, outputs={"word": word, "file": File(path)})


@when("count to {limit:int}", outputs={"n": int}, codes={3: "again"})
def count(ctx, limit):
    \"\"\"One more, until the limit. The count is in the folder of the run.\"\"\"
    run = next(p for p in Path(ctx.workdir).parents if p.parent.name == ".runs")
    n = 1 + int((run / "count").read_text() if (run / "count").exists() else 0)
    (run / "count").write_text(str(n))
    return Result(0 if n >= limit else 3, outputs={"n": n})


@then("check {word}", outputs={})
def check(ctx, word):
    \"\"\"Fail for the word `bad`.\"\"\"
    return Result(1 if word == "bad" else 0, message="a bad word")


@then("kind of {word}", codes={3: "long"})
def kind(ctx, word):
    \"\"\"Say whether the word is long.\"\"\"
    return Result(3 if len(word) > 3 else 0)


@otherwise("say {text} instead", outputs={"word": str})
def instead(ctx, text):
    \"\"\"Give another word.\"\"\"
    return Result(0, outputs={"word": text}) if text != "nothing" else Skip("nothing to say")
"""
OUTLINE = """
  SCENARIO OUTLINE: Words
    THEN check {word}
    WHEN put {word}
      AS [one]
    RETURN {one.word}
    PER [word] IN {input.words}
"""


def flow(body: str) -> str:
    return "FLOW: f\n" + body


# name -> the flow and its inputs
FLOWS: dict[str, tuple[str, dict[str, str]]] = {
    "straight": (
        flow("  WHEN put one\n    AS [one]\n  THEN check {one.word}\n  RETURN {one.file}\n"),
        {},
    ),
    "route": (
        flow(
            "  THEN kind of {input.word}\n    AS [kind]\n    ON [long]\n      GO far [Far]\n"
            "  WHEN put short\n    AS [a]\n  WHEN put end\n    AS [b]\n\n"
            "  SCENARIO: Far\n    WHEN put far\n      AS [there]\n"
        ),
        {"word": "elephant"},
    ),
    "a jump back": (
        flow(
            "  WHEN put one\n    AS [one]\n  RUN [Loop]\n    AS [loop]\n"
            "  WHEN put last\n    AS [last_one]\n\n"
            "  SCENARIO: Loop\n    WHEN count to {input.limit}\n      AS [n]\n"
            "      ON [again]\n        GO again [Loop] AT MOST 4 TIMES\n"
            "    WHEN put done\n      AS [done]\n"
        ),
        {"limit": "3"},
    ),
    "otherwise": (
        flow(
            "  THEN check {input.word}\n    OTHERWISE say sorry instead\n"
            "  WHEN put one\n    AS [one]\n"
        ),
        {"word": "bad"},
    ),
    "once": (
        flow(
            "  WHEN put {input.word}\n    AS [one]\n    ONCE {input.word}\n"
            "  WHEN put two\n    AS [two]\n"
        ),
        {"word": "a"},
    ),
    "passes at the same time": (
        flow(
            "  RUN [Words]\n    AS [words]\n  WHEN put later\n    AS [later]\n"
            + OUTLINE.replace("{input.words}", "{input.words}\n      IN PARALLEL {3}")
        ),
        {"words": "words.txt"},
    ),
    "passes": (
        flow(
            "  RUN [Words]\n    AS [words]\n  WHEN put later\n    AS [later]\n"
            "  RETURN {words.results}\n" + OUTLINE
        ),
        {"words": "words.txt"},
    ),
    "a failure": (
        flow(
            "  WHEN put one\n    AS [one]\n  THEN check {input.word}\n"
            "  WHEN put two\n    AS [two]\n"
        ),
        {"word": "bad"},
    ),
    "a skipped start": (
        flow("  START the word is not {input.word}\n  WHEN put one\n    AS [one]\n"),
        {"word": "stop"},
    ),
    "rejected rows": (
        flow(
            "  RUN [Words]\n    AS [words]\n  WHEN put later\n    AS [later]\n"
            + OUTLINE.replace("{input.words}", "{input.words}\n      ALLOW {1} FAILURES")
        ),
        {"words": "bad.txt"},
    ),
}


ENDS = {"a failure": "failed", "a skipped start": "skipped"}


def project(root: Path, name: str) -> Path:
    files = {
        "skein.toml": '[project]\nname = "parts"\n',
        "steps/s.py": STEPS,
        "flows/f.skein": FLOWS[name][0],
        "words.txt": "a\nb\nc\n",
        "bad.txt": "a\nbad\nc\n",
    }
    for file, text in files.items():
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        (root / file).write_text(text)
    return root


# `count` keeps its number in the folder of the run, so its jobs must share that folder.
SHARED = pytest.param("a jump back", marks=pytest.mark.own_executor)


@pytest.mark.parametrize("name", [SHARED if name == "a jump back" else name for name in FLOWS])
def test_in_parts_is_the_same_run(name: str, tmp_path: Path) -> None:
    root, inputs = project(tmp_path / "project", name), FLOWS[name][1]
    jobs = parts_conformance("flows/f.skein", inputs, root)
    assert jobs > 1 or name == "a skipped start", jobs
    shutil.copytree(root, tmp_path / "check")
    run = Skein(tmp_path / "check").run("flows/f.skein", inputs)  # it does what its name says
    assert run.status == ENDS.get(name, "passed"), run.explain()


LEFT = """from pathlib import Path

from skein import Result, when

PLACE = Path(__file__).parents[1] / "left.txt"


@when("the file is left", outputs={})
def leave(ctx):
    \"\"\"Leave a file in the project folder.\"\"\"
    PLACE.write_text("here")
    return Result(0)


@when("the file is read", outputs={"text": str})
def read(ctx):
    \"\"\"Read the file.\"\"\"
    return Result(0, outputs={"text": PLACE.read_text() if PLACE.exists() else "gone"})
"""


def left(root: Path, toml: str = "") -> Path:
    flow = "FLOW: f\n  WHEN the file is left\n    AS [one]\n  WHEN the file is read\n    AS [two]\n"
    for file, text in {"skein.toml": toml, "steps/s.py": LEFT, "flows/f.skein": flow}.items():
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        (root / file).write_text(text)
    return root


def test_a_difference_is_found(tmp_path: Path) -> None:
    with pytest.raises(AssertionError, match="the context differ"):
        parts_conformance("flows/f.skein", {}, left(tmp_path))


def test_the_lines_in_one_job_have_no_difference(tmp_path: Path) -> None:
    root = left(tmp_path, '[ci]\ntogether = [["one", "two"]]\n')
    assert parts_conformance("flows/f.skein", {}, root) == 1


@pytest.mark.parametrize("url", ["file://{shared}", "memory://never"])
def test_the_store_of_the_project_is_not_used(url: str, tmp_path: Path) -> None:
    root = project(tmp_path / "project", "once")
    toml = root / "skein.toml"
    shared = tmp_path / "shared"
    toml.write_text(toml.read_text() + f'[store]\nurl = "{url.format(shared=shared)}"\n')
    assert parts_conformance("flows/f.skein", FLOWS["once"][1], root) > 1
    assert not shared.exists()
