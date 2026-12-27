"""`{last.started}`, `{last.finished}` and `{last.run}`: the last run of a flow that passed
(docs/09 · The last run)."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from skein.api.fetching import flow_of, run_states
from skein.api.naming import now_at
from skein.api.project import Project
from skein.language.keywords import parse_duration
from skein.model.binding import Binding, Literal, Reference, Template
from skein.model.plan import BoundLine, Plan
from skein.model.serialize import to_json
from skein.registry.secrets import config_value
from skein.sdk.triggers import EVERY_ID
from skein.sdk.values import secrets_in

A_DAY = timedelta(hours=24)


def asks(built: Plan) -> bool:
    """Whether a line of the plan reads one of these values; a doc string has it as text."""
    text = json.dumps(to_json(built), ensure_ascii=False)
    return '"namespace": "last"' in text or "{last." in text


def last_facts(sk: Project, path: Path, built: Plan, started: str) -> dict[str, str]:
    """The facts for a run that starts at `started`. A flow that never passed gives the time that
    its schedule has between two starts, else 24 hours, before this one."""
    wanted = now_at(path).resolve()
    passed = [
        data
        for _, data in run_states(sk)
        if data.get("status") == "passed"
        and not data.get("dry_run")
        and data.get("feature")
        and now_at(flow_of(sk, data)).resolve() == wanted
    ]
    if passed:
        found = max(passed, key=lambda data: str(data["started"]))
        return {
            "started": str(found["started"]),
            "finished": str(found["finished"]),
            "run": str(found["id"]),
        }
    since = datetime.fromisoformat(started) - (_interval(built, sk.config.config) or A_DAY)
    return {"started": since.isoformat(), "finished": since.isoformat(), "run": ""}


def _interval(built: Plan, config: Mapping[str, Any]) -> timedelta | None:
    if built.start is None or built.start.step_id != EVERY_ID:
        return None
    seconds = start_params(built.start, config).get("interval")
    return None if seconds is None else timedelta(seconds=seconds)


def start_params(start: BoundLine, config: Mapping[str, Any]) -> dict[str, Any]:
    """The parameters of a `START` line that are known without a run: what the line says, and
    what it takes from the configuration. The rest is left out, and so is a secret."""
    found: dict[str, Any] = {}
    for name, binding in start.params.items():
        value = _known(binding, config)
        if (
            start.step_id == EVERY_ID
            and isinstance(value, str)
            and (duration := parse_duration(value)) is not None
        ):
            value = duration.total_seconds()
        if value is not None:
            found[name] = value
    return found


def _known(binding: Binding, config: Mapping[str, Any]) -> Any:
    if isinstance(binding, Literal):
        return binding.value
    if isinstance(binding, Template):
        parts = [part if isinstance(part, str) else _known(part, config) for part in binding.parts]
        return None if None in parts else "".join(str(part) for part in parts)
    if isinstance(binding, Reference) and binding.namespace == "config":
        value = config_value(config, binding)
        return None if secrets_in(value) else value
    return None
