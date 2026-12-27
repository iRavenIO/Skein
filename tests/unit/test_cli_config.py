"""T12.7: `skein config`, and the settings in `skein list drivers`."""

import json
from pathlib import Path

import pytest

from skein.cli import main
from tests.support.drivers import (  # noqa: F401
    SECRET,
    clean_environment,
    set_environment,
    settings_project,
    write_settings,
)


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = settings_project(tmp_path)
    monkeypatch.chdir(root)
    set_environment(monkeypatch)
    return root


def lines(capsys: pytest.CaptureFixture[str]) -> dict[str, str]:
    out = capsys.readouterr().out
    return {
        line.split(" = ")[0]: line.split(" = ", 1)[1] for line in out.splitlines() if " = " in line
    }


def test_one_binding_shows_each_setting_and_where_it_came_from(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    write_settings(project, "notes", "timeout_s: 12\n")
    assert main(["config", "notes"]) == 0
    shown = lines(capsys)
    assert shown["drivers.notes.url"] == "https://env.example (env)"
    assert shown["drivers.notes.timeout_s"] == "12.0 (file)"
    assert shown["drivers.notes.retry.max"] == "3 (default)"
    assert shown["drivers.notes.token"] == "*** (env)"


def test_a_secret_value_is_never_printed(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config"]) == 0
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err


def test_no_address_shows_every_binding_and_the_log_service(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["config"]) == 0
    shown = lines(capsys)
    assert "drivers.notes.url" in shown and shown["services.log.dir"] == "logs (default)"
    assert shown["services.log.sink"] == "jsonl (default)"


def test_the_log_service_by_its_address(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    write_settings(project, "log", "level: debug\n", "services")
    assert main(["config", "services.log"]) == 0
    shown = lines(capsys)
    assert set(shown) == {f"services.log.{n}" for n in ("dir", "level", "fields", "sink")}
    assert shown["services.log.level"] == "debug (file)"


def test_a_missing_setting_exits_2(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SKEIN_DRIVERS__NOTES__URL")
    assert main(["config", "notes"]) == 2
    printed = capsys.readouterr()
    assert "drivers.notes.url = <missing> (missing)" in printed.out
    assert "C003" not in printed.out
    assert "(C003)" in printed.err and "SKEIN_DRIVERS__NOTES__URL" in printed.err


def test_a_secret_from_the_env_file_is_shown_as_stars(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SKEIN_DRIVERS__NOTES__TOKEN")
    (project / "extra.env").write_text("SKEIN_DRIVERS__NOTES__TOKEN=from-the-file-9\n")
    assert main(["config", "notes", "--env", "extra.env"]) == 0
    out = capsys.readouterr().out
    assert "drivers.notes.token = *** (env)" in out and "from-the-file-9" not in out


def test_json_shape(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config", "notes", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"settings", "problems"} and data["problems"] == []
    token = next(s for s in data["settings"] if s["address"] == "drivers.notes.token")
    assert token == {
        "address": "drivers.notes.token",
        "type": "str",
        "value": "***",
        "source": "env",
        "secret": True,
        "doc": "The access token.",
    }
    retry = next(s for s in data["settings"] if s["address"] == "drivers.notes.retry.max")
    assert (retry["value"], retry["source"], retry["type"]) == (3, "default", "int")


def test_json_lists_the_problems(
    project: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("SKEIN_DRIVERS__NOTES__URL")
    assert main(["config", "notes", "--json"]) == 2
    [problem] = json.loads(capsys.readouterr().out)["problems"]
    assert problem["code"] == "C003" and "SKEIN_DRIVERS__NOTES__URL" in problem["hint"]


def test_an_unknown_name_exits_2(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config", "nothing"]) == 2
    err = capsys.readouterr().err
    assert "nothing" in err and "notes" in err and "services.log" in err


def test_list_drivers_shows_the_settings_of_each_implementation(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["list", "drivers"]) == 0
    out = capsys.readouterr().out
    assert "  url: str, required: Where the notes live." in out
    assert "  token: str, required, secret: The access token." in out
    assert "  timeout_s: float, default 30.0: Seconds before a request gives up." in out
    assert "  retry.max: int, default 3: Attempts." in out


def test_list_drivers_json_has_the_settings(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["list", "drivers", "--json"]) == 0
    entry = next(e for e in json.loads(capsys.readouterr().out) if e["name"] == "notes")
    names = [s["name"] for s in entry["settings"]]
    assert names == [
        "url",
        "token",
        "timeout_s",
        "retry",
        "call_retries",
        "call_retry_max_wait_s",
        "max_concurrent",
        "capture",
    ]
