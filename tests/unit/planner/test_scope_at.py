"""The scope at a position of a feature (docs/11 · The scope at a line)."""

from pathlib import Path

import pytest

from skein import Skein

STEPS = '''from skein import Result, then


@then("start with {x}", outputs={"n": int})
def start(ctx, x):
    """Start."""
    return Result(0)


@then("ask {x}", outputs={"team": str, "score": float})
def ask(ctx, x):
    """Ask."""
    return Result(0)


@then("send {x}", outputs={"id": str})
def send(ctx, x):
    """Send."""
    return Result(0)
'''
FEATURE = """FLOW: Triage
  SCENARIO: Main
    THEN start with {input.name}
    RUN [Per ticket]
      AS [tickets]
    THEN send {config.team.channel}

  SCENARIO OUTLINE: Per ticket
    THEN ask {ticket.issue}
      AS [first]
      WITH [model]

    THEN send {first.team}
    PER [ticket] IN {config.file}
"""


@pytest.fixture
def root(tmp_path: Path) -> Path:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "t.csv").write_text("issue,company\na,b\n")
    (tmp_path / "skein.toml").write_text('[config]\nfile = "t.csv"\nteam.channel = "#x"\n')
    (tmp_path / "f.skein").write_text(FEATURE)
    return tmp_path


def names(root: Path, line: int, column: int = 1) -> list[str]:
    return [n.name for n in Skein(root).scope_at("f.skein", line, column).names]


def test_inside_an_outline(root: Path) -> None:
    found = Skein(root).scope_at("f.skein", 13)
    assert [n.name for n in found.names] == ["start", "first"]
    assert found.names[1].outputs == {"team": "str", "score": "float"}
    assert found.names[1].always and found.names[1].line == 9
    (variable,) = found.loop_variables
    assert (variable.name, variable.fields) == ("ticket", ("issue", "company"))
    assert found.partial_from is None


def test_a_line_does_not_see_itself_or_later_ones(root: Path) -> None:
    assert names(root, 9) == ["start"]
    assert names(root, 11) == ["start"]  # a line that continues line 9
    assert names(root, 12) == ["start", "first"]  # a new line
    assert names(root, 12, 7) == ["start"]  # further in: it continues line 9
    assert names(root, 2) == [] and names(root, 1) == []


def test_after_the_outline(root: Path) -> None:
    found = Skein(root).scope_at("f.skein", 6)
    assert [n.name for n in found.names] == ["start", "tickets"]
    assert "results" in found.names[1].outputs and found.loop_variables == ()


def test_the_rest_of_the_feature(root: Path) -> None:
    found = Skein(root).scope_at("f.skein", 3)
    assert found.inputs == ("name",)
    assert [(c.name, c.type) for c in found.config] == [("file", "str"), ("team.channel", "str")]
    assert [(s.name, s.outline) for s in found.scenarios] == [("Main", False), ("Per ticket", True)]
    assert [(s.line, s.key) for s in found.stops] == [
        (3, "start"),
        (4, "tickets"),
        (6, "send"),
        (9, "per_ticket.first"),
        (13, "per_ticket.send"),
    ]


def test_typed_config(root: Path) -> None:
    (root / "config").mkdir()
    (root / "config/schema.py").write_text(
        "from skein import Settings, setting\n\n\nclass Project(Settings):\n"
        "    file: str = setting('t.csv')\n    limit: int = setting(3)\n"
    )
    (root / "skein.toml").write_text("")
    found = Skein(root).scope_at("f.skein", 3)
    assert [(c.name, c.type) for c in found.config] == [("file", "str"), ("limit", "int")]


def test_a_syntax_error(root: Path) -> None:
    text = FEATURE.splitlines()
    text[11] = "    WHENEVER {{"
    (root / "f.skein").write_text("\n".join(text) + "\n")
    found = Skein(root).scope_at("f.skein", 8)
    assert found.partial_from == 12
    assert [s.name for s in found.scenarios] == ["Main", "Per ticket"]
    assert names(root, 6) == ["start", "tickets"]
    assert names(root, 12) == ["start", "first"]
    (root / "f.skein").write_text("nothing\n")
    assert Skein(root).scope_at("f.skein", 1).partial_from == 1
    (root / "f.skein").write_text("")
    assert Skein(root).scope_at("f.skein", 1).names == ()


def test_a_scenario_nothing_calls_yet(root: Path) -> None:
    (root / "f.skein").write_text(FEATURE.replace("    RUN [Per ticket]\n      AS [tickets]\n", ""))
    assert names(root, 11) == ["first"]


