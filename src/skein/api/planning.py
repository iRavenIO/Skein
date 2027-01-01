"""Plan, check, catalog and describe."""

from __future__ import annotations

import dataclasses
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from skein.api.configuring import Configuring
from skein.api.earlier import resolve_inputs
from skein.api.fetching import flow_of
from skein.api.flow_secrets import flow_secrets
from skein.api.naming import _line_feature, none_found, now_at, renamed_problems
from skein.api.placing import beside_engine_at, placed
from skein.api.results import (
    Description,
    PlanResult,
    ProjectUses,
)
from skein.api.starting import away_of, inputs_to_stage
from skein.api.texts import flow_path, same_file
from skein.api.together import together_problems
from skein.api.tracing import check_tracing, unset_tracing_secrets
from skein.model.binding import binding_text
from skein.model.definitions import StepDef
from skein.model.feature import FEATURE_SUFFIX, Location
from skein.model.plan import Plan, Problem
from skein.model.protocols import Executor
from skein.planner.lock import check_lock, entries_of, write_lock
from skein.planner.plan import plan as plan_flow
from skein.planner.plan import steps_of
from skein.planner.uses import uses as uses_of
from skein.planner.validation import check_step_imports
from skein.registry import Registry
from skein.registry.remote import UNREADABLE, Remote
from skein.registry.schemas import undeclared_schemas
from skein.sdk.loading import shared_step_files
from skein.storage.paths import file_value
from skein.storage.staging import size_of


