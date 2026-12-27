"""What a resumed run and a rerun keep of the run before: the settings of every branch, the
work that Ctrl-C cut off, the metrics of a wait, and the files of the old run."""

from __future__ import annotations

import json
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.model.controls import Stop
from tests.support.parallel import overlap
from tests.support.resume import cut
from tests.support.v021 import journal, project, write

SKEIN = str(Path(sys.executable).parent / "skein")
CONFIG = '[skein]\nmax_parallel = 4\n\n[drivers.svc]\nuse = "drivers.svc:Real"\n'
DRIVER = '''from skein import Driver, Settings, capability, setting


class Svc(Driver):
    @capability(read_only=True)
    def ask(self) -> str:
        """Ask."""

    @capability()
    def post(self, text: str) -> None:
        """Post."""


class Real(Svc):
    class Config(Settings):
        url: str = setting("http://default", doc="The server.")

    def ask(self):
        return self.config.url

    def post(self, text):
        with (self.project_root / "work.txt").open("a") as stream:
            stream.write(text + "\\n")
'''
STEPS = '''import time
from pathlib import Path

from skein import File, Result, Retry, then, wait


@then("nap {seconds:float}", outputs={"value": str})
def nap(ctx, seconds):
    """Sleep."""
    time.sleep(seconds)
    return Result(0, outputs={"value": "rested"})


@then("ask the server", outputs={"value": str}, drivers={"svc": ["ask"]})
def ask(ctx):
    """The address the driver uses."""
    return Result(0, outputs={"value": ctx.drivers.svc.ask()})


@then("note {text} for {seconds:float}", outputs={"value": str})
def note(ctx, text, seconds):
    """Write the text to a file, then sleep: safe to repeat."""
    with Path("work.txt").open("a") as stream:
        stream.write(text + "\\n")
    time.sleep(seconds)
    return Result(0, outputs={"value": text})


@then("post {text} for {seconds:float}", outputs={"value": str}, drivers={"svc": ["post"]})
def post(ctx, text, seconds):
    """Post the text, then sleep: not safe to repeat."""
    ctx.drivers.svc.post(text)
    time.sleep(seconds)
    return Result(0, outputs={"value": text})


@wait("ready", outputs={"value": str}, poll="10ms")
def ready(ctx):
    """Ready at the fourth check; each check costs 100 tokens."""
    ctx.metrics.add("tokens", 100)
    path = Path("checks.txt")
    done = int(path.read_text()) if path.exists() else 0
    path.write_text(str(done + 1))
    return Result(0, outputs={"value": "yes"}) if done == 3 else Result(0, pending=True)


@then("write a file", outputs={"file": File}, retry=Retry(attempts=2, delay="600ms"))
def write_file(ctx):
    """The first try fails; the second writes over what it left."""
    path = ctx.workdir / "out.txt"
    if not path.exists():
        path.write_text("half")
        raise RuntimeError("first try")
    path.write_text(f"made at {time.time_ns()}")
    return Result(0, outputs={"file": File(path)})
'''
ASKS = """  RUN [Ask]
    AS [asked]
  RUN [Other]
    AS [other]
  THEN nap 0.05
    AS [final]

  SCENARIO: Ask
    THEN nap 3
    THEN ask the server
      AS [answer]
    RETURN {answer.value}

    IN PARALLEL

  SCENARIO: Other
    THEN nap 0.05
    THEN nap 0.05
      AS [halt]

    IN PARALLEL
"""


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)  # an inline job writes its files here
    root = project(tmp_path, STEPS, CONFIG)
    (root / "drivers").mkdir()
    (root / "drivers/svc.py").write_text(DRIVER)
    (root / "config/drivers").mkdir(parents=True)
    (root / "config/drivers/svc.yaml").write_text("url: http://prod\n")
    return root


def folder(run: Any) -> Path:
    assert run.dir is not None, run.explain()
    return Path(run.dir)


def number(path: Path, text: str) -> int:
    """The line of the feature file that holds this text."""
    return next(i for i, line in enumerate(path.read_text().splitlines(), 1) if text in line)


