"""Resolving settings: file, then environment, then default (T12.2)."""

from pathlib import Path
from typing import Any

import pytest

from skein.env.config import load_config
from skein.env.settings import env_name, resolve, settings_file
from skein.model.settings import SettingDef


def leaf(name: str, kind: str = "str", default: Any = None, **flags: Any) -> SettingDef:
    required = flags.pop("required", default is None and not kind.endswith("| None"))
    return SettingDef(name, kind, default, required, **flags)


DEFS = (
    leaf("api_key", secret=True, required=True),
    leaf("model"),
    leaf("timeout_s", "float", 60.0),
    leaf("base_url", "str", ""),
    SettingDef(
        "retry",
        "group",
        children=(
            leaf("max", "int", 3),
            SettingDef("backoff", "group", children=(leaf("factor", "float", 2.0),)),
        ),
    ),
)


def write(config: Path, name: str, text: str) -> Path:
    path = config / "drivers" / f"{name}.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def test_env_names() -> None:
    assert env_name("drivers.model.api_key") == "SKEIN_DRIVERS__MODEL__API_KEY"
    assert env_name("drivers.model.retry.max") == "SKEIN_DRIVERS__MODEL__RETRY__MAX"
    assert env_name("services.log.level") == "SKEIN_SERVICES__LOG__LEVEL"
    assert env_name("drivers.gitlab-public.token") == "SKEIN_DRIVERS__GITLAB_PUBLIC__TOKEN"


def test_files_follow_the_address(tmp_path: Path) -> None:
    assert settings_file("drivers.model", tmp_path) == tmp_path / "drivers/model.yaml"
    assert settings_file("services.log", tmp_path) == tmp_path / "services/log.yaml"


def test_the_resolution_chart(tmp_path: Path) -> None:
    write(tmp_path, "model", "model: from-file\nretry:\n  max: 5\n")
    environ = {
        "SKEIN_DRIVERS__MODEL__MODEL": "from-env",  # the file wins
        "SKEIN_DRIVERS__MODEL__API_KEY": "sk-123",  # a secret from the environment
        "SKEIN_DRIVERS__MODEL__TIMEOUT_S": "12.5",  # the environment fills a gap
    }
    result = resolve(DEFS, "drivers.model", tmp_path, environ)
    assert result.problems == ()
    assert result.values == {
        "model": "from-file",
        "timeout_s": 12.5,
        "base_url": "",
        "retry": {"max": 5, "backoff": {"factor": 2.0}},
    }
    assert result.secret_env == {"api_key": "SKEIN_DRIVERS__MODEL__API_KEY"}
    assert result.sources == {
        "api_key": "env",
        "model": "file",
        "timeout_s": "env",
        "base_url": "default",
        "retry.max": "file",
        "retry.backoff.factor": "default",
    }
    assert "sk-123" not in repr(result)


def test_a_missing_setting_is_c003_at_skein_toml(tmp_path: Path) -> None:
    result = resolve(DEFS, "drivers.model", tmp_path, {}, toml="/p/skein.toml")
    codes = {(p.code, p.message) for p in result.problems}
    assert codes == {
        ("C003", "drivers.model.api_key is required and has no value"),
        ("C003", "drivers.model.model is required and has no value"),
    }
    model = next(p for p in result.problems if "model.model" in p.message)
    assert model.location is not None and (model.location.file, model.location.line) == (
        "/p/skein.toml",
        1,
    )
    assert model.hint is not None
    assert str(tmp_path / "drivers/model.yaml") in model.hint
    assert "SKEIN_DRIVERS__MODEL__MODEL" in model.hint
    assert result.sources["model"] == "missing"


def test_an_empty_secret_counts_as_missing(tmp_path: Path) -> None:
    environ = {"SKEIN_DRIVERS__MODEL__API_KEY": "", "SKEIN_DRIVERS__MODEL__MODEL": "m"}
    result = resolve(DEFS, "drivers.model", tmp_path, environ)
    assert [p.code for p in result.problems] == ["C003"]
    assert result.secret_env == {}


