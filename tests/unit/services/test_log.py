"""T12.6: the settings of the log service, resolved at services.log."""

from pathlib import Path

import pytest

from skein.services.log import LogSettings, resolve_log, sink_class
from skein.storage.runlog import JsonlSink


def resolve(tmp_path: Path, yaml: str | None = None, environ: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
    config = tmp_path / "config"
    if yaml is not None:
        (config / "services").mkdir(parents=True)
        (config / "services/log.yaml").write_text(yaml)
    return resolve_log(tmp_path, config, environ or {})


def test_the_defaults(tmp_path: Path) -> None:
    settings, resolved = resolve(tmp_path)
    assert isinstance(settings, LogSettings)
    assert (settings.dir, settings.level, settings.fields, settings.sink) == (
        "logs",
        "info",
        {},
        "jsonl",
    )
    assert not resolved.problems


def test_the_file_and_the_environment(tmp_path: Path) -> None:
    settings, _ = resolve(
        tmp_path,
        "dir: out\n",
        {"SKEIN_SERVICES__LOG__LEVEL": "debug", "SKEIN_SERVICES__LOG__DIR": "x"},
    )
    assert (settings.dir, settings.level) == ("out", "debug")  # the file wins


def test_fields_from_the_environment_are_a_json_object(tmp_path: Path) -> None:
    settings, _ = resolve(tmp_path, None, {"SKEIN_SERVICES__LOG__FIELDS": '{"team": "a"}'})
    assert settings.fields == {"team": "a"}


def test_a_bad_level_is_c005(tmp_path: Path) -> None:
    _, resolved = resolve(tmp_path, "level: loud\n")
    assert [p.code for p in resolved.problems] == ["C005"]
    assert "services/log.yaml" in str(resolved.problems[0].location)


def test_an_unknown_key_is_c006(tmp_path: Path) -> None:
    _, resolved = resolve(tmp_path, "colour: red\n")
    assert [p.code for p in resolved.problems] == ["C006"]


def test_sink_names(tmp_path: Path) -> None:
    assert sink_class("jsonl", tmp_path) is JsonlSink
    (tmp_path / "good_sink.py").write_text(
        "class Good:\n    def write(self, record): ...\n    def close(self): ...\n"
    )
    (tmp_path / "bad_sink.py").write_text("class Bad:\n    def write(self, record): ...\n")
    assert sink_class("good_sink:Good", tmp_path).__name__ == "Good"
    for spec, text in [
        ("nothing", "module:Class"),
        ("missing_mod:X", "cannot be loaded"),
        ("bad_sink:Bad", "no close()"),
        ("good_sink:other", "cannot be loaded"),
    ]:
        with pytest.raises(ValueError, match=text):
            sink_class(spec, tmp_path)


def test_a_bad_sink_is_c005(tmp_path: Path) -> None:
    _, resolved = resolve(tmp_path, "sink: nothing\n")
    assert [p.code for p in resolved.problems] == ["C005"]