def answers(run: Any) -> list[str]:
    return [
        r["outputs"]["value"]
        for r in journal(run)
        if r["type"] == "commit" and r["reference"] == "ask.answer"
    ]


def test_a_resume_resolves_the_settings_of_every_branch(root: Path) -> None:
    path = write(root, ASKS)
    halt = number(path, "AS [halt]") - 1
    paused = Skein(root).run(path, stop=Stop.to(halt))
    assert paused.status == "paused", paused.explain()
    started = [r["line"] for r in journal(paused) if r["type"] == "line.started"]
    assert number(path, "ask the server") not in started
    done = Skein(root).resume(str(paused.id))
    assert done.status == "passed", done.explain()
    assert answers(done) == ["http://prod"]


def test_a_rerun_resolves_the_settings_of_every_branch(root: Path) -> None:
    path = write(root, ASKS)
    first = Skein(root).run(path)
    assert first.status == "passed", first.explain()
    again = Skein(root).rerun(str(first.id), str(number(path, "THEN nap 0.05")))
    assert again.status == "passed", again.explain()
    assert answers(again) == ["http://prod"]


def interrupt(root: Path, body: str, texts: set[str], sent: signal.Signals = signal.SIGINT) -> None:
    """Run the feature and press Ctrl-C once the work of all these texts has started."""
    path = write(root, body)
    with subprocess.Popen(
        [SKEIN, "run", str(path)],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        # A test run that a shell script put in the background ignores Ctrl-C, and so would this.
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    ) as process:
        limit = time.monotonic() + 60
        while worked(root) != sorted(texts) and time.monotonic() < limit:
            time.sleep(0.02)
        process.send_signal(sent)
        output, _ = process.communicate(timeout=60)
    assert process.returncode == 1, output


def worked(root: Path) -> list[str]:
    path = root / "work.txt"
    return sorted(path.read_text().split()) if path.exists() else []


def resume(root: Path, *options: str) -> dict[str, Any]:
    done = subprocess.run(
        [SKEIN, "resume", "last", *options],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    last = max((root / ".runs").glob("2*"))
    data: dict[str, Any] = json.loads((last / "run.json").read_text())
    data["exit"] = done.returncode
    return data


@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM])
def test_a_safe_step_runs_again_after_ctrl_c(root: Path, sent: signal.Signals) -> None:
    interrupt(root, "  THEN note one for 1.5\n    AS [n]\n", {"one"}, sent)
    done = resume(root)
    assert (done["status"], done["exit"]) == ("passed", 0), done
    assert worked(root) == ["one", "one"]


POSTS = """  RUN [Safe]
  RUN [Unsafe]

  SCENARIO: Safe
    THEN note one for 1.5
    IN PARALLEL

  SCENARIO: Unsafe
    THEN post two for 1.5
    IN PARALLEL
"""


def test_a_step_that_is_not_safe_needs_the_option_after_ctrl_c(root: Path) -> None:
    interrupt(root, POSTS, {"one", "two"})
    done = resume(root, "--rerun-interrupted")
    assert (done["status"], done["exit"]) == ("passed", 0), done
    assert worked(root) == ["one", "one", "two", "two"]


def test_a_step_that_is_not_safe_fails_without_the_option(root: Path) -> None:
    interrupt(root, POSTS, {"one", "two"})
    done = resume(root)
    assert done["status"] == "failed", done
    assert "may or may not have happened" in done["failure"]["message"]
    assert worked(root) == ["one", "one", "two"]


def test_a_wait_keeps_the_metrics_of_its_checks_over_resumes(root: Path) -> None:
    sk = Skein(root)
    sk.wait = "exit"
    run = sk.run(write(root, "  WAIT ready\n    AS [r]\n"))
    seen: list[float] = []
    while run.status == "paused" and len(seen) < 9:
        seen.append(json.loads((folder(run) / "run.json").read_text())["metrics"]["tokens"])
        time.sleep(0.02)
        run = Skein(root).resume(str(run.id))
    assert run.status == "passed", run.explain()
    assert seen == [100, 200, 300]
    assert json.loads((folder(run) / "run.json").read_text())["metrics"]["tokens"] == 400


