"""`OTHERWISE` in the plan (Stage 21)."""

from pathlib import Path
from typing import Any

import pytest

from skein.api.placing import beside_engine_at
from skein.api.results import PlanResult
from skein.cli import main
from skein.model.binding import Literal, Reference
from skein.model.plan import BoundLine, Plan, Problem, plan_hash
from skein.model.serialize import from_json, to_json
from skein.planner.lock import read_lock
from skein.planner.reach import reachable_lines
from skein.registry.settings import used_bindings
from tests.support.v021 import project, skein, write

EXTRA = '''
from skein import Driver, Result, Skip, capability, otherwise, then, wait


class Box(Driver):
    """A box of things."""

    env = ["BOX_KEY:secret"]

    @capability(read_only=True)
    def look(self) -> str: ...

    @capability()
    def put(self, what: str) -> None: ...


class RealBox(Box):
    def look(self) -> str:
        return ""

    def put(self, what: str) -> None: ...


@otherwise("the standard answer for {label} is taken", outputs={"value": str, "sure": bool})
def standard(ctx, label):
    """Take the fixed answer."""
    return Result(0, outputs={"value": label, "sure": False})


@otherwise("work {text}", outputs={"value": str})
def work_instead(ctx, text):
    """The same sentence as a task step."""
    return Result(0, outputs={"value": text})


@otherwise("nothing is done")
def nothing(ctx):
    """Leave the line."""
    return Skip("nothing")


@otherwise("a number is taken", outputs={"value": int})
def number(ctx):
    """Another type."""
    return Result(0, outputs={"value": 1})


@then("the model answers {text}", outputs={"value": str, "sure": bool})
def answers(ctx, text):
    """Answer."""
    return Result(0, outputs={"value": text, "sure": True})


@then("a list is made", outputs={"value": list, "other": object})
def makes_list(ctx):
    """Make a list."""
    return Result(0, outputs={"value": [], "other": 1})


@otherwise("texts are taken", outputs={"value": list[str], "other": str})
def texts(ctx):
    """Take texts."""
    return Result(0, outputs={"value": [], "other": "x"})


@then("the box gives a thing", drivers={"box": ["look"]}, outputs={"value": str})
def gives(ctx):
    """Look into the box."""
    return Result(0, outputs={"value": ctx.drivers.box.look()})


@otherwise("{what} is put into the box", drivers={"box": ["put"]}, outputs={"value": str})
def put_into(ctx, what):
    """Put a thing into the box."""
    ctx.drivers.box.put(what)
    return Result(0, outputs={"value": what})


@wait("until it is over", outputs={"value": str})
def over(ctx):
    """Wait."""
    return True


@otherwise("the file {path:file} is read", outputs={"value": str})
def read_file(ctx, path):
    """Read a file."""
    return Result(0, outputs={"value": path.read_text()})
'''
CONFIG = """
[drivers.box]
use = "steps.extra:RealBox"

[drivers.other_box]
use = "steps.extra:RealBox"
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("BOX_KEY", "k")
    return project(tmp_path, EXTRA, CONFIG)


def planned(root: Path, body: str, inputs: dict[str, Any] | None = None, **options: Any) -> Any:
    sk = skein(root)
    path = write(root, body)
    return sk._plan(path, inputs, sk.registry, **options) if options else sk.plan(path, inputs)


def problems(root: Path, body: str, **inputs: Any) -> list[Problem]:
    return [p for p in planned(root, body, inputs).problems if not p.code.startswith("R0")]


def codes(root: Path, body: str, **inputs: Any) -> list[str]:
    return [p.code for p in problems(root, body, **inputs)]


def instead(result: PlanResult, line: int = 0) -> BoundLine:
    assert result.plan is not None and result.problems == (), result.problems
    found = result.plan.lines[line].otherwise
    assert found is not None
    return found


# -- which step ----------------------------------------------------------------------


def test_it_is_matched_and_bound_like_a_line(root: Path) -> None:
    found = instead(
        planned(
            root, "  THEN the model answers x\n    OTHERWISE the standard answer for a is taken\n"
        )
    )
    assert (found.step_id or "").endswith(":standard")
    assert found.params["label"] == Literal("a")
    assert found.line.keyword == "OTHERWISE" and found.key is None and found.executor == "local"


def test_a_task_step_stands_there_too(root: Path) -> None:
    found = instead(planned(root, "  THEN work a\n    OTHERWISE triage b for c\n"))
    assert (found.step_id or "").endswith(":triage")


def test_the_otherwise_step_goes_first(root: Path) -> None:
    result = planned(root, "  THEN work a\n    OTHERWISE work b\n")
    assert (instead(result).step_id or "").endswith(":work_instead")
    assert (result.plan.lines[0].step_id or "").endswith(":work")


def test_an_otherwise_step_is_no_line(root: Path) -> None:
    (found,) = problems(root, "  WHEN the standard answer for a is taken\n")
    assert found.code == "P002"
    assert "only under OTHERWISE" in found.message and "standard" in found.message


def test_a_step_of_another_kind_does_not_stand_there(root: Path) -> None:
    (found,) = problems(root, "  THEN work a\n    OTHERWISE until it is over\n")
    assert found.code == "P002" and "WAIT" in found.message
    assert found.location is not None and found.location.line == 3


def test_no_step_matches(root: Path) -> None:
    (found,) = problems(root, "  THEN work a\n    OTHERWISE something unknown happens\n")
    assert found.code == "P002" and "OTHERWISE" in found.message


def test_its_literals_are_checked(root: Path) -> None:
    (root / "steps/number.py").write_text(
        "from skein import otherwise\n\n\n@otherwise('take {n:int} things')\n"
        'def take(ctx, n):\n    """Take."""\n'
    )
    assert codes(root, "  THEN work a\n    OTHERWISE take many things\n") == ["P004"]


# -- the checks of a line ---------------------------------------------------------------


def test_its_drivers_are_bound(root: Path) -> None:
    body = "  THEN the box gives a thing\n    OTHERWISE x is put into the box\n"
    result = planned(root, body + "      WITH [other_box]\n")
    assert instead(result).drivers == {"box": "other_box"}
    assert not instead(result).safe and result.plan.lines[0].safe
    assert used_bindings(result.plan) == ["box", "other_box"]
    assert used_bindings(result.plan, {2}) == ["box"]
    assert reachable_lines(result.plan) == {2, 3}
    assert codes(root, body + "      WITH [nothing]\n") == ["P015"]


def test_a_retry_of_a_step_that_is_not_safe(root: Path) -> None:
    body = "  THEN work a\n    OTHERWISE x is put into the box\n      RETRY 2 TIMES EVERY 1 s\n"
    assert codes(root, body) == ["P020"]


def test_its_secrets_are_needed(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = write(root, "  THEN work a\n    OTHERWISE x is put into the box\n")
    monkeypatch.delenv("BOX_KEY")
    result = skein(root).plan(path)
    assert "P017" in [p.code for p in result.problems]


def test_a_dry_run_needs_its_dry_outputs(root: Path) -> None:
    body = "  THEN work a\n    OTHERWISE x is put into the box\n"
    result = planned(root, body, dry_run=True)
    assert [p.code for p in result.problems] == ["P028"]


def test_a_file_that_it_reads_must_exist(root: Path) -> None:
    body = "  THEN work a\n    OTHERWISE the file {input.path} is read\n"
    assert codes(root, body, path="missing.txt") == ["P037"]


def test_a_tag_of_the_line_is_not_a_tag_of_what_is_done_instead(root: Path) -> None:
    big = '[executors.big]\ntype = "local"\noffers = ["gpu"]\n'
    offers = f'{CONFIG}\n[executors.local]\ntype = "local"\n{big}'
    (root / "skein.toml").write_text(offers)
    body = "  THEN work a\n    REQUIRES [gpu]\n    OTHERWISE the standard answer for a is taken\n"
    result = planned(root, body)
    assert result.plan.lines[0].executor == "big" and instead(result).executor == "local"
    result = planned(root, "  REQUIRES [gpu]\n" + body)
    assert instead(result).executor == "big"
    moved = beside_engine_at(result.plan, "big")
    assert moved.lines[0].otherwise is not None


def test_the_lock_file_has_its_step(root: Path) -> None:
    result = planned(root, "  THEN work a\n    OTHERWISE triage b for c\n")
    skein(root).lock(result)
    entries = read_lock(root)["flows/test.skein"]
    assert sorted(entries) == ["2", "3"] and entries["3"]["step"].endswith(":triage")


# -- references --------------------------------------------------------------------------


def test_the_facts_of_the_failure(root: Path) -> None:
    body = (
        "  THEN work a\n    AS [one]\n    OTHERWISE triage {failure.message} for {failure.step}\n"
    )
    assert instead(planned(root, body)).params["issue"] == Reference("failure", ("message",))
    assert codes(root, body.replace("{failure.step}", "{failure.reason}")) == []


def test_another_fact_is_unknown(root: Path) -> None:
    for name in ("{failure.attempts}", "{failure}", "{failure.step.x}"):
        (found,) = problems(root, f"  THEN work a\n    OTHERWISE work {name}\n")
        assert found.code == "D007" and "{failure.reason}" in (found.hint or "")


def test_the_facts_are_read_on_that_line_only(root: Path) -> None:
    body = "  THEN work {failure.message}\n    OTHERWISE work b\n"
    (found,) = problems(root, body)
    assert found.code == "D001" and "OTHERWISE" in (found.hint or "")
    (found,) = problems(root, "  THEN work a\n  THEN work {failure.message}\n    AS [two]\n")
    assert found.code == "D001"


def test_a_line_named_failure_still_works(root: Path) -> None:
    body = "  THEN work a\n    AS [failure]\n  THEN work {failure.value}\n    AS [two]\n"
    assert codes(root, body) == []


def test_it_reads_what_the_line_can_read(root: Path) -> None:
    before = "  THEN work a\n    AS [one]\n"
    assert (
        codes(root, before + "  THEN work b\n    AS [two]\n    OTHERWISE work {one.value}\n") == []
    )
    (found,) = problems(root, "  THEN work b\n    AS [two]\n    OTHERWISE work {two.value}\n")
    assert found.code == "D001" and found.location is not None and found.location.line == 4
    (found,) = problems(root, "  THEN work b\n    OTHERWISE work {nobody.value}\n")
    assert found.code == "D001" and found.location is not None and found.location.line == 3


def test_an_input_that_only_it_reads(root: Path) -> None:
    body = "  THEN work a\n    OTHERWISE work {input.x}\n"
    assert codes(root, body) == ["P012"]
    assert planned(root, body, {"x": "1"}).required_inputs == ("x",)


def test_in_a_scenario_with_needs_and_in_a_pass(root: Path) -> None:
    body = (
        '  RUN [One] for "a"\n  RUN [All]\n  SCENARIO: One\n    NEEDS {name}\n    THEN work b\n'
        "      OTHERWISE triage {name} for {failure.reason}\n"
        "  SCENARIO OUTLINE: All\n    THEN work c\n      OTHERWISE triage {x} for {failure.step}\n"
        "    PER [x] IN {input.items}\n"
    )
    assert codes(root, body, items=["a"]) == []


# -- the outputs -------------------------------------------------------------------------

ANSWER = "  WHEN the model answers x\n    AS [answer]\n    OTHERWISE {}\n"


@pytest.mark.parametrize(
    ("reader", "line"),
    [
        ("  THEN work {answer.sure}\n    AS [next]\n", 5),
        ("    ON the model is not [!sure]\n      GO to [Other]\n", 5),
        ("    ON [sure = false]\n      GO to [Other]\n", 5),
        ("  THEN work b\n    AS [next]\n    OTHERWISE triage {answer.sure} for c\n", 7),
        ("  RUN [Named] {answer.sure}\n", 5),
    ],
)
def test_an_output_that_is_read_and_not_given(root: Path, reader: str, line: int) -> None:
    rest = (
        "  SCENARIO: Other\n    THEN work z\n  SCENARIO: Named\n    NEEDS {a}\n    THEN work {a}\n"
    )
    good = ANSWER.format("the standard answer for a is taken")
    assert codes(root, good + reader + rest) == []
    (found,) = problems(root, ANSWER.format("work b") + reader + rest)
    assert found.code == "P056"
    assert found.location is not None and found.location.line == 4
    assert "'sure'" in found.message and f"line {line} reads it" in found.message


def test_a_step_that_can_only_skip(root: Path) -> None:
    body = ANSWER.format("nothing is done")
    assert codes(root, body) == []
    (found,) = problems(root, body + "  THEN work {answer.value}\n")
    assert found.code == "P056" and "no outputs" in found.message
    assert codes(root, body + "  THEN work {answer.value?}\n") == []


def test_an_output_of_another_type(root: Path) -> None:
    body = ANSWER.format("a number is taken")
    assert codes(root, body) == []
    for reader in ("{answer.value}", "{answer.value?}"):
        (found,) = problems(root, f"{body}  THEN work {reader}\n")
        assert found.code == "P056" and "int" in found.message and "str" in found.message


def test_a_wider_type_of_the_line_takes_a_narrower_one(root: Path) -> None:
    body = (
        "  THEN a list is made\n    AS [made]\n    OTHERWISE texts are taken\n"
        "  THEN work {made.value} and {made.other}\n"
    )
    assert codes(root, body) == []


def test_the_source_of_an_outline_and_the_return_line_are_readers(root: Path) -> None:
    body = (
        "  THEN a list is made\n    AS [made]\n    OTHERWISE work b\n  RUN [All]\n"
        "  SCENARIO OUTLINE: All\n    THEN work {x}\n    PER [x] IN {made.value}\n"
    )
    assert codes(root, body) == ["P056"]
    assert codes(root, body.replace("work b", "texts are taken")) == []
    body = (
        "  RUN [One]\n    AS [its]\n  SCENARIO: One\n    WHEN the model answers x\n"
        "      AS [answer]\n      OTHERWISE work b\n    RETURN {answer.sure}\n"
    )
    (found,) = problems(root, body)
    assert found.code == "P056" and "line 8" in found.message


# -- the plan as data -----------------------------------------------------------------------


def test_the_plan_as_json_and_its_hash(root: Path) -> None:
    body = "  THEN work a\n    OTHERWISE triage b for c\n"
    built = planned(root, body).plan
    assert from_json(Plan, to_json(built)) == built and plan_hash(built) == built.hash
    other = planned(root, body.replace("for c", "for d")).plan
    assert other.hash != built.hash and other.lines[0].line_hash != built.lines[0].line_hash
    plain = planned(root, "  THEN work a\n").plan
    assert "otherwise" not in str(to_json(plain))


def test_skein_plan_prints_it(root: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = write(root, "  THEN work a\n    OTHERWISE triage b for c\n")
    assert main(["plan", str(path), "--root", str(root)]) == 0
    printed = capsys.readouterr().out
    assert "3: OTHERWISE triage b for c -> " in printed and "3 | triage | local" in printed


# -- at the end of a scenario and under a RUN line -----------------------------------------------


def scenario(end: str, returns: str = "", reads: str = "", line: str = "work a") -> str:
    """A call whose scenario ends with an OTHERWISE."""
    returns = f"    RETURN {returns}\n" if returns else ""
    reads = f"  THEN work {reads}\n" if reads else ""
    return (
        f"  RUN [Main]\n    AS [got]\n{reads}"
        f"  SCENARIO: Main\n    THEN {line}\n      AS [made]\n{returns}    OTHERWISE {end}\n"
    )


@pytest.mark.parametrize(
    ("end", "returns", "line"),
    [
        ("work b", "{made.value}", "work a"),  # one value has no name of its own
        ("a number is taken", "{input.any}", "work a"),  # a type that nobody knows
        ("nothing is done", "{made.value}", "work a"),
        ("work b", "", "work a"),
        (
            "the standard answer for x is taken",
            "{made.value} AS [value] AND {made.sure} AS [sure]",
            "the model answers a",
        ),
    ],
)
def test_outputs_that_fit_the_return(root: Path, end: str, returns: str, line: str) -> None:
    assert codes(root, scenario(end, returns, line=line), any="x") == []


@pytest.mark.parametrize(
    ("end", "returns", "says"),
    [
        ("the standard answer for x is taken", "{made.value}", "the line returns one value"),
        ("work b", "{made.value} AS [other]", "it gives value, and the line returns other"),
        ("work b", "{made.value} AS [value] AND {made.value} AS [b]", "returns value and b"),
        ("a number is taken", "{made.value}", "'value' is int, and the line returns str"),
        ("a number is taken", "{made.value} AS [value]", "'value' is int"),
    ],
)
def test_outputs_that_do_not_fit_the_return(root: Path, end: str, returns: str, says: str) -> None:
    (problem,) = problems(root, scenario(end, returns))
    assert problem.location is not None
    assert (problem.code, problem.location.line) == ("P056", 8)
    assert "do not fit the RETURN line 7" in problem.message and says in problem.message


def test_a_scenario_that_can_only_skip_and_is_read(root: Path) -> None:
    (problem,) = problems(root, scenario("nothing is done", "{made.value}", "{got.value}"))
    assert problem.code == "P056" and "'value' is missing" in problem.message
    assert codes(root, scenario("nothing is done", "{made.value}", "{got.value?}")) == []


def test_the_outputs_under_a_run_line(root: Path) -> None:
    body = (
        "  RUN [Main]\n    AS [got]\n    OTHERWISE {}\n  THEN work {{got.value}}\n"
        "  SCENARIO: Main\n    THEN work a\n      AS [made]\n    RETURN {{made.value}}\n"
    )
    assert codes(root, body.format("work b")) == []
    (problem,) = problems(root, body.format("nothing is done"))
    assert problem.location is not None
    assert (problem.code, problem.location.line) == ("P056", 4)


def test_what_the_end_of_a_scenario_can_read(root: Path) -> None:
    """Any line may be the one that failed, so nothing of the scenario is there for certain."""
    assert codes(root, scenario("work {made.value}")) == ["D002"]
    assert codes(root, scenario("work {made.value?}")) == []
    assert codes(root, scenario("work {failure.message}")) == []
    assert codes(root, scenario("work {nobody.value?}")) == ["D001"]
    assert codes(root, "  THEN work c\n    AS [first]\n" + scenario("work {first.value}")) == []


def test_a_scenario_with_an_otherwise_runs_only_through_run(root: Path) -> None:
    body = "  GO to [Main]\n  SCENARIO: Main\n    THEN work a\n    OTHERWISE work b\n"
    (problem,) = problems(root, body)
    assert problem.code == "P044" and "OTHERWISE" in problem.message


def test_the_count_of_settled_passes(root: Path) -> None:
    body = (
        "  RUN [Many]\n    AS [all]\n  THEN work {all.settled}\n"
        "  SCENARIO OUTLINE: Many\n    THEN work {item}\n      AS [made]\n"
        "    RETURN {made.value} AS [NAME]\nEND    PER [item] IN {input.items}\n"
    )
    end = "    OTHERWISE the standard answer for x is taken\n"
    returns = "[settled]"
    assert codes(root, body.replace("END", "").replace("NAME", "value"), items=[1]) == ["D003"]
    own = body.replace("[NAME]", returns)
    assert codes(root, own.replace("END", ""), items=[1]) == []
    assert "P011" in codes(root, own.replace("END", end), items=[1])
    assert (
        codes(
            root, body.replace("END", "    OTHERWISE work b\n").replace("NAME", "value"), items=[1]
        )
        == []
    )


def test_the_plan_knows_the_end_of_a_scenario(root: Path) -> None:
    result = planned(root, scenario("put is put into the box", "{made.value}"))
    assert result.plan is not None and result.problems == ()
    first = result.plan.lines[1]
    assert first.scenario_otherwise is not None and first.scenario_otherwise.returns == ("",)
    assert first.scenario_otherwise.drivers == {"box": "box"}
    assert "box" in used_bindings(result.plan)
    assert from_json(Plan, to_json(result.plan)) == result.plan
    assert 8 in reachable_lines(result.plan)
    other = planned(root, scenario("x is put into the box", "{made.value}")).plan
    assert plan_hash(other) != plan_hash(result.plan)
