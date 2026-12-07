"""Write context snapshots per frame."""

import json

from skein.model.context import RunContext
from skein.model.serialize import to_json
from skein.storage.layout import RunLayout


def write_snapshot(layout: RunLayout, ctx: RunContext) -> str:
    path = layout.context_snapshot(ctx.frame)
    assert layout.store is not None
    layout.store.write_bytes(path, (json.dumps(to_json(ctx), ensure_ascii=False) + "\n").encode())
    return path