def test_a_rerun_leaves_the_files_of_the_old_run(root: Path) -> None:
    body = """  RUN [Write]
  THEN nap 0.1
    AS [one]
  THEN nap 0.01
    AS [two]

  SCENARIO: Write
    THEN write a file

    IN PARALLEL
"""
    path = write(root, body)
    first = Skein(root).run(path)
    assert first.status == "passed", first.explain()
    records = journal(first)
    cut = next(i for i, r in enumerate(records) if r.get("line") == number(path, "nap 0.01"))
    tries = [i for i, r in enumerate(records) if r["type"] == "attempt.finished"]
    assert tries[0] < cut < tries[-1], "the cut is between the two tries"
    old = {p: p.read_bytes() for p in (folder(first) / "steps").rglob("*") if p.is_file()}
    again = Skein(root).rerun(str(first.id), str(number(path, "nap 0.01")))
    assert again.status == "passed", again.explain()
    assert {p: p.read_bytes() for p in old} == old


LISTS = """  RUN [Names]
    AS [all]
  THEN nap 0
    AS [end]

  SCENARIO OUTLINE: Names
    THEN note {row.name} for 0
      AS [n]
    RETURN {n.value}
    PER [row] IN {input.names}
      SAMPLE 2
"""


def test_a_changed_per_line_before_the_cut_is_refused(root: Path) -> None:
    (root / "names.csv").write_text("name\na\nb\nc\n")
    body = LISTS
    path = write(root, body)
    first = Skein(root).run(path, {"names": "names.csv"})
    assert first.status == "passed", first.explain()
    line = str(number(path, "nap 0"))
    assert Skein(root).rerun(str(first.id), line).status == "passed"
    write(root, body.replace("SAMPLE 2", "SAMPLE 3"))
    (refused,) = Skein(root).rerun(str(first.id), line).problems
    assert refused.code == "P035"
    faster = body.replace("SAMPLE 2", "SAMPLE 2\n      IN PARALLEL {2}")
    write(root, faster)  # how many run at a time changes no result
    assert Skein(root).rerun(str(first.id), line).status == "passed"


def test_an_indexed_list_is_not_indexed_again(root: Path) -> None:
    (root / "names.csv").write_text("name\na\nb\nc\n")
    first = Skein(root).run(write(root, LISTS), {"names": "names.csv"}, executor="inline")
    assert first.status == "passed", first.explain()
    keep = next(i for i, r in enumerate(journal(first)) if r["type"] == "commit") + 1
    cut(first, keep)
    done = Skein(root).resume(str(first.id), executor="inline")
    assert done.status == "passed", done.explain()
    jobs = [r["job_id"] for r in journal(done) if r["type"] == "attempt.started"]
    assert len(jobs) == len(set(jobs)) == 4


def test_a_resume_keeps_the_limit_of_the_run(root: Path) -> None:
    body = """  THEN nap 0
    AS [first]
  RUN [Names]
    AS [all]

  SCENARIO OUTLINE: Names
    THEN note {x} for 0.2
      AS [n]
    RETURN {n.value}
    PER [x] IN {input.items}
      IN PARALLEL {3}
"""
    path = write(root, body)
    items = {"items": ["a", "b", "c"]}
    paused = Skein(root).run(path, items, stop=Stop.to(2), max_parallel=1)
    assert paused.status == "paused", paused.explain()
    done = Skein(root).resume(str(paused.id))
    assert done.status == "passed", done.explain()
    assert overlap(done) == 1


def test_a_scripted_error_of_a_fake_binding_is_not_tried_again(root: Path) -> None:
    (root / "answers.yaml").write_text("answers:\n  ask: {$raise: busy}\n")
    config = '[drivers.svc]\nuse = "fake:answers.yaml"\ncontract = "drivers.svc:Svc"\n'
    (root / "skein.toml").write_text(config)
    (root / "config/drivers/svc.yaml").unlink()
    path = write(root, "  THEN ask the server\n    AS [a]\n")
    run = Skein(root).run(path)
    calls = [json.loads(x) for p in (folder(run) / "steps").rglob("calls.jsonl") for x in p.open()]
    assert calls and {call["retries"] for call in calls} == {0}, run.explain()
    assert {call["branch"] for call in calls} == {None}
