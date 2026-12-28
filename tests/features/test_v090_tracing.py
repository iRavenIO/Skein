"""The spans of a run go to the tracer of the project (docs/17 · Tracing)."""

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api import Run, running
from skein.cli import main
from skein.engine import exporter
from skein.model.controls import Stop
from skein.storage.spans import read_spans
from skein.storage.store import DirectoryStore

SECRET = "tracer-pass-9x7"
DRIVERS = '''from skein import Driver, capability
from skein.sdk import DriverError


class Model(Driver):
    @capability(idempotent=True)
    def ask(self, prompt: str) -> str:
        """Answer the second time."""
        asked = (self.store.get(prompt) or 0) + 1
        self.store.put(prompt, asked)
        if asked == 1:
            raise DriverError("busy", kind="unavailable")
        self.usage(input_tokens=3, output_tokens=5)
        return prompt.upper()


class Notes(Driver):
    @capability()
    def add(self, text: str) -> int:
        """Keep a note."""
        return len(text)
'''
STEPS = '''from skein import Result, then


@then("ask {x}", drivers={"model": ["ask"], "notes": ["add"]}, outputs={"value": str})
def ask(ctx, x):
    """Ask, and keep a note."""
    ctx.drivers.notes.add(x)
    return Result(0, outputs={"value": ctx.drivers.model.ask(x)})


@then("say {x}", outputs={"value": str})
def say(ctx, x):
    """Say it."""
    return Result(0, outputs={"value": x})
'''
FLOW = """FLOW: F
  THEN ask {input.first}
    AS [one]
  RUN [Every]
    AS [all]
  THEN say {one.value}

  SCENARIO OUTLINE: Every
    THEN ask {x}
    PER [x] IN {input.items}
      IN PARALLEL {2}
"""
INPUTS = {"first": "begin", "items": ["a", "b", "c"]}
CONFIG = """[drivers.model]
use = "drivers:Model"
[drivers.notes]
use = "drivers:Notes"
"""
TRACERS = '''import json
import os
import time
from pathlib import Path

from skein import Settings, setting
from skein.sdk.tracers import SpansLost


class Broken:
    name = "broken"

    def export(self, spans, settings):
        raise ConnectionError("no route to tracer-pass-9x7")


class Flaky:
    """Fails the first two times."""

    name = "flaky"

    def export(self, spans, settings):
        folder = Path(settings["run_dir"])
        with (folder / "tried").open("a") as stream:
            stream.write("x")
        if len((folder / "tried").read_text()) < 3:
            raise ConnectionError("not yet")
        with (folder / "got.jsonl").open("a") as stream:
            for span in spans:
                stream.write(json.dumps(span.span_id) + "\\n")


class Picky:
    """Takes a batch without the calls of `notes`, and says so."""

    name = "picky"

    class Config(Settings):
        fails: int = setting(0, doc="How often it fails before it takes anything.")

    def export(self, spans, settings):
        folder = Path(settings["run_dir"])
        with (folder / "tried").open("a") as stream:
            stream.write("x")
        if len((folder / "tried").read_text()) <= settings["fails"]:
            raise ConnectionError("not yet")
        taken = [span for span in spans if span.name != "notes.add"]
        with (folder / "got.jsonl").open("a") as stream:
            for span in taken:
                stream.write(json.dumps(span.span_id) + "\\n")
        if len(taken) < len(spans):
            raise SpansLost("400 for tracer-pass-9x7", len(spans) - len(taken))


class Loses:
    """Every batch is refused for good, and it says too many."""

    name = "loses"

    def export(self, spans, settings):
        raise SpansLost("too large", 1000)


class Hangs:
    name = "hangs"

    def export(self, spans, settings):
        time.sleep(600)


class Chatty:
    name = "chatty"

    class Config(Settings):
        endpoint: str = setting(doc="Where the spans go.")
        batch: int = setting(5, doc="A number.")
        password: str = setting(secret=True, doc="For the endpoint.")

    def export(self, spans, settings):
        print("much" * 100_000)
        data = {k: v for k, v in settings.items() if k != "run_dir"}
        Path(settings["run_dir"], "settings.json").write_text(json.dumps(data))
'''
ENTRIES = """[skein.tracers]
broken = tracers_for_test:Broken
flaky = tracers_for_test:Flaky
picky = tracers_for_test:Picky
loses = tracers_for_test:Loses
hangs = tracers_for_test:Hangs
chatty = tracers_for_test:Chatty
"""


