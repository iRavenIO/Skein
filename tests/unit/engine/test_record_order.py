"""The engine writes the records of a run in the order of 0.4.0 (`tests/data/order-0.4.0.json`).

Where a feature asks for nothing parallel, the branches of the engine must not show."""

import json
from pathlib import Path
from typing import Any

from skein import Skein
from skein.storage.journal import Journal
from tests.features.support import copy_sample
from tests.support.v021 import project, write
from tests.unit.engine.test_replay import CASES, drivers

GOLDEN = Path(__file__).parents[2] / "data/order-0.4.0.json"

OUTLINES = """
  RUN [Every]
    AS [all]
    ON [failed]
      GO to [Later]
  GO to [Later]

  SCENARIO: Later
    THEN work {input.last}

  SCENARIO OUTLINE: Every
    THEN work {x}
      AS [first]
    RUN [Inner]
      AS [inner]
    RETURN {first.value}
    PER [x] IN {input.items}

  SCENARIO: Inner
    THEN work {x}
      AS [second]
"""
STOPS = OUTLINES.replace(
    "PER [x] IN {input.items}\n", "PER [x] IN {input.items}\n      STOP ON FAILURE\n"
)
INPUTS = {"last": "z", "items": ["a", "bad", "c"]}


def order(run: Any) -> list[list[Any]]:
    """The type of every record, with the line, frame or scenario it is about."""
    found = []
    for record in Journal(run.dir / "journal.jsonl").read():
        job = str(record.get("job_id", "")).split("/", 1)[-1]
        about = record.get("line") or record.get("scenario") or record.get("reference") or job
        found.append([record["type"], record.get("frame"), about])
    return found


def orders(root: Path) -> dict[str, list[list[Any]]]:
    sample = copy_sample(root / "sample")
    sk = Skein(sample, runs=sample / ".runs")
    found = {}
    for number, (path, inputs, answers) in enumerate(CASES):
        run = sk.run(sample / path, inputs, executor="inline", driver_objects=drivers(answers))
        found[f"{number} {Path(path).stem}"] = order(run)
    for name, body in (("outlines", OUTLINES), ("stop on failure", STOPS)):
        place = root / name.replace(" ", "-")
        place.mkdir()
        run = Skein(project(place)).run(write(place, body), INPUTS, executor="inline")
        assert run.dir is not None, run.explain()
        found[name] = order(run)
    return found


def test_the_records_come_in_the_order_of_0_4_0(tmp_path: Path) -> None:
    golden = json.loads(GOLDEN.read_text())
    now = orders(tmp_path)
    assert list(now) == list(golden)
    for name, records in golden.items():
        assert now[name] == records, name
