"""`examples/service` and `examples/schedule`: the matrix rows of version 0.9.0."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from skein import Skein
from skein.api.results import Run
from skein.cli import main
from skein.testing.services import free_port

EXAMPLES = Path(__file__).parents[2] / "examples"
SALES = {"north": "data/north.txt", "south": "data/south.txt"}


@pytest.fixture
def example(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("SKEIN_SERVICES__TREND__PORT", str(free_port()))

    def copy(name: str) -> Path:
        skip = shutil.ignore_patterns(".runs", "logs", "__pycache__")
        shutil.copytree(EXAMPLES / name, tmp_path / name, ignore=skip)
        monkeypatch.chdir(tmp_path / name)
        return tmp_path / name

    return copy


def data(run: Run, name: str) -> dict[str, Any]:
    assert run.dir is not None
    found: dict[str, Any] = json.loads((run.dir / name).read_text())
    return found


@pytest.mark.parametrize("name", ["service", "schedule"])
def test_the_example_has_no_problem(name: str) -> None:
    assert Skein(EXAMPLES / name).check_all(strict=True) == ([], [])


def test_the_command_of_the_readme(example: Any, capsys: pytest.CaptureFixture[str]) -> None:
    example("service")
    given = [part for name, path in SALES.items() for part in ("--input", f"{name}={path}")]
    assert main(["run", "flows/predict-sales.skein", *given]) == 0
    out = capsys.readouterr().out
    assert "service trend: ready at" in out and "[16.0, 18.0, 20.0]" in out


def test_row_113_serve(example: Any) -> None:
    run = Skein(example("service")).run("flows/predict-sales.skein", SALES)
    assert run.status == "passed", run.explain()
    assert run.outputs("north")["values"] == [16.0, 18.0, 20.0]
    assert run.outputs("south")["values"] == [27.0, 26.0, 25.0]
    state = data(run, "services/trend/service.json")
    assert (state["state"], state["restarts"]) == ("stopped", 0)


def test_row_114_tracing(example: Any) -> None:
    run = Skein(example("service")).run("flows/predict-sales.skein", SALES)
    assert run.dir is not None
    spans = [json.loads(line) for line in (run.dir / "spans.jsonl").read_text().splitlines()]
    calls = [span for span in spans if span["kind"] == "call"]
    assert [span["name"] for span in calls] == ["trend.next"] * 2
    by_id = {span["span_id"]: span for span in spans}
    above, span = [], calls[0]
    while span["parent_span_id"] is not None:
        span = by_id[span["parent_span_id"]]
        above.append(span["kind"])
    assert above == ["attempt", "line", "branch", "run"]
    assert {span["trace_id"] for span in spans} == {data(run, "run.json")["trace_id"]}


def test_row_115_last_started(example: Any) -> None:
    sk = Skein(example("schedule"))
    first = sk.run("flows/new-orders.skein")
    assert first.status == "passed", first.explain()
    orders = Path("data/orders.csv")
    began = data(first, "run.json")["started"]
    orders.write_text(orders.read_text() + f"1004,{began},a spoon\n")
    second = sk.run("flows/new-orders.skein")
    assert [order["id"] for order in second.outputs("new")["orders"]] == ["1003", "1004"]


def test_row_116_triggers(example: Any) -> None:
    root = example("schedule")
    files = Skein(root).triggers(["crontab"])
    assert list(files) == ["deploy/skein.crontab"] and not files.problems
    line = f"30 7 * * * cd {root.resolve()} && skein run flows/new-orders.skein"
    assert line in files["deploy/skein.crontab"].splitlines()
    assert not (root / "deploy").exists(), "it writes nothing"
