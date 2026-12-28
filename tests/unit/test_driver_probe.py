"""`skein config <binding> --probe` (docs/17 · Probe)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from skein import Settings, capability, setting
from skein.cli import main
from skein.sdk.driver import Driver, ProbeRow

SECRET = "tkn-pr0be-9f2a"
MADE = "tkn-m4de-77c1"


class Place(Driver):
    @capability(read_only=True)
    def where(self) -> str:
        """The address in use."""
        raise NotImplementedError


class PlaceImpl(Place):
    class Config(Settings):
        token: str = setting(secret=True)
        url: str = setting("https://default.example")
        size: int = setting(1)

    config: Config

    def where(self) -> str:
        return self.config.url

    def probe(self) -> list[ProbeRow]:
        if self.config.size == 50:
            print(f"GET {self.config.token}")
            assert self.log is not None
            self.log.bind(try_=1).info("asked with %s", self.config.token, url="here")
            return [ProbeRow(f"key {self.config.token}", True, 0.1, f"bad {self.config.token}")]
        if self.config.size == 51:  # a token that the driver makes itself
            self.secret(MADE)
            print(f"got {MADE}")
            return [ProbeRow("made", True, 0.1, detail=f"sent {MADE}")]
        if self.config.size == 99:
            raise RuntimeError(f"broken with {self.config.token}")
        return [
            ProbeRow("fast", self.config.size > 1, 0.25, detail=self.config.url),
            ProbeRow("slow", False, 1.5, "auth", f"refused {self.config.token}"),
        ]


class NamedImpl(PlaceImpl):
    class Config(PlaceImpl.Config):
        given: list[str] = setting([], variables=True)

    def probe(self) -> list[ProbeRow]:
        said = "." * 8 + os.environ["PLACE_PASS"] + " and more"
        return [ProbeRow("cut", True, 0.1, detail=self.excerpt(said, 10))]


class Keyed(Driver):
    env = ["PLACE_KEY:secret"]

    @capability(read_only=True)
    def where(self) -> str:
        """The address in use."""
        raise NotImplementedError


class KeyedImpl(Keyed):
    def where(self) -> str:
        return "here"

    def probe(self) -> list[ProbeRow]:
        key = os.environ.get("PLACE_KEY") or os.environ["OTHER_KEY"]
        if os.environ.get("PLACE_FAILS"):
            raise RuntimeError(f"broken with {key}")
        print(f"got {key}")
        assert self.log is not None
        self.log.info("asked with %s", key)
        return [
            ProbeRow(f"name {key}", True, 0.1, f"kind {key}", f"whole {key}"),
            ProbeRow("json", True, 0.1, detail=json.dumps({"sent": key})),
            ProbeRow("cut", True, 0.1, detail=self.excerpt("." * 8 + key + " and more", 10)),
        ]


class PlainImpl(Place):
    def where(self) -> str:
        return "here"


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "skein.toml").write_text(
        "[skein]\n"
        f'[drivers.place]\nuse = "{__name__}:PlaceImpl"\n'
        '[drivers.other]\nextends = "place"\n'
        f'[drivers.named]\nuse = "{__name__}:NamedImpl"\n'
        f'[drivers.plain]\nuse = "{__name__}:PlainImpl"\n'
        f'[drivers.keyed]\nuse = "{__name__}:KeyedImpl"\n'
        f'[drivers.moved]\nuse = "{__name__}:KeyedImpl"\n'
        'env = { PLACE_KEY = "OTHER_KEY" }\n'
    )
    (tmp_path / "flows").mkdir()
    monkeypatch.setenv("SKEIN_DRIVERS__PLACE__TOKEN", SECRET)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def settings(root: Path, text: str) -> None:
    folder = root / "config" / "drivers"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "place.yaml").write_text(text)


@pytest.mark.parametrize("address", ["place", "drivers.place", "other"])
def test_probe_prints_a_table_and_never_the_key(
    project: Path, capsys: pytest.CaptureFixture[str], address: str
) -> None:
    settings(project, "size: 7\n")
    assert main(["config", address, "--probe"]) == 0
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err
    lines = captured.out.splitlines()
    assert lines[0].split() == ["MODE", "WORKS", "SECONDS", "ERROR", "DETAIL"]
    assert lines[1].split() == ["fast", "yes", "0.25", "-", "https://default.example"]
    assert lines[2].split() == ["slow", "no", "1.50", "auth", "refused", "***"]


def test_probe_fails_when_no_way_works(project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config", "place", "--probe", "--json"]) == 1
    text = capsys.readouterr().out
    assert SECRET not in text
    assert [row["works"] for row in json.loads(text)["probe"]] == [False, False]


@pytest.mark.parametrize(
    ("arguments", "text", "message"),
    [
        (["config", "--probe"], "", "name one driver binding"),
        (["config", "plain", "--probe"], "", "PlainImpl has no probe"),
        (["config", "nowhere", "--probe"], "", "no driver binding"),
        (["config", "place", "--probe"], "size: many\n", "size"),
        (["config", "place", "--probe"], "size: 99\n", "broken with ***"),
    ],
)
def test_why_a_probe_cannot_run(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    arguments: list[str],
    text: str,
    message: str,
) -> None:
    settings(project, text)
    assert main(arguments) == 2
    captured = capsys.readouterr()
    assert message in captured.err and SECRET not in captured.err


@pytest.mark.parametrize("options", [[], ["--json"]])
def test_nothing_that_a_probe_gives_or_prints_has_the_key(
    project: Path, capsys: pytest.CaptureFixture[str], options: list[str]
) -> None:
    settings(project, "size: 50\n")
    assert main(["config", "place", "--probe", *options]) == 0
    captured = capsys.readouterr()
    assert SECRET not in captured.out + captured.err
    assert "key ***" in captured.out and "bad ***" in captured.out
    assert captured.err.splitlines() == ["GET ***", "info: asked with *** try_=1 url=here"]
    if options:
        assert json.loads(captured.out)["probe"][0]["works"] is True


def test_a_token_the_driver_made_is_masked(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    settings(project, "size: 51\n")
    assert main(["config", "place", "--probe"]) == 0
    out, err = capsys.readouterr()
    assert MADE not in out + err and "sent ***" in out and "got ***" in err


def test_an_excerpt_in_a_probe_knows_the_secret_variables(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = project / "config" / "drivers"
    folder.mkdir(parents=True)
    (folder / "named.yaml").write_text("given: ['PLACE_PASS:secret']\n")
    monkeypatch.setenv("SKEIN_DRIVERS__NAMED__TOKEN", SECRET)
    monkeypatch.setenv("PLACE_PASS", "pass-of-the-place-31d8")
    assert main(["config", "named", "--probe", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["probe"][0]["detail"] == "..........."


# Has characters that JSON escapes.
KEYED = 'made-up "key" \\ 77'


@pytest.mark.parametrize(
    ("address", "variables"),
    [
        ("keyed", ["PLACE_KEY"]),
        ("moved", ["PLACE_KEY"]),  # the name that the contract declares
        ("moved", ["OTHER_KEY"]),  # the name that `env` of the binding gives
    ],
)
@pytest.mark.parametrize("options", [[], ["--json"]])
def test_a_probe_knows_the_secret_variables_of_the_contract(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    address: str,
    variables: list[str],
    options: list[str],
) -> None:
    for variable in variables:
        monkeypatch.setenv(variable, KEYED)
    assert main(["config", address, "--probe", *options]) == 0
    out, err = capsys.readouterr()
    assert "made-up" not in out + err
    assert err.splitlines() == ["got ***", "info: asked with ***"]
    if options:
        rows = json.loads(out)["probe"]
        assert [rows[0][part] for part in ("name", "error_kind", "detail")] == [
            "name ***",
            "kind ***",
            "whole ***",
        ]
        assert json.loads(rows[1]["detail"]) == {"sent": "***"}
        assert rows[2]["detail"] == "..........."
    else:
        assert "whole ***" in out and '{"sent": "***"}' in out


def test_the_error_of_a_probe_has_no_secret_variable_of_the_contract(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PLACE_KEY", KEYED)
    monkeypatch.setenv("PLACE_FAILS", "yes")
    assert main(["config", "keyed", "--probe"]) == 2
    err = capsys.readouterr().err
    assert "broken with ***" in err and "made-up" not in err
