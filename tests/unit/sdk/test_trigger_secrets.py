"""R22: a trigger writer knows the names of the secrets of a flow (docs/18 · Trigger packages)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from skein import Settings, Skein, setting
from skein.sdk.triggers import StartLine

DRIVERS = '''from skein import Driver, Settings, capability, setting


class Login(Settings):
    password: str = setting(secret=True, doc="Its password.")


class Model(Driver):
    """A model."""

    env = ["MODEL_REGION", "MODEL_PASS:secret"]

    class Config(Settings):
        api_key: str = setting(secret=True, doc="Its key.")
        proxy_key: str | None = setting(None, secret=True, doc="The key of a proxy.")
        url: str = setting("here", doc="Its address.")
        login: Login = setting(doc="Who asks.")

    @capability(idempotent=True)
    def ask(self, prompt: str) -> str:
        """Answer."""
        return prompt


class Shell(Driver):
    """Commands."""

    class Config(Settings):
        env: list[str] = setting([], variables=True, doc="What a command gets.")

    @capability()
    def run(self, command: str) -> str:
        """Run it."""
        return command


class Server:
    """A server beside the run."""

    class Config(Settings):
        key: str = setting(secret=True, doc="Its key.")
        env: list[str] = setting([], variables=True, doc="What it reads.")

    contract, port = "drivers:Model", 9

    def serve(self) -> None: ...

    def ready(self) -> bool:
        return True

    def binding(self, address: str) -> dict:
        return {"use": "drivers:Model", "settings": {}}
'''
STEPS = '''from skein import Result, start, then


@start("when a request is opened in {repo}")
def opened(ctx, repo):
    """A request."""
    return Result(0)


@then("say {x}")
def say(ctx, x):
    """Say it."""
    return Result(0)


@then("sign {x}", env=["SIGN_KEY:secret", "SIGN_NAME"])
def sign(ctx, x):
    """Sign it."""
    return Result(0)


@then("ask {x}", drivers={"model": ["ask"]})
def ask(ctx, x):
    """Ask."""
    return Result(0)


@then("run {x}", drivers={"shell": ["run"]})
def run(ctx, x):
    """Run a command."""
    return Result(0)
'''
MODEL = '[drivers.model]\nuse = "drivers:Model"\nenv = { MODEL_PASS = "OUR_PASS" }\n'
OF_MODEL = (
    "OUR_PASS",
    "SKEIN_DRIVERS__MODEL__API_KEY",
    "SKEIN_DRIVERS__MODEL__LOGIN__PASSWORD",
    "SKEIN_DRIVERS__MODEL__PROXY_KEY",
)
Make = Callable[..., Path]


@pytest.fixture
def make(tmp_path: Path) -> Make:
    def project(body: str, config: str = "", **files: str) -> Path:
        for folder in ("flows", "steps", "config/drivers"):
            (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / "drivers.py").write_text(DRIVERS)
        (tmp_path / "steps/s.py").write_text(STEPS)
        (tmp_path / "skein.toml").write_text(config)
        (tmp_path / "flows/f.skein").write_text(
            f"FLOW: F\n  START when a request is opened in shop\n{body}"
        )
        return tmp_path

    return project


def secrets(root: Path) -> tuple[str, ...]:
    """What a writer gets for the one flow; nobody accepts its line, so it is in `refused`."""
    found = Skein(root).triggers()
    assert [p.code for p in found.problems] == ["R011"], found.problems
    (start,) = found.refused
    return start.secrets


def test_a_start_line_has_no_secrets_unless_it_says_so() -> None:
    assert StartLine("flows/a.skein", "opened").secrets == ()
    assert StartLine("flows/a.skein", "opened", {}, secrets=("KEY",)).secrets == ("KEY",)


def test_a_flow_without_secrets(make: Make) -> None:
    assert secrets(make("  THEN say hello\n", MODEL)) == ()


def test_the_secrets_of_a_step_and_of_a_driver(make: Make) -> None:
    """Sorted, each once, nothing that is not secret, and an optional one too."""
    body = "  THEN ask one\n  THEN ask two\n  THEN sign it\n"
    assert secrets(make(body, MODEL)) == ("OUR_PASS", "SIGN_KEY", *OF_MODEL[1:])


def test_the_names_do_not_depend_on_the_machine(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make("  THEN ask one\n  THEN sign it\n", MODEL)
    before = secrets(root)
    for name in before:
        monkeypatch.setenv(name, "hidden-7x")
    again = Skein(root).triggers()
    assert again.refused[0].secrets == before
    assert "hidden-7x" not in repr(again.refused)


def test_a_line_in_a_called_scenario_counts(make: Make) -> None:
    body = "  RUN it [Other]\n\n  SCENARIO: Other\n    THEN sign it\n"
    assert secrets(make(body)) == ("SIGN_KEY",)


def test_a_binding_that_extends_another(make: Make) -> None:
    """One of the two variables is enough, so a writer gets both."""
    config = MODEL + '[drivers.fast]\nextends = "model"\n'
    found = secrets(make("  THEN ask one\n    WITH the fast one [fast]\n", config))
    assert {"SKEIN_DRIVERS__FAST__API_KEY", "SKEIN_DRIVERS__MODEL__API_KEY"} <= set(found)


def test_the_variables_that_a_binding_names(make: Make) -> None:
    root = make("  THEN run ls\n", '[drivers.shell]\nuse = "drivers:Shell"\n')
    (root / "config/drivers/shell.yaml").write_text("env: [PLAIN, DEPLOY_KEY:secret]\n")
    assert secrets(root) == ("DEPLOY_KEY",)


def test_a_secret_of_the_project_only_where_a_line_reads_it(make: Make) -> None:
    root = make("  THEN say {config.token}\n")
    (root / "config/schema.py").write_text(
        "from skein import Settings, setting\n\n\nclass Project(Settings):\n"
        '    token: str = setting(secret=True, doc="A token.")\n'
        '    spare: str | None = setting(None, secret=True, doc="Another one.")\n'
    )
    assert secrets(root) == ("SKEIN_CONFIG__TOKEN",)
    (root / "flows/f.skein").write_text(
        "FLOW: F\n  START when a request is opened in shop\n  THEN say {config.spare}\n"
    )
    assert secrets(root) == ("SKEIN_CONFIG__SPARE",)


def test_the_run_store(make: Make) -> None:
    """The engine opens it for every flow."""
    config = MODEL + '[store]\nurl = "memory://trigger-secrets"\nbinding = "model"\n'
    assert secrets(make("  THEN say hello\n", config)) == OF_MODEL[1:]


def test_a_service(make: Make) -> None:
    config = '[services.big]\nuse = "drivers:Server"\n'
    root = make("", config)
    (root / "flows/f.skein").write_text(
        "FLOW: F\n  BACKGROUND:\n    SERVE the model [big]\n"
        "  START when a request is opened in shop\n  THEN ask one\n    WITH the big one [big]\n"
    )
    assert secrets(root) == ("SKEIN_SERVICES__BIG__KEY",)
    (root / "skein.toml").write_text(config + 'env = ["PLAIN", "HUB_TOKEN:secret"]\n')  # R26
    assert secrets(root) == ("HUB_TOKEN", "SKEIN_SERVICES__BIG__KEY")


class Sends:
    """A tracer with a secret."""

    name = "sends"

    class Config(Settings):
        endpoint: str = setting("here", doc="Where to.")
        token: str = setting(secret=True, doc="For the endpoint.")

    def export(self, spans: Any, settings: Any) -> None: ...


def test_the_tracer(make: Make, monkeypatch: pytest.MonkeyPatch) -> None:
    entry = SimpleNamespace(name="sends", load=lambda: Sends)
    monkeypatch.setattr("skein.sdk.tracers.entry_points", lambda group: [entry])
    root = make("  THEN say hello\n", '[tracing]\nuse = "sends"\n')
    assert secrets(root) == ("SKEIN_SERVICES__TRACING__TOKEN",)


def test_the_settings_of_a_source_that_the_flow_reads(
    make: Make, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Bucket:
        scheme = "bucket"

        def exists(self, uri: str, settings: Any) -> bool:
            return True

        def fingerprint(self, uri: str, settings: Any) -> str:
            return "1"

    entry = SimpleNamespace(name="bucket", load=lambda: Bucket)
    monkeypatch.setattr("skein.registry.remote.entry_points", lambda group: [entry])
    root = make("  THEN keep bucket://a/b\n", MODEL + '[sources.bucket]\nbinding = "model"\n')
    (root / "steps/keep.py").write_text(
        "from skein import File, Result, then\n\n\n"
        '@then("keep {file:file}")\ndef keep(ctx, file: File):\n'
        '    """Keep a file."""\n    return Result(0)\n'
    )
    assert secrets(root) == OF_MODEL[1:]
