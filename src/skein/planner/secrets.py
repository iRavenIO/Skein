"""Whether the secrets of the lines are defined where their jobs run (docs/16 · Secrets)."""

from __future__ import annotations

from collections.abc import Container, Iterable, Mapping

from skein.model.definitions import DriverDef, StepDef
from skein.model.plan import BoundLine, Problem
from skein.model.protocols import Executor

MISSING_THERE = "P048"
NOT_ASKED = "P049"


def beside_engine(executor: Executor | None) -> bool:
    """Whether the jobs of this executor have the secrets of the engine's environment. The
    engine then finds a missing one by itself. So does an instance that could not be made, whose
    problem is reported elsewhere."""
    return executor is None or bool(getattr(executor, "engine_environment", False))


def declared_secrets(
    line: BoundLine,
    step: StepDef | None,
    contracts: Mapping[str, DriverDef],
    env_maps: Mapping[str, Mapping[str, str]],
) -> list[str]:
    """The secrets that the step of a line and the contracts of its drivers declare, after the
    `env` map of a binding."""
    found = [name[: -len(":secret")] for name in (step.env if step else ()) if _secret(name)]
    for binding in line.drivers.values():
        contract = contracts.get(binding)
        names = env_maps.get(binding, {})
        for declared in contract.env if contract else ():
            if _secret(declared):
                name = declared[: -len(":secret")]
                found.append(names.get(name, name))
    return found


def _secret(declared: str) -> bool:
    return declared.endswith(":secret")


def missing_there(
    needs: Iterable[tuple[BoundLine, Iterable[str]]],
    executors: Mapping[str, Executor],
) -> list[Problem]:
    """Ask each instance once for the secrets of its lines. A problem for each line and each name
    that is not defined there."""
    lines = [(line, list(dict.fromkeys(names))) for line, names in needs]
    problems: list[Problem] = []
    missing: dict[str, Container[str]] = {}
    for instance in dict.fromkeys(line.executor for line, names in lines if names):
        if instance is None or instance not in executors:
            continue
        names = [name for line, own in lines if line.executor == instance for name in own]
        try:
            missing[instance] = set(executors[instance].check_secrets(list(dict.fromkeys(names))))
        except Exception as error:  # a package's own code; a platform that does not answer
            problems.append(
                Problem(
                    NOT_ASKED,
                    f"executor {instance} cannot say which secrets it has: "
                    f"{type(error).__name__}: {error}",
                    hint="Check that its platform can be reached, and its options in skein.toml.",
                )
            )
    for line, own in lines:
        for name in own:
            if name in missing.get(line.executor or "", ()):
                problems.append(
                    Problem(
                        MISSING_THERE,
                        f"secret {name} is not defined where executor {line.executor} runs "
                        "this line",
                        line.line.location,
                        f"Define {name} there, or name its place in "
                        f"[executors.{line.executor}.secrets].",
                    )
                )
    return list(dict.fromkeys(problems))
