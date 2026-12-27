"""A secret that a driver makes while a step runs (R10, docs/10 · Secrets) is masked like one
from the environment."""

import base64
import json
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.sdk.driver import Driver
from tests.support.v021 import write

TOKEN = "ghs_m4de/by+the=driver"
DRIVER = f'''import subprocess
import sys

from skein import Driver, capability
from skein.sdk import DriverError

TOKEN = {TOKEN!r}


class Api(Driver):
    """A service with tokens that end soon."""

    token = None

    def _token(self):
        if self.token is None:
            self.token = TOKEN
            self.secret(self.token)
        return self.token

    @capability(read_only=True)
    def echo(self, text: str) -> dict:
        """What the service was sent."""
        token = self._token()
        if text == "print":
            print("sent", token)
            subprocess.run([sys.executable, "-c", f"print('child', {{token!r}})"], check=True)
        if text == "log":
            self.log.info("sent %s", token, header=token)
        if text == "store":
            self.store.put("last", token)
        if text == "fail":
            self.call_retries = 1
            raise DriverError(f"refused {{token}}", kind="auth", data={{"header": token}})
        self.usage(header=token)
        return {{"authorization": "Bearer " + token}}
'''
STEPS = '''import base64

from skein import Result, then


@then("echo {text}", drivers={"api": ["echo"]}, outputs={"echo": str, "coded": str, "all": dict})
def echo(ctx, text):
    """Give what the service answers."""
    answer = ctx.drivers.api.echo(text)
    ctx.log.info("the step has %s", answer)
    token = answer["authorization"].removeprefix("Bearer ")
    coded = base64.b64encode(token.encode()).decode()
    return Result(0, outputs={"echo": answer["authorization"], "coded": coded,
                              "all": {token: [token]}})
'''


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for folder in ("steps", "flows"):
        (tmp_path / folder).mkdir()
    (tmp_path / "steps/s.py").write_text(STEPS)
    (tmp_path / "api.py").write_text(DRIVER)
    (tmp_path / "skein.toml").write_text('[drivers.api]\nuse = "api:Api"\n')
    monkeypatch.chdir(tmp_path)
    return tmp_path


def shown(root: Path) -> list[str]:
    """The files below the runs folder that hold the token in one of its forms."""
    forms = (TOKEN.encode(), base64.b64encode(TOKEN.encode()))
    files = [p for p in (root / ".runs").rglob("*") if p.is_file()]
    assert files
    return [str(p) for p in files if any(form in p.read_bytes() for form in forms)]


@pytest.mark.parametrize("text", ["plain", "print", "log", "store", "fail"])
def test_the_token_is_nowhere_in_the_run_folder(
    root: Path, text: str, capfd: pytest.CaptureFixture[str]
) -> None:
    """No secret is in the environment here, so nothing else starts the masking."""
    run = Skein(root).run(write(root, f"  THEN echo {text}\n    AS [e]\n"))
    assert run.status == ("failed" if text == "fail" else "passed"), run.explain()
    assert shown(root) == [] and TOKEN not in run.explain()
    assert TOKEN not in "".join(capfd.readouterr())
    if text == "fail":
        assert "refused ***" in run.explain()
    else:
        assert run.outputs("e") == {
            "echo": "Bearer ***",
            "coded": "***",
            "all": {"***": ["***"]},
        }


def test_the_output_of_the_worker_is_masked(root: Path) -> None:
    run = Skein(root).run(write(root, "  THEN echo print\n    AS [e]\n"))
    assert run.dir is not None
    text = "".join(p.read_text() for p in run.dir.rglob("*.log"))
    assert "sent ***" in text and "child ***" in text


def test_a_driver_object_that_keeps_its_token_for_the_next_line(root: Path) -> None:
    """Each job has a masker of its own; the object tells it what it made before."""
    api: dict[str, Any] = {}
    exec((root / "api.py").read_text(), api)
    driver = api["Api"]()
    assert isinstance(driver, Driver)
    run = Skein(root).run(
        write(root, "  THEN echo a\n    AS [a]\n  THEN echo b\n    AS [b]\n"),
        executor="inline",
        driver_objects={"api": driver},
    )
    assert run.outputs("a")["echo"] == run.outputs("b")["echo"] == "Bearer ***", run.explain()
    assert shown(root) == []


def test_the_record_of_the_call_is_masked(root: Path) -> None:
    run = Skein(root).run(write(root, "  THEN echo a\n    AS [a]\n"))
    assert run.dir is not None
    (calls,) = [p for p in run.dir.rglob("calls.jsonl") if "steps" in p.parts]
    assert json.loads(calls.read_text())["extra"] == {"header": "***"}


def test_outside_a_run_it_does_nothing() -> None:
    class Plain(Driver):
        pass

    Plain().secret("a-token")
