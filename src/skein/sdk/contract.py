"""Stable hashes of the step contract checked by a worker."""

import hashlib
import json

from skein.model.definitions import StepDef
from skein.model.serialize import to_json


def step_hash(step: StepDef) -> str:
    data = to_json(step)
    # Project overrides change scheduling, not the imported step's callable contract; the
    # details are for people.
    for field in ("id", "source_file", "needs", "default_needs", "timeout_s", "retry", "details"):
        data.pop(field, None)
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()
