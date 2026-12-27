"""A setting of the type `dict[str, Any]` (docs/17 · Declaring settings)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from skein import Settings, setting
from skein.env.settings import resolve
from skein.sdk.settings import settings_defs


class Config(Settings):
    extra: dict[str, Any] = setting({"a": 1}, doc="Sent as given.")


def found(folder: Path, text: str = "", environ: dict[str, str] | None = None) -> Any:
    path = folder / "drivers" / "model.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return resolve(settings_defs(Config), "drivers.model", folder, environ or {})


def test_the_default_the_file_and_the_environment(tmp_path: Path) -> None:
    assert found(tmp_path).values == {"extra": {"a": 1}}
    yaml = "extra: {top_k: 5, stop: [x, null], deep: {flag: true}}\n"
    assert found(tmp_path, yaml).values == {
        "extra": {"top_k": 5, "stop": ["x", None], "deep": {"flag": True}}
    }
    environ = {"SKEIN_DRIVERS__MODEL__EXTRA": '{"b": [1, 2.5]}'}
    assert found(tmp_path, "", environ).values == {"extra": {"b": [1, 2.5]}}


@pytest.mark.parametrize(
    "text",
    ["extra: [1]\n", "extra: {1: a}\n", "extra: {deep: {on: 1}}\n", "extra: {day: 2026-01-01}\n"],
)
def test_a_value_that_is_no_json_object(tmp_path: Path, text: str) -> None:
    [problem] = found(tmp_path, text).problems
    assert "is not a dict" in problem.message


def test_the_type_name() -> None:
    [item] = settings_defs(Config)
    assert (item.type, item.default) == ("dict", {"a": 1})