@pytest.fixture
def tracers(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """A package with tracers is installed, here and for the exporter."""
    folder = tmp_path_factory.mktemp("packages")
    (folder / "tracers_for_test.py").write_text(TRACERS)
    info = folder / "tracers_for_test-1.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: tracers-for-test\nVersion: 1\n")
    (info / "entry_points.txt").write_text(ENTRIES)
    monkeypatch.syspath_prepend(str(folder))
    known = os.environ.get("PYTHONPATH")
    path = os.pathsep.join([str(folder), *([known] if known else [])])
    monkeypatch.setenv("PYTHONPATH", path)


@pytest.fixture
def project(tmp_path: Path) -> Callable[[str], Path]:
    def make(config: str) -> Path:
        for folder in ("flows", "steps", "config/drivers", "config/services"):
            (tmp_path / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / "flows/f.skein").write_text(FLOW)
        (tmp_path / "steps/s.py").write_text(STEPS)
        (tmp_path / "drivers.py").write_text(DRIVERS)
        (tmp_path / "config/drivers/model.yaml").write_text("call_retry_max_wait_s: 0.01\n")
        (tmp_path / "skein.toml").write_text(CONFIG + config)
        return tmp_path

    return make


def run(root: Path, **options: Any) -> Run:
    done = Skein(root).run(root / "flows/f.skein", INPUTS, **options)
    assert done.dir is not None, done.explain()
    return done


def sent(done: Run) -> list[dict[str, Any]]:
    assert done.dir is not None
    return [json.loads(line) for line in (done.dir / "spans.jsonl").read_text().splitlines()]


def made(done: Run) -> list[dict[str, Any]]:
    assert done.dir is not None
    spans = [asdict(span) for span in read_spans(DirectoryStore(done.dir))]
    return [json.loads(json.dumps(span)) for span in spans]


def warnings(done: Run) -> list[str]:
    assert done.log_file is not None
    records = [json.loads(line) for line in done.log_file.read_text().splitlines()]
    return [r["message"] for r in records if r["level"] == "warning" and r["source"] == "core"]


def contents(done: Run) -> list[dict[str, Any]]:
    assert done.dir is not None
    return [json.loads(path.read_text()) for path in sorted(done.dir.glob("steps/*/*/calls/*"))]


def test_the_file_tracer_gets_every_span(project: Any) -> None:
    done = run(project('[tracing]\nuse = "file"\n'))
    assert done.status == "passed", done.explain()
    spans = sent(done)
    assert spans == made(done)
    kinds = [span["kind"] for span in spans]
    assert {kind: kinds.count(kind) for kind in set(kinds)} == {
        "run": 1, "branch": 4, "line": 6, "attempt": 5, "call": 8, "retry": 4,
    }  # fmt: skip
    assert spans[-1]["kind"] == "run" and warnings(done) == []


@pytest.mark.own_executor
def test_with_a_remote_store_and_a_remote_executor(project: Any) -> None:
    root = project(
        '[tracing]\nuse = "file"\n[store]\nurl = "memory://tracing"\n'
        '[executors.far]\ntype = "remote-test"\n'
    )
    done = run(root)
    assert done.status == "passed", done.explain()
    spans = sent(done)
    assert [s["kind"] for s in spans].count("call") == 8
    assert {s["span_id"] for s in spans} == {s["span_id"] for s in made(done)}
    asked = next(s for s in spans if s["name"] == "model.ask")
    assert (
        asked["attributes"]["skein.answer"]
        == asked["attributes"]["skein.request"]["prompt"].upper()
    )
    remote = Skein(root).remote_root()
    assert remote is not None and remote.get(f"{done.id}/spans.jsonl")


def test_without_a_tracer_nothing_is_kept(project: Any) -> None:
    done = run(project(""))
    assert done.dir is not None
    assert not (done.dir / "spans.jsonl").exists() and not (done.dir / "tracing.json").exists()
    assert contents(done) == []
    job = json.loads(next(done.dir.glob("steps/0001-*/attempt-1/job.json")).read_text())
    assert "capture_bytes" not in job["options"]
    assert all("capture" not in driver for driver in job["drivers"].values())