class Planning(Configuring):
    """What a project says without running anything: plans, checks, the catalog."""

    def plan(self, path: str | Path, inputs: Mapping[str, Any] | None = None) -> PlanResult:
        """The plan and its problems. The settings of every driver it uses are checked; a
        secret without a value is a warning, because a run may never need it; so is a step
        file that imports another one (`R009`), and a step that sends a schema it does not
        declare (`R010`)."""
        return self._checked(self._plan(path, inputs, self.registry))

    def _checked(self, planned: PlanResult) -> PlanResult:
        """The plan with what only `plan` and `check` look at."""
        if planned.plan is None:
            return planned
        chosen = self._executors(None, None)
        found = placed(self, planned.plan, self.registry, chosen)
        config = self.config.config
        staged = inputs_to_stage(
            planned.plan, self.registry, config, planned.inputs, away_of(chosen)
        )
        asked = planned.remote.missing_secrets if planned.remote is not None else []
        missing = [*found.absent, *asked, *unset_tracing_secrets(self)]
        warnings = dict.fromkeys(
            [
                *self._shared_step_files(),
                *undeclared_schemas(self.steps_of(planned.plan).values()),
                *missing,
            ]
        )
        problems = [*planned.problems, *found.problems]
        return dataclasses.replace(
            planned,
            problems=tuple(p for p in problems if p not in missing),
            warnings=tuple(warnings),
            staged={
                str(file_value(str(path), Path(self.root))["$file"]): size_of(path)
                for path in staged
            },
        )

    def _shared_step_files(self) -> list[Problem]:
        root = Path(self.root)
        entries = [root / entry for entry in self.config.step_sources]
        return shared_step_files([folder for folder in entries if folder.is_dir()], root)

    def _plan(
        self,
        path: str | Path,
        inputs: Mapping[str, Any] | None,
        registry: Registry,
        dry_run: bool = False,
        sample: int | None = None,
        recorded: str | None = None,
        executors: Mapping[str, Executor] | None = None,
        on: str | None = None,
        text: str | bytes | None = None,
    ) -> PlanResult:
        """`on`: the instance on which the engine runs, when it is a job; the lines that ask for
        nothing run beside it."""
        feature = Path(path)
        if not feature.is_absolute():
            feature = Path(self.root) / feature
        remote = Remote(registry, self.environment, self.settings)
        earlier = resolve_inputs(self, self.input_values(inputs))
        built, problems = plan_flow(
            feature,
            registry,
            earlier.inputs,
            self.environment,
            registry.config,
            self.root,
            dry_run,
            self.settings,
            sample,
            remote,
            recorded,
            executors,
            text,
        )
        if on is None and self.inside is not None:
            on = self.inside.on
        if built is not None and on is not None:
            built = beside_engine_at(built, on)
        return PlanResult(
            feature,
            built,
            tuple(self.problems + earlier.problems + problems),
            inputs=earlier.inputs,
            inputs_resolved=earlier.resolved,
            remote=remote,
        )

    def _plan_again(
        self,
        records: list[dict[str, Any]],
        data: dict[str, Any],
        registry: Registry,
        same: bool = True,
        executors: Mapping[str, Executor] | None = None,
        on: str | None = None,
    ) -> PlanResult:
        """The plan of a run that goes on (resume; rerun, which is not the `same` run). An
        input file may be gone by now: the run can have its own copy, so only a step that
        needs the file reports it."""
        before = flow_of(self, data)
        now = now_at(before)
        planned = self._plan(
            now,
            records[0].get("inputs", {}) if records else {},
            registry,
            bool(data.get("dry_run")),
            data.get("sample"),
            data["feature"] if same and now != Path(self.root) / data["feature"] else None,
            executors,
            on,
        )
        problems = renamed_problems(planned.problems, before, now)
        problems = tuple(p for p in problems if p.code != UNREADABLE)
        return dataclasses.replace(planned, problems=problems)

    def flows(self, folder: str | Path | None = None) -> list[Path]:
        where = Path(folder) if folder else Path(self.root) / self.config.flows
        if not where.is_absolute():
            where = Path(self.root) / where
        if where.is_file():
            return [where]
        return sorted(where.rglob(f"*{FEATURE_SUFFIX}"))

    def check(
        self,
        folder: str | Path | None = None,
        strict: bool = False,
        *,
        text: tuple[str | Path, str | bytes] | None = None,
    ) -> list[Problem]:
        """The problems of every flow in the folder (`skein check`). `text` is a flow of the
        project and what it holds instead of its file, which need not exist; it is checked
        even when the folder does not have it. Raises `ValueError` for a path that cannot be
        a flow of the project."""
        return self.check_all(folder, strict, text=text)[0]

    def check_all(
        self,
        folder: str | Path | None = None,
        strict: bool = False,
        *,
        text: tuple[str | Path, str | bytes] | None = None,
    ) -> tuple[list[Problem], list[Problem]]:
        """The problems of `check`, and its warnings, each once: a secret without a
        value, a step file that imports another (`R009`), an undeclared
        schema (`R010`)."""
        problems, warnings = self.problems, dict[Problem, None]()
        features = self.flows(folder)
        given: Path | None = None
        if text is not None:
            path = flow_path(self.root, text[0])
            given = next((f for f in features if same_file(f, path)), path)
            features = sorted({*features, given})
        if not features:
            where = Path(self.root) / (folder or self.config.flows)
            problems.append(none_found(where))
        built: list[Plan] = []
        for feature in features:
            if text is not None and feature == given:
                result = self._checked(self._plan(feature, None, self.registry, text=text[1]))
            else:
                result = self.plan(feature)
            # Checking a flow lists required run inputs but does not require run values.
            problems += [p for p in result.problems if p.code != "P012" and p not in self.problems]
            warnings.update(dict.fromkeys(result.warnings))
            if result.plan is not None:
                built.append(result.plan)
                try:
                    problems += check_lock(
                        self.root,
                        self.feature_key(feature),
                        result.lines,
                        self.steps_of(result.plan),
                    )
                except (OSError, ValueError) as error:
                    problems.append(
                        Problem(
                            "P023",
                            f"cannot read skein.lock: {error}",
                            Location(str(Path(self.root) / "skein.lock"), 1),
                            "Correct skein.lock or regenerate it.",
                        )
                    )
        problems += together_problems(self, built)
        wrong, unchecked = check_tracing(self)
        problems += wrong
        warnings.update(dict.fromkeys(unchecked))
        if strict:
            problems += check_step_imports(self.source_files())
        return problems, list(warnings)

    def uses(self, folder: str | Path | None = None) -> ProjectUses:
        """What the flows of the project use: drivers, secrets, hosts, settings and contracts
        (`skein uses`). Nothing runs. The same project gives the same document everywhere: no
        value of a setting or a secret is in it. A flow that cannot be read is a problem, and
        then there is no document, so nothing is left out in silence."""
        problems = list(self.problems)
        features = self.flows(folder)
        if not features:
            problems.append(none_found(Path(self.root) / (folder or self.config.flows)))
        plans: dict[str, Plan] = {}
        secrets: set[str] = set()
        for feature in features:
            result = self._plan(feature, None, self.registry)
            if result.plan is None:
                problems += [p for p in result.problems if p not in problems]
                continue
            plans[Path(self.feature_key(feature)).as_posix()] = result.plan
            secrets.update(flow_secrets(self, result.plan, result.remote))
        if problems:
            return ProjectUses(None, tuple(problems))
        project = self.project_settings.defs if self.project_settings is not None else ()
        document = uses_of(plans, self.registry, project)
        document["secrets"] = sorted({*document["secrets"], *secrets})
        return ProjectUses(document)

    def source_files(self) -> Sequence[Path]:
        return sorted(
            {Path(step.source_file) for step in self.registry.sources.all() if step.source_file}
        )

    def catalog(self) -> list[dict[str, Any]]:
        return self.registry.catalog()

    def describe(self, text: str) -> Description:
        """One step by its name or id, or the step a flow line matches and how each
        parameter of that line is bound."""
        entries = self.catalog()
        found = next((e for e in entries if text in (e["name"], e["id"])), None)
        if found is not None:
            return Description(self._with_details(found))
        with tempfile.TemporaryDirectory(prefix="skein-describe-") as folder:
            result = self.plan(_line_feature(text, Path(folder)))
            bound = result.lines[0] if result.lines else None
            if bound is None or bound.step_id is None:
                # The one-line flow is gone after this call; its location means nothing.
                problems = tuple(
                    dataclasses.replace(p, location=None)
                    for p in result.problems
                    if p not in self.problems
                )
                return Description(None, problems=problems or (_no_step(text),))
        entry = next(e for e in entries if e["id"] == bound.step_id)
        bindings = {name: binding_text(value) for name, value in bound.params.items()}
        return Description(self._with_details(entry), bindings)

    def _with_details(self, entry: dict[str, Any]) -> dict[str, Any]:
        """The catalog entry with the rest of the step's docstring."""
        steps = self.registry.sources.all()
        return {**entry, "details": next(s.details for s in steps if s.id == entry["id"])}

    def feature_key(self, path: Path) -> str:
        return str(path.relative_to(self.root)) if path.is_relative_to(self.root) else str(path)

    def lock(self, result: PlanResult) -> Path:
        if result.plan is None or result.problems:
            raise ValueError("cannot lock an invalid plan")
        return write_lock(
            self.root,
            self.feature_key(result.path),
            entries_of(result.lines, self.steps_of(result.plan)),
        )

    def steps_of(self, built: Plan) -> dict[str, StepDef]:
        return steps_of(built, self.registry)


def _no_step(text: str) -> Problem:
    return Problem(
        "P002",
        f"no step is named {text!r} and no step matches it as a line",
        hint="Give a step name from skein list steps, or a line with its keyword.",
    )
