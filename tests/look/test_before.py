"""What each command writes with no terminal, against `before/`: the look before the new design."""

from __future__ import annotations

from pathlib import Path

import pytest

from skein.cli import main
from skein.look.failures import UNKNOWN
from tests.look.capture import Answer, answer, prepare, read
from tests.look.cases import CASES, COMMANDS
from tests.look.compare import RULES, named, rows
from tests.look.save import answers

pytestmark = pytest.mark.smoke

BEFORE = Path(__file__).parent / "before"


@pytest.fixture(scope="module")
def now() -> dict[str, Answer]:
    return answers()


def test_every_command_has_a_case(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--help"])
    listed = capsys.readouterr().out.split("{", 1)[1].split("}", 1)[0]
    named = [name.strip() for name in listed.replace("\n", "").split(",")]
    assert sorted(named) == sorted(COMMANDS)
    assert {case.arguments[0] for case in CASES if case.arguments} >= set(COMMANDS)


def test_every_case_has_its_file_and_every_file_its_case() -> None:
    names = [case.name for case in CASES]
    assert len(set(names)) == len(names)
    assert sorted(f"{name}.txt" for name in names) == sorted(p.name for p in BEFORE.iterdir())


def before(name: str) -> Answer:
    return read((BEFORE / f"{name}.txt").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", [case.name for case in CASES])
def test_every_difference_has_a_row(name: str, now: dict[str, Answer]) -> None:
    assert now[name].status == before(name).status
    assert named(before(name), now[name])[1] == []


def test_a_slow_computer_changes_nothing_of_a_run_with_a_service(tmp_path: Path) -> None:
    """The service was ready before a slow step had ended, so its line stood in the answer."""
    case = next(case for case in CASES if case.name == "run-service")
    root = prepare(case, tmp_path)
    steps = root / "steps/shop.py"
    text = steps.read_text(encoding="utf-8")
    slow = '    if name == "broken":\n'
    assert text.count(slow) == 1
    steps.write_text(text.replace(slow, "    __import__('time').sleep(4)\n" + slow), "utf-8")
    found = answer(case, root, tmp_path)
    assert found.status == 0 and named(before("run-service"), found)[1] == []


def test_json_is_the_same_byte_for_byte(now: dict[str, Answer]) -> None:
    asked = [c.name for c in CASES if "--json" in c.arguments or "json" in c.arguments]
    assert len(asked) > 10
    for name in asked:
        assert now[name].out == before(name).out, name


def test_every_row_has_a_rule_and_is_used(now: dict[str, Answer]) -> None:
    assert rows() == list(RULES)
    used = set().union(*(named(before(name), answer)[0] for name, answer in now.items()))
    assert used == set(RULES)


def test_a_failure_says_why_and_what_to_do(now: dict[str, Answer]) -> None:
    """The words for an error that nobody thought of are never needed in a case."""
    assert not [name for name, answer in now.items() if UNKNOWN in answer.err]
