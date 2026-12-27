"""`rerun --from` a line whose engine was killed as it began."""

import json
from pathlib import Path

from skein import Skein
from tests.features.test_v050_parallel_scenarios import CONFIG, INPUTS, REPORT
from tests.support.parallel import nap_project
from tests.support.v021 import journal, write


def test_from_a_branch_that_has_no_line_yet(tmp_path: Path) -> None:
    root = nap_project(tmp_path, CONFIG)
    done = Skein(root).run(write(root, REPORT), {**INPUTS, "seconds": 0.0})
    assert done.dir is not None
    records = journal(done)
    started = next(i for i, one in enumerate(records) if one["type"] == "branch.started")
    (done.dir / "journal.jsonl").write_text(
        "".join(json.dumps(one) + "\n" for one in records[: started + 1])
    )
    again = Skein(root).rerun(str(done.id), str(records[started]["line"]))
    assert again.status == "passed", again.explain()