def test_a_model_is_captured_in_full_and_the_others_are_not(project: Any) -> None:
    done = run(project('[tracing]\nuse = "file"\n'))
    calls = {span["name"]: span["attributes"] for span in sent(done) if span["kind"] == "call"}
    assert calls["model.ask"]["skein.request"]["prompt"] in ("begin", "a", "b", "c")
    assert calls["model.ask"]["skein.content"].startswith("steps/")
    assert "skein.request" not in calls["notes.add"] and "skein.content" not in calls["notes.add"]
    found = contents(done)
    assert {c["request"]["prompt"]: c["answer"] for c in found} == {
        "begin": "BEGIN", "a": "A", "b": "B", "c": "C",
    }  # fmt: skip


def contracts(done: Run) -> dict[str, set[str | None]]:
    """The contract that the spans of each binding's calls name."""
    found: dict[str, set[str | None]] = {}
    for span in sent(done):
        if span["kind"] == "call":
            given = span["attributes"]
            found.setdefault(given["skein.binding"], set()).add(given.get("skein.contract"))
    return found


def test_a_call_names_the_contract_of_a_real_driver(project: Any) -> None:
    """Before, only the span of a fake had it."""
    done = run(project('[tracing]\nuse = "file"\n'))
    assert contracts(done) == {"model": {"drivers:Model"}, "notes": {"drivers:Notes"}}


def test_a_call_of_an_implementation_names_the_contract(project: Any) -> None:
    """Not its own class; also when the call never got an answer."""
    root = project('[tracing]\nuse = "file"\n')
    (root / "own.py").write_text(
        "from drivers import Model\nfrom skein.sdk import DriverError\n\n\n"
        "class Silent(Model):\n    def ask(self, prompt: str) -> str:\n"
        '        raise DriverError("no answer", kind="timeout")\n'
    )
    (root / "skein.toml").write_text(
        (root / "skein.toml").read_text().replace("drivers:Model", "own:Silent")
    )
    done = run(root)
    assert done.status == "failed"
    calls = [s for s in sent(done) if s["name"] == "model.ask"]
    assert calls and all(s["status"] == "error" for s in calls)
    assert {s["attributes"]["skein.driver"] for s in calls} == {"own:Silent"}
    assert contracts(done)["model"] == {"drivers:Model"}


def test_a_call_of_a_fake_names_the_contract(project: Any) -> None:
    root = project('[tracing]\nuse = "file"\n')
    (root / "model.yaml").write_text("answers:\n  ask: hello\n")
    (root / "skein.toml").write_text(
        (root / "skein.toml")
        .read_text()
        .replace('use = "drivers:Model"', 'use = "fake:model.yaml"\ncontract = "drivers:Model"')
    )
    done = run(root)
    assert done.status == "passed", done.explain()
    assert contracts(done)["model"] == {"drivers:Model"}


def test_a_binding_says_what_is_captured(project: Any) -> None:
    root = project('[tracing]\nuse = "file"\n')
    (root / "config/drivers/model.yaml").write_text("capture: meta\n")
    (root / "config/drivers/notes.yaml").write_text("capture: full\n")
    found = contents(run(root))
    assert {c["request"].get("text") for c in found} == {"begin", "a", "b", "c"}
    (root / "config/drivers/model.yaml").write_text("capture: all\n")
    refused = Skein(root).run(root / "flows/f.skein", INPUTS)
    assert refused.status == "invalid"
    assert any(p.code == "C005" and "drivers.model.capture" in p.message for p in refused.problems)


