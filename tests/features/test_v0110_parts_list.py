"""`Skein.parts`: what each job of a CI is (D98, D109, D113)."""

from __future__ import annotations

from pathlib import Path

import pytest

from skein import Skein
from skein.cli import main

STEPS = """from skein import Result, then, watch, when


@when("put {word}", outputs={"word": str})
def put(ctx, word):
    \"\"\"Put a word down.\"\"\"
    return Result(0, outputs={"word": word})


@then("print {word}", outputs={}, env=["PRINTER_TOKEN:secret"])
def show(ctx, word):
    \"\"\"Print a word.\"\"\"
    return Result(0)


@watch("look at {word}", events=["step.after"])
def look_at(ctx, word):
    \"\"\"Look at a word now and then.\"\"\"
    return Result(0)
"""
FLOW = """FLOW: f
  WHEN put one
    AS [one]
  WHEN put two
    AS [two]
    REQUIRES [gpu]
  RUN [Words]
    AS [words]
  THEN print {one.word}

  SCENARIO OUTLINE: Words
    THEN print {word}
      AS [printed]
      REQUIRES [network:internal]
    PER [word] IN {input.file}
"""
TOML = '[executors.local]\ntype = "local"\noffers = ["gpu", "network:internal"]\n'


def project(root: Path, flow: str = FLOW, toml: str = TOML) -> Skein:
    for name, text in {"skein.toml": toml, "steps/s.py": STEPS, "flows/f.skein": flow}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    return Skein(root)


def test_a_part_for_each_line_of_the_root(tmp_path: Path) -> None:
    found = project(tmp_path).parts("flows/f.skein")
    assert not found.problems and found.whole == ()
    assert [(p.key, p.line, p.to) for p in found.parts] == [
        ("one", 2, "2"),
        ("two", 4, "4"),
        ("words", 7, "7"),
        ("show", 9, "9"),
    ]
    assert [p.title for p in found.parts][2:] == ["RUN [Words]", "THEN print {one.word}"]
    assert [p.requires for p in found.parts] == [(), ("gpu",), ("network:internal",), ()]
    assert [p.secrets for p in found.parts] == [(), (), ("PRINTER_TOKEN",), ("PRINTER_TOKEN",)]
    assert not any(p.needs_store for p in found.parts)


OTHER = "FLOW: g\n  WHEN put one\n    AS [build]\n  WHEN put two\n    AS [test]\n"


def ci(root: Path, *groups: str) -> Skein:
    toml = f"{TOML}[ci]\ntogether = [{', '.join(groups)}]\n"
    sk = project(root, toml=toml)
    (root / "flows/g.skein").write_text(OTHER)
    return Skein(sk.root)


def together_said(sk: Skein) -> list[str]:
    return [p.message for p in sk.check_all()[0] if p.code == "C002"]


def test_lines_that_a_person_joins(tmp_path: Path) -> None:
    sk = ci(tmp_path, '["one", "two"]')
    found = sk.parts("flows/f.skein")
    assert not found.problems
    first = found.parts[0]
    assert [p.key for p in found.parts] == ["two", "words", "show"]
    assert (first.to, first.title, first.requires) == ("4", "WHEN put one; WHEN put two", ("gpu",))
    assert len(sk.parts("flows/g.skein").parts) == 2  # it has not both names
    assert together_said(sk) == []


@pytest.mark.parametrize(
    ("group", "text"),
    [
        ('["one", "three"]', "no flow has a line with the key three"),
        ('["2", "4"]', "no flow has a line with the key 2, 4"),
        ('["one", "test"]', "no flow has all of these lines"),
        ('["one", "words"]', "not neighbours"),
    ],
)
def test_a_group_that_cannot_be(tmp_path: Path, group: str, text: str) -> None:
    sk = ci(tmp_path, group)
    found = sk.parts("flows/f.skein")
    [problem] = found.problems
    assert problem.code == "C002" and text in problem.message, problem.message
    assert problem.location is not None
    lines = (tmp_path / "skein.toml").read_text().splitlines()
    assert lines[problem.location.line - 1].startswith("together")
    assert len(found.parts) == 4
    assert together_said(sk) == [problem.message]


APART = "FLOW: h\n" + "".join(
    f"  WHEN put {word}\n    AS [{word}]\n" for word in ("one", "x", "two")
)


@pytest.mark.parametrize("place", ["flows/h.skein", "elsewhere/h.skein"])
def test_a_group_that_holds_in_one_flow_only(
    place: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    sk = ci(tmp_path, '["one", "two"]')
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / place).write_text(APART)
    sk = Skein(sk.root)
    found = sk.parts(place)
    assert not found.problems and [p.key for p in found.parts] == ["one", "x", "two"]
    assert found.apart == ("ci.together ['one', 'two'] does not hold here: not neighbours",)
    assert together_said(sk) == [] and not sk.parts("flows/f.skein").apart
    assert main(["part", "list", str(tmp_path / place), "--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.count("does not hold here") == 1


def test_a_flow_outside_flows_can_hold_a_group(tmp_path: Path) -> None:
    sk = ci(tmp_path, '["one", "x"]')
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere/h.skein").write_text(APART)
    found = Skein(sk.root).parts("elsewhere/h.skein")
    assert not found.problems and [p.key for p in found.parts] == ["x", "two"]


def test_an_unknown_setting_of_ci(tmp_path: Path) -> None:
    found = project(tmp_path, toml=TOML + "[ci]\nwith = []\n")
    assert [p.message for p in found.config.problems] == ["ci.with: unknown setting"]


def test_one_line_is_one_part_and_once_needs_a_store(tmp_path: Path) -> None:
    flow = "FLOW: f\n  WHEN put one\n    ONCE\n"
    found = project(tmp_path, flow=flow).parts("flows/f.skein")
    assert [(p.line, p.needs_store) for p in found.parts] == [(2, True)], found.problems


def test_a_watch_for_the_whole_run_makes_one_job(tmp_path: Path) -> None:
    flow = (
        "FLOW: f\n  BACKGROUND:\n    WATCH look at x\n\n"
        "  WHEN put one\n    AS [one]\n  WHEN put two\n    AS [two]\n"
    )
    found = project(tmp_path, flow=flow).parts("flows/f.skein")
    assert len(found.whole) == 1 and "WATCH" in found.whole[0], found.problems
    assert [(p.line, p.title) for p in found.parts] == [(7, "WHEN put one; WHEN put two")]