def test_a_value_of_some_paths(root: Path) -> None:
    (root / "f.skein").write_text(
        "FLOW: F\n  SCENARIO: A\n    THEN start with a\n"
        "      ON many [n > 1]\n        GO to [B]\n"
        "    THEN ask b\n    GO to [B]\n\n  SCENARIO: B\n    THEN send c\n"
    )
    found = Skein(root).scope_at("f.skein", 10).names
    assert [(n.name, n.always) for n in found] == [("start", True), ("ask", False)]


def test_the_fields_of_a_list(root: Path) -> None:
    def fields(name: str, text: str) -> object:
        (root / name).write_text(text)
        (root / "skein.toml").write_text(f'[config]\nfile = "{name}"\nteam.channel = "#x"\n')
        return Skein(root).scope_at("f.skein", 9).loop_variables[0].fields

    assert fields("t.jsonl", '{"a": 1, "b": 2}\n') == ("a", "b")
    assert fields("t.jsonl", "{") is None and fields("t.txt", "a\n") is None
    (root / "skein.toml").write_text('[config]\nfile = [{q = 1}]\nteam.channel = "#x"\n')
    assert Skein(root).scope_at("f.skein", 9).loop_variables[0].fields == ("q",)


def test_the_outputs_of_a_parallel_scenario(root: Path) -> None:
    (root / "f.skein").write_text(
        "FLOW: F\n  RUN [Side]\n    AS [aside]\n  THEN start with a\n  RUN [Join]\n"
        "\n  SCENARIO: Side\n    THEN ask b\n    RETURN {ask.answer}\n    IN PARALLEL\n"
        "\n  SCENARIO: Join\n    THEN send c\n    AFTER [Side]\n"
        "\n  SCENARIO: Other\n    THEN send d\n"
    )
    assert names(root, 5) == ["start"]  # line 5 is below its RUN line, and cannot read it
    assert names(root, 13) == ["aside", "start"]
    found = Skein(root).scope_at("f.skein", 13).names
    assert next(n.outputs for n in found if n.name == "aside").keys() == {"value"}


def test_the_codes_that_a_step_names(tmp_path: Path) -> None:
    (tmp_path / "steps").mkdir()
    (tmp_path / "steps/s.py").write_text(
        STEPS.replace('outputs={"id": str})', 'outputs={"id": str}, codes={4: "late", 3: "gone"})')
    )
    (tmp_path / "skein.toml").write_text("")
    (tmp_path / "f.skein").write_text("FLOW: F\n  THEN send a\n    AS [sent]\n  THEN ask b\n")
    (name,) = Skein(tmp_path).scope_at("f.skein", 4).names
    assert (name.name, name.outputs, name.codes) == ("sent", {"id": "str"}, ("gone", "late"))


OTHERWISE = """FLOW: Triage
  SCENARIO: Main
    THEN start with a
    THEN ask a
      AS [failure]
      OTHERWISE start with {failure.message}
    RUN [Part]
      AS [part]
      OTHERWISE send a
    THEN send a
  SCENARIO: Part
    THEN ask b
      AS [answer]
    RETURN {answer.team}
    OTHERWISE send b
"""
FAILURE = {"step": "str", "reason": "str", "message": "str"}


def test_the_failure_on_an_otherwise_line(root: Path) -> None:
    """Only there; a line with the name `failure` gives way, and its own line is not there."""
    (root / "f.skein").write_text(OTHERWISE)
    sk = Skein(root)
    for line, others in ((6, ["start"]), (9, ["start"]), (15, ["start", "answer"])):
        *rest, failure = sk.scope_at("f.skein", line).names
        assert (failure.name, failure.line, failure.outputs) == ("failure", line, FAILURE)
        assert failure.always and [name.name for name in rest] == others, line
    assert "failure" not in names(root, 4)
    assert [n.outputs for n in sk.scope_at("f.skein", 10).names if n.name == "failure"] == [
        {"team": "str", "score": "float"}
    ]


def test_the_lines_of_a_scenario_that_failed(root: Path) -> None:
    (root / "f.skein").write_text(OTHERWISE)
    found = Skein(root).scope_at("f.skein", 15).names
    assert {name.name: name.always for name in found} == {
        "start": True,  # a line before the call
        "answer": False,
        "failure": True,
    }


def test_an_otherwise_that_is_not_finished(root: Path) -> None:
    text = "FLOW: F\n  SCENARIO: A\n    THEN ask a\n      AS [answer]\n      OTHERWISE\n"
    (root / "f.skein").write_text(text)
    assert names(root, 5) == ["failure"]