def test_a_large_body_is_cut_and_a_secret_is_masked(
    project: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project('[tracing]\nuse = "file"\nmax_capture_bytes = 40\n')
    steps = (root / "steps/s.py").read_text()
    (root / "steps/s.py").write_text(
        steps.replace('"value": str})\ndef ask', '"value": str}, env=["KEY:secret"])\ndef ask')
    )
    secret = SECRET.upper()  # the model answers in capitals
    monkeypatch.setenv("KEY", secret)
    long = f"{secret} " + "word " * 50
    done = Skein(root).run(root / "flows/f.skein", {"first": long, "items": []})
    assert done.status == "passed", done.explain()
    (found,) = contents(done)
    assert found["answer"].startswith("*** WORD WORD") and len(found["answer"]) == 40
    assert found["request"].startswith('{"prompt": "*** word') and len(found["request"]) == 40
    assert found["full_bytes"] == {"request": 254 + len('{"prompt": ""}'), "answer": 254}
    assert secret not in json.dumps(sent(done))


def test_a_tracer_that_always_fails_is_one_warning(project: Any, tracers: None) -> None:
    root = project('[tracing]\nuse = "broken"\n')
    begin = time.monotonic()
    done = run(root)
    assert (done.status, done.exit_status) == ("passed", 0), done.explain()
    assert time.monotonic() - begin < 60
    (warning,) = warnings(done)
    assert "the tracer broken" in warning and "ConnectionError" in warning
    assert " spans were not sent" in warning


def test_a_tracer_that_fails_for_a_while_gets_all(project: Any, tracers: None) -> None:
    done = run(project('[tracing]\nuse = "flaky"\n'))
    assert done.dir is not None
    got = [json.loads(line) for line in (done.dir / "got.jsonl").read_text().splitlines()]
    assert got == [span["span_id"] for span in made(done)]
    (warning,) = warnings(done)
    assert "failed 2 times and then sent all spans" in warning


def report(done: Run) -> dict[str, Any]:
    assert done.dir is not None
    found: dict[str, Any] = json.loads((done.dir / "tracing.json").read_text())
    return found


def got(done: Run) -> list[str]:
    assert done.dir is not None
    return [json.loads(line) for line in (done.dir / "got.jsonl").read_text().splitlines()]


def test_spans_that_are_lost_for_good_do_not_come_again(project: Any, tracers: None) -> None:
    """The others all arrive, each once, and the run says what is missing."""
    done = run(project('[tracing]\nuse = "picky"\n'))
    assert (done.status, done.exit_status) == ("passed", 0), done.explain()
    assert got(done) == [s["span_id"] for s in made(done) if s["name"] != "notes.add"]
    assert warnings(done) == ["the tracer picky: 4 spans were lost: 400 for tracer-pass-9x7"]
    found = report(done)
    assert (found["lost"], found["failed"], found["unsent"]) == (4, 0, 0)
    assert found["error"] is None and found["lost_reason"] == "400 for tracer-pass-9x7"


def test_a_failed_export_and_lost_spans(project: Any, tracers: None) -> None:
    done = run(project('[tracing]\nuse = "picky"\nfails = 1\n'))
    assert got(done) == [s["span_id"] for s in made(done) if s["name"] != "notes.add"]
    (warning,) = warnings(done)
    assert "4 spans were lost: 400" in warning
    assert "it failed once and then sent the others: ConnectionError: not yet" in warning


def test_no_more_spans_are_lost_than_there_are(project: Any, tracers: None) -> None:
    done = run(project('[tracing]\nuse = "loses"\n'))
    assert report(done)["lost"] == len(made(done))
    assert report(done)["unsent"] == 0


def test_without_a_loss_the_report_says_so(project: Any) -> None:
    done = run(project('[tracing]\nuse = "file"\n'))
    assert report(done)["lost"] == 0 and report(done)["lost_reason"] is None


def test_a_secret_in_the_reason_of_a_loss_is_masked(
    project: Any, tracers: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project('[tracing]\nuse = "picky"\n')
    steps = (root / "steps/s.py").read_text()
    (root / "steps/s.py").write_text(
        steps.replace('"value": str})\ndef ask', '"value": str}, env=["KEY:secret"])\ndef ask')
    )
    monkeypatch.setenv("KEY", SECRET)
    done = run(root)
    assert warnings(done) == ["the tracer picky: 4 spans were lost: 400 for ***"]
    assert SECRET not in json.dumps(report(done))


def test_the_engine_does_not_wait_for_a_tracer_that_hangs(
    project: Any, tracers: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert exporter.END_WAIT_S == 10
    monkeypatch.setattr(exporter, "END_WAIT_S", 0.5)
    done = run(project('[tracing]\nuse = "hangs"\n'))
    assert done.status == "passed"
    (warning,) = warnings(done)
    assert "still sending" in warning


def test_the_settings_of_a_tracer(
    project: Any, tracers: None, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    root = project('[tracing]\nuse = "chatty"\nendpoint = "http://here"\n')
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__PASSWORD", SECRET)
    monkeypatch.setenv("SKEIN_SERVICES__TRACING__BATCH", "7")
    done = run(root)
    assert done.dir is not None and warnings(done) == []
    given = json.loads((done.dir / "settings.json").read_text())
    assert given == {"endpoint": "http://here", "batch": 7, "password": SECRET}
    monkeypatch.chdir(root)
    assert main(["config", "services.tracing"]) == 0
    shown = capsys.readouterr().out
    assert "tracing.use = chatty" in shown and "services.tracing.batch = 7 (env)" in shown
    assert "services.tracing.endpoint = http://here" in shown and SECRET not in shown


@pytest.mark.parametrize(
    ("config", "code", "text"),
    [
        ('use = "nothing"\n', "C002", "no installed package registers the tracer 'nothing'"),
        ("max_capture_bytes = 5\n", "C002", "must name an installed tracer"),
        ('use = "file"\nmax_capture_bytes = 0\n', "C002", "must be a positive integer"),
        ('use = "file"\nendpoint = "x"\n', "C006", "services.tracing.endpoint is not a setting"),
        ('use = "chatty"\nendpoint = 5\n', "C005", "(from [tracing] in skein.toml)"),
        ('use = "chatty"\npassword = "x"\n', "C004", "is a secret"),
        ('use = "chatty"\nendpoint = "x"\n', "C003", "services.tracing.password is required"),
    ],
)
def test_wrong_settings_are_problems(
    project: Any, tracers: None, config: str, code: str, text: str
) -> None:
    root = project(f"[tracing]\n{config}")
    problems = Skein(root).run(root / "flows/f.skein", INPUTS).problems
    assert any(p.code == code and text in p.message for p in problems), problems


def test_a_resumed_run_sends_each_span_once(project: Any) -> None:
    root = project('[tracing]\nuse = "file"\n')
    paused = run(root, stop=Stop.to(2))
    assert paused.status == "paused" and paused.id is not None
    first = sent(paused)
    assert {span["kind"] for span in first} == {"retry", "call", "attempt", "line"}
    done = Skein(root).resume(paused.id)
    assert done.status == "passed", done.explain()
    spans = sent(done)
    assert spans[: len(first)] == first
    assert sorted(s["span_id"] for s in spans) == sorted(s["span_id"] for s in made(done))


def test_a_rerun_does_not_send_what_it_kept(project: Any) -> None:
    root = project('[tracing]\nuse = "file"\n')
    before = run(root)
    assert before.id is not None
    done = Skein(root).rerun(before.id, "4")
    assert done.status == "passed", done.explain()
    spans = sent(done)
    lines = [s["attributes"]["skein.line"] for s in spans if s["kind"] == "line"]
    assert sorted(lines) == [4, 6, 9, 9, 9]
    begin = next(s["start"] for s in spans if s["kind"] == "run")
    assert all(s["start"] >= begin for s in spans)


def test_the_exporter_ends_with_its_engine(project: Any) -> None:
    """The end of the pipe is enough: an engine that is killed says nothing."""
    root = project("")
    paused = run(root, stop=Stop.to(2))
    assert paused.dir is not None and paused.id is not None
    data = json.loads((paused.dir / "run.json").read_text())
    given = {
        "use": "file",
        "settings": {},
        "secrets": [],
        "folder": str(paused.dir),
        "run": {"id": paused.id, "trace_id": data["trace_id"], "started": data["started"]},
    }
    store = f"file://{paused.dir.parent}"
    ended = subprocess.run(
        [sys.executable, "-m", "skein.tracing", "--store", store, "--run", paused.id],
        input=json.dumps(given) + "\n",
        text=True,
        timeout=60,
        check=False,
    )
    assert ended.returncode == 0
    assert {span["kind"] for span in sent(paused)} == {"retry", "call", "attempt", "line"}


def test_the_tracer_gets_no_form_of_the_masker(
    project: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = project('[tracing]\nuse = "file"\n')
    steps = (root / "steps/s.py").read_text()
    (root / "steps/s.py").write_text(
        steps.replace('"value": str})\ndef ask', '"value": str}, env=["KEY:secret"])\ndef ask')
    )
    secret = 'made"up\\value'
    monkeypatch.setenv("KEY", secret)
    given: list[str] = []
    monkeypatch.setattr(running, "start_tracing", lambda sk, rt, state, texts: given.extend(texts))
    run(root)
    assert secret in given
    # Written twice in JSON is a form that the tracer makes itself.
    assert json.dumps(json.dumps(secret)[1:-1])[1:-1] not in given
