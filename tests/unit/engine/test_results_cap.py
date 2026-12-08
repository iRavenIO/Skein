"""The JSON size of an Each line's results, counted pass by pass (T11.6)."""

import json
from typing import Any

import pytest

from skein.engine.frames import PendingCall, _over_cap
from skein.model.plan import BoundLine


@pytest.mark.parametrize(
    "results",
    [[], [None], [1, "two", {"three": [3]}], ["é" * 10, None, [1.5, True]], [{"$file": "x"}] * 5],
)
def test_the_size_is_the_json_size_of_the_list(results: list[Any]) -> None:
    pending = PendingCall(BoundLine.__new__(BoundLine), "Pass", 1, each=True)
    exact = len(json.dumps(results, ensure_ascii=False).encode())
    for count in range(len(results) + 1):  # measured as the passes return
        pending.results = results[:count]
        _over_cap(pending, 10**9)
    assert _over_cap(pending, exact) is None
    message = _over_cap(pending, exact - 1)
    assert message == (
        f"the results of this Each line are {exact} bytes, over max_output_bytes ({exact - 1}); "
        "return a File from each pass"
    )