def test_a_secret_in_the_file_is_c004_at_its_line(tmp_path: Path) -> None:
    path = write(tmp_path, "model", "model: m\napi_key: sk-in-file\n")
    result = resolve(DEFS, "drivers.model", tmp_path, {})
    (problem,) = result.problems
    assert problem.code == "C004" and problem.location is not None
    assert (problem.location.file, problem.location.line) == (str(path), 2)
    assert "sk-in-file" not in repr(result)


def test_a_bad_value_in_the_file_is_c005_at_its_line(tmp_path: Path) -> None:
    path = write(tmp_path, "model", "model: m\nretry:\n  max: many\n")
    environ = {"SKEIN_DRIVERS__MODEL__API_KEY": "k"}
    (problem,) = resolve(DEFS, "drivers.model", tmp_path, environ).problems
    assert problem.code == "C005" and "drivers.model.retry.max" in problem.message
    assert problem.location is not None and problem.location.file == str(path)
    assert problem.location.line == 3


def test_a_bad_value_in_the_environment_is_c005_at_skein_toml(tmp_path: Path) -> None:
    environ = {
        "SKEIN_DRIVERS__MODEL__API_KEY": "k",
        "SKEIN_DRIVERS__MODEL__MODEL": "m",
        "SKEIN_DRIVERS__MODEL__RETRY__BACKOFF__FACTOR": "fast",
    }
    (problem,) = resolve(DEFS, "drivers.model", tmp_path, environ).problems
    assert problem.code == "C005" and problem.location is not None
    assert (problem.location.file, problem.location.line) == ("skein.toml", 1)
    assert problem.hint is not None
    assert "SKEIN_DRIVERS__MODEL__RETRY__BACKOFF__FACTOR" in problem.hint
    assert "model.yaml" in problem.hint


def test_an_unknown_key_is_c006_at_its_line(tmp_path: Path) -> None:
    path = write(tmp_path, "model", "model: m\nretry:\n  max: 2\n  maxx: 3\nmodle: x\n")
    environ = {"SKEIN_DRIVERS__MODEL__API_KEY": "k"}
    problems = resolve(DEFS, "drivers.model", tmp_path, environ).problems
    assert [(p.code, p.location.line if p.location else 0) for p in problems] == [
        ("C006", 4),
        ("C006", 5),
    ]
    assert all(p.location is not None and p.location.file == str(path) for p in problems)


@pytest.mark.parametrize(
    ("text", "line"),
    [("- a\n- b\n", 1), ("model: [\n", 2), ("42\n", 1)],
)
def test_an_unreadable_file_is_c007(tmp_path: Path, text: str, line: int) -> None:
    write(tmp_path, "model", text)
    environ = {"SKEIN_DRIVERS__MODEL__API_KEY": "k", "SKEIN_DRIVERS__MODEL__MODEL": "m"}
    (problem,) = resolve(DEFS, "drivers.model", tmp_path, environ).problems
    assert problem.code == "C007" and problem.location is not None
    assert problem.location.line == line


def test_a_missing_or_empty_file_is_empty(tmp_path: Path) -> None:
    environ = {"SKEIN_DRIVERS__MODEL__API_KEY": "k", "SKEIN_DRIVERS__MODEL__MODEL": "m"}
    assert resolve(DEFS, "drivers.model", tmp_path, environ).problems == ()
    write(tmp_path, "model", "# nothing yet\n")
    assert resolve(DEFS, "drivers.model", tmp_path, environ).problems == ()


