"""One sentence in two step packages (R17, docs/05 · The same sentence in two packages)."""

from collections.abc import Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Skein
from skein.model.definitions import CapabilityDef, DriverDef, StepDef
from skein.model.feature import Line, Location, SubLines, With
from skein.model.plan import Problem
from skein.planner.match import match_line
from skein.registry.sources import StepSources
from tests.support.v021 import write

OPEN = CapabilityDef("create_issue")
JIRA = DriverDef("jira:Jira", capabilities=(OPEN,))
GITLAB = DriverDef("gitlab:GitLab", capabilities=(OPEN,))
BOUND = {"jira": JIRA, "gitlab": GITLAB, "work_jira": JIRA, "other": DriverDef("other:Other")}
SENTENCE = "the issue {title} is opened in {project}"
PACKAGES = frozenset({"skein-steps-jira", "skein-steps-gitlab"})


def issue(service: str, pattern: str = SENTENCE) -> StepDef:
    drivers: dict[str, tuple[str, ...]] = {service: ("create_issue",)}
    return StepDef(f"{service}_steps:open_issue", "Then", "task", pattern, "issue", drivers=drivers)


def sources(first: str = "jira", second: str = "gitlab", folder: Any = ()) -> StepSources:
    found = [(f"skein-steps-{name}", [issue(name)]) for name in (first, second)]
    return StepSources([*folder, *found], PACKAGES)


def match(
    *withs: str, sources: StepSources, contracts: Mapping[str, DriverDef] = BOUND
) -> StepDef | Problem:
    here = Location("test.skein", 4)
    lines = tuple(With(f"[{name}]", (name,), here) for name in withs)
    text = "the issue Printer broken is opened in support"
    line = Line("THEN", "THEN", "task", text, None, SubLines(withs=lines), (), here)
    return match_line(line, sources, contracts)


@pytest.mark.parametrize("order", [("jira", "gitlab"), ("gitlab", "jira")])
@pytest.mark.parametrize(
    ("binding", "service"), [("jira", "jira"), ("gitlab", "gitlab"), ("work_jira", "jira")]
)
def test_the_with_line_chooses(order: tuple[str, str], binding: str, service: str) -> None:
    assert match(binding, sources=sources(*order)) == issue(service)


@pytest.mark.parametrize("withs", [(), ("other",), ("unknown",)])
def test_without_a_choice_it_is_a_problem(withs: tuple[str, ...]) -> None:
    found = match(*withs, sources=sources())
    assert isinstance(found, Problem) and found.code == "P052"
    for part in ("skein-steps-jira", "skein-steps-gitlab", "jira_steps:open_issue"):
        assert part in found.message
    assert found.location == Location("test.skein", 4)
    assert found.hint is not None and "WITH" in found.hint and "[use] steps" in found.hint


def test_two_packages_for_one_service_are_a_problem() -> None:
    both = [("skein-steps-jira", [issue("jira")]), ("skein-steps-gitlab", [issue("jira")])]
    both[1][1][0] = StepDef(**{**vars(issue("jira")), "id": "more:open_issue"})
    assert isinstance(match("jira", sources=StepSources(both, PACKAGES)), Problem)


def test_a_step_of_the_project_goes_first() -> None:
    own = issue("other")
    assert match(sources=sources(folder=[("steps/", [own])])) == own


def test_the_folder_is_not_asked_after_a_package() -> None:
    last = StepSources([*sources().sources[:1], ("steps/", [issue("other")])], PACKAGES)
    assert match(sources=last) == issue("jira")
    behind = StepSources([*last.sources, *sources().sources[1:]], PACKAGES)
    assert isinstance(match(sources=behind), Problem)


def test_the_same_step_in_two_packages_is_one() -> None:
    same = [(name, [issue("jira")]) for name in sorted(PACKAGES)]
    assert match(sources=StepSources(same, PACKAGES)) == issue("jira")


def test_the_longer_sentence_is_meant_when_the_drivers_do_not_decide() -> None:
    longer = issue("gitlab", "the issue {title} is opened {how} support")
    fuller = issue("gitlab", "the issue Printer {title} is opened in {project}")
    crossed = StepSources(
        [("skein-steps-jira", [issue("jira")]), ("skein-steps-gitlab", [longer])], PACKAGES
    )
    assert isinstance(match(sources=crossed), Problem)
    found = StepSources(
        [("skein-steps-jira", [issue("jira")]), ("skein-steps-gitlab", [fuller])], PACKAGES
    )
    assert match(sources=found) == fuller
    assert match("jira", sources=found) == issue("jira")


SERVICE = """from skein import Driver, Result, capability, then
from skein.model.interface import INTERFACE as SKEIN_INTERFACE  # noqa: F401


class {name}(Driver):
    '''Opens issues.'''

    @capability()
    def create_issue(self, title: str) -> str:
        '''Open an issue.'''
        return "{name}: " + title


@then("the issue {{title}} is opened in {{project}}", drivers={{"{low}": ["create_issue"]}},
      outputs={{"said": str}}, dry_outputs={{"said": "dry"}})
def issue(ctx, title, project):
    '''Open an issue.'''
    return Result(0, outputs={{"said": ctx.drivers.{low}.create_issue(title)}})
"""


def test_the_example_of_the_request(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from importlib.metadata import entry_points as real

    (tmp_path / "flows").mkdir()
    toml = '[use]\nsteps = ["skein-steps-jira", "skein-steps-gitlab"]\n'
    entries = []
    for name in ("Jira", "GitLab"):
        low = name.lower()
        (tmp_path / f"r17_{low}.py").write_text(SERVICE.format(name=name, low=low))
        toml += f'[drivers.{low}]\nuse = "r17_{low}:{name}"\n'
        dist = SimpleNamespace(name=f"skein-steps-{low}")
        entries.append(SimpleNamespace(name=low, value=f"r17_{low}", dist=dist))
    (tmp_path / "skein.toml").write_text(toml)
    monkeypatch.setattr(
        "skein.registry.discover.entry_points",
        lambda group: entries if group == "skein.steps" else real(group=group),
    )
    line = "  THEN the issue Printer broken is opened in support\n    AS [issue]\n"
    path = write(tmp_path, line + "    WITH [gitlab]\n  RETURN {issue.said}\n")
    run = Skein(tmp_path).run(path, executor="inline")
    assert run.status == "passed", run.explain()
    assert run.outputs("issue") == {"said": "GitLab: Printer broken"}
    problems = Skein(tmp_path).check(write(tmp_path, line))
    assert [p.code for p in problems] == ["P052"]
