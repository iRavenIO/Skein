"""Settings, setting() and settings_defs (T12.1)."""

import dataclasses
from typing import Any

import pytest

from skein import Driver, Settings, capability, setting
from skein.model.settings import SettingDef, leaves
from skein.sdk.settings import settings_defs


class Retry(Settings):
    max: int = setting(3, doc="Attempts.")
    delay_s: float = setting(1.0, doc="Seconds between attempts.")


class Full(Settings):
    api_key: str = setting(secret=True, doc="The key.")
    model: str = setting(doc="The model name.")
    base_url: str = setting("", doc="Another endpoint.")
    timeout_s: float = setting(60.0)
    count: int = setting(2)
    verbose: bool = setting(False)
    labels: list[str] = setting(["a", "b"])
    headers: dict[str, str] = setting({})
    temperature: float | None = setting(None)
    region: str | None = setting()
    retry: Retry = setting(doc="Retries.")
    plain: int = 7


def by_name(defs: tuple[SettingDef, ...]) -> dict[str, SettingDef]:
    return {d.name: d for d in defs}


def test_each_allowed_type() -> None:
    defs = by_name(settings_defs(Full))
    assert {name: d.type for name, d in defs.items()} == {
        "api_key": "str",
        "model": "str",
        "base_url": "str",
        "timeout_s": "float",
        "count": "int",
        "verbose": "bool",
        "labels": "list[str]",
        "headers": "dict[str, str]",
        "temperature": "float | None",
        "region": "str | None",
        "retry": "group",
        "plain": "int",
    }


def test_required_optional_and_defaults() -> None:
    defs = by_name(settings_defs(Full))
    assert defs["model"].required and defs["model"].default is None
    assert not defs["base_url"].required and defs["base_url"].default == ""
    assert not defs["temperature"].required and defs["temperature"].default is None
    assert defs["temperature"].optional and defs["temperature"].base_type == "float"
    assert defs["region"].required and defs["region"].optional
    assert defs["labels"].default == ["a", "b"] and defs["plain"].default == 7
    assert defs["model"].doc == "The model name."


def test_secret() -> None:
    key = by_name(settings_defs(Full))["api_key"]
    assert key.secret and key.required and key.default is None


def test_a_group() -> None:
    retry = by_name(settings_defs(Full))["retry"]
    assert retry.type == "group" and not retry.required and retry.doc == "Retries."
    assert [(c.name, c.default) for c in retry.children] == [("max", 3), ("delay_s", 1.0)]
    paths = [path for path, _ in leaves(settings_defs(Full))]
    assert ("retry", "max") in paths and ("retry",) not in paths


def test_a_group_with_a_required_field_is_required() -> None:
    class Auth(Settings):
        user: str = setting()

    class Outer(Settings):
        auth: Auth

    assert settings_defs(Outer)[0].required


def test_settings_are_frozen_keyword_only_dataclasses() -> None:
    build: Any = Retry  # mypy does not read positional defaults of setting()
    retry = build(max=5)
    assert dataclasses.is_dataclass(Retry)
    assert retry.delay_s == 1.0
    with pytest.raises(dataclasses.FrozenInstanceError):
        retry.max = 2
    with pytest.raises(TypeError):
        build(5)


def test_a_list_default_is_a_copy() -> None:
    build: Any = Full
    first = build(api_key="k", model="m", region=None, retry=Retry)
    second = build(api_key="k", model="m", region=None, retry=Retry)
    first.labels.append("c")
    assert second.labels == ["a", "b"]
    empty = setting([])
    assert empty.default_factory() == [] and empty.default_factory() is not empty.default_factory()


def test_inheritance_keeps_order_parent_first() -> None:
    class Base(Settings):
        url: str = setting("https://x")
        timeout_s: float = setting(5.0)

    class More(Base):
        token: str = setting(secret=True)
        timeout_s: float = setting(30.0)

    defs = settings_defs(More)
    assert [d.name for d in defs] == ["url", "timeout_s", "token"]
    assert by_name(defs)["timeout_s"].default == 30.0


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("x: tuple[str, ...] = setting(())", "Bad.x: type"),
        ("x: list[int] = setting([])", "Bad.x: type"),
        ("x: str = setting('a', secret=True)", "Bad.x: a secret cannot have a default"),
        ("x: str | None = setting('a', secret=True)", "Bad.x: a secret cannot have a default"),
        ("x: str | None = setting('', secret=True)", "Bad.x: a secret cannot have a default"),
        ("x: str = setting(None, secret=True)", "Bad.x: a secret cannot have a default"),
        ("x: list[str] = setting([], secret=True)", "Bad.x: a secret cannot have a default"),
        ("x: list[str] = []", "Bad.x: a list or dict default"),
        ("x: dict[str, str] = {}", "Bad.x: a list or dict default"),
        ("x: Retry = setting(Retry())", "Bad.x: a group"),
    ],
)
def test_bad_fields_raise_when_the_class_is_defined(body: str, message: str) -> None:
    source = f"class Bad(Settings):\n    {body}\n"
    with pytest.raises(TypeError, match=message):
        exec(source, {"Settings": Settings, "setting": setting, "Retry": Retry})


def test_a_secret_may_be_absent() -> None:
    class Open(Settings):
        token: str | None = setting(None, secret=True, doc="A token, if there is one.")

    [found] = settings_defs(Open)
    assert (found.type, found.default, found.required, found.secret) == (
        "str | None",
        None,
        False,
        True,
    )
    build: Any = Open
    assert build().token is None


def test_defs_round_trip_through_json() -> None:
    defs = settings_defs(Full)
    assert tuple(SettingDef.from_json(d.to_json()) for d in defs) == defs
    retry = by_name(defs)["retry"].to_json()
    assert retry["children"][0] == {
        "name": "max",
        "type": "int",
        "default": 3,
        "required": False,
        "secret": False,
        "doc": "Attempts.",
        "children": [],
        "variables": False,
    }


def test_a_setting_that_names_variables() -> None:
    class Shell(Settings):
        env: list[str] = setting(["PATH"], variables=True, doc="What a command gets.")
        more: list[str] | None = setting(None, variables=True, doc="More.")
        allow: list[str] = setting([], doc="Commands.")

    assert [d.variables for d in settings_defs(Shell)] == [True, True, False]


@pytest.mark.parametrize(
    "body",
    [
        "x: str = setting('a', variables=True)",
        "x: dict[str, str] = setting({}, variables=True)",
        "x: list[str] = setting(secret=True, variables=True)",
    ],
)
def test_only_a_list_of_text_names_variables(body: str) -> None:
    source = f"class Bad(Settings):\n    {body}\n"
    with pytest.raises(TypeError, match="Bad.x: variables=True is for a list"):
        exec(source, {"Settings": Settings, "setting": setting})


class Contract(Driver):
    @capability(read_only=True)
    def read(self, key: str) -> str:
        raise NotImplementedError


class Impl(Contract):
    class Config(Settings):
        url: str = setting(doc="Where.")

    def read(self, key: str) -> str:
        return key


class More(Impl):
    class Config(Impl.Config):
        token: str = setting(secret=True, doc="Token.")


def test_driver_settings() -> None:
    assert Contract.settings() == ()
    assert [d.name for d in Impl.settings()] == ["url"]
    assert [d.name for d in More.settings()] == ["url", "token"]