TYPED = (
    leaf("s"),
    leaf("i", "int"),
    leaf("f", "float"),
    leaf("b", "bool"),
    leaf("l", "list[str]"),
    leaf("d", "dict[str, str]"),
    leaf("n", "int | None", required=False),
)


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        ("s", "text", "text"),
        ("s", "", ""),
        ("i", "42", 42),
        ("i", "-7", -7),
        ("f", "1.5", 1.5),
        ("f", "3", 3.0),
        ("b", "TRUE", True),
        ("b", "yes", True),
        ("b", "1", True),
        ("b", "False", False),
        ("b", "no", False),
        ("b", "0", False),
        ("l", '["a", "b,c"]', ["a", "b,c"]),
        ("l", "a, b ,c", ["a", "b", "c"]),
        ("l", "", []),
        ("d", '{"team": "platform"}', {"team": "platform"}),
        ("n", "", None),
        ("n", "5", 5),
    ],
)
def test_env_conversion(tmp_path: Path, name: str, text: str, value: Any) -> None:
    defs = tuple(d for d in TYPED if d.name == name)
    result = resolve(defs, "drivers.x", tmp_path, {f"SKEIN_DRIVERS__X__{name.upper()}": text})
    assert result.problems == ()
    assert result.values == {name: value}


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("i", "4.5"),
        ("i", ""),
        ("f", "nan"),
        ("f", "x"),
        ("b", "maybe"),
        ("l", "[1]"),
        ("d", "a=b"),
        ("d", '{"a": 1}'),
    ],
)
def test_bad_env_values(tmp_path: Path, name: str, text: str) -> None:
    defs = tuple(d for d in TYPED if d.name == name)
    result = resolve(defs, "drivers.x", tmp_path, {f"SKEIN_DRIVERS__X__{name.upper()}": text})
    assert [p.code for p in result.problems] == ["C005"]


def test_yaml_types_are_checked(tmp_path: Path) -> None:
    write(tmp_path, "x", "s: s\ni: 1\nf: 2\nb: true\nl: [a]\nd: {k: v}\nn: null\n")
    result = resolve(TYPED, "drivers.x", tmp_path, {})
    assert result.problems == ()
    assert result.values == {
        "s": "s",
        "i": 1,
        "f": 2.0,
        "b": True,
        "l": ["a"],
        "d": {"k": "v"},
        "n": None,
    }
    write(tmp_path, "x", "s: 1\ni: true\nf: x\nb: 1\nl: a\nd: [a]\nn: 1.5\n")
    assert [p.code for p in resolve(TYPED, "drivers.x", tmp_path, {}).problems] == ["C005"] * 7


def test_a_dash_in_a_binding_name(tmp_path: Path) -> None:
    (tmp_path / "drivers").mkdir()
    (tmp_path / "drivers/gitlab-public.yaml").write_text("url: https://g\n")
    defs = (leaf("url"), leaf("token", secret=True, required=True))
    environ = {"SKEIN_DRIVERS__GITLAB_PUBLIC__TOKEN": "t"}
    result = resolve(defs, "drivers.gitlab-public", tmp_path, environ)
    assert result.problems == ()
    assert result.values == {"url": "https://g"}
    assert result.secret_env == {"token": "SKEIN_DRIVERS__GITLAB_PUBLIC__TOKEN"}


def test_overrides_beat_the_file(tmp_path: Path) -> None:
    write(tmp_path, "model", "model: from-file\n")
    environ = {"SKEIN_DRIVERS__MODEL__API_KEY": "k"}
    overrides = {"drivers.model.model": "test", "drivers.model.retry.max": 9, "drivers.x.y": 1}
    result = resolve(DEFS, "drivers.model", tmp_path, environ, overrides)
    assert result.problems == ()
    assert result.values["model"] == "test" and result.values["retry"]["max"] == 9
    assert result.sources["model"] == "file"


def test_an_override_of_a_secret_is_c004(tmp_path: Path) -> None:
    overrides = {"drivers.model.api_key": "k", "drivers.model.model": "m"}
    result = resolve(DEFS, "drivers.model", tmp_path, {}, overrides)
    assert [p.code for p in result.problems] == ["C004"]


def test_the_config_folder_setting(tmp_path: Path) -> None:
    (tmp_path / "skein.toml").write_text('[skein]\nconfig = "settings/"\n')
    assert load_config(tmp_path).config_dir == "settings/"
    (tmp_path / "skein.toml").write_text("")
    assert load_config(tmp_path).config_dir == "config/"
