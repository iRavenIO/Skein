"""Where the source of a step is (docs/11 · `skein list steps --json`), for an editor."""

from __future__ import annotations

import inspect
import sys
from pathlib import Path
from typing import Any

from skein.model.origin import inside
from skein.sdk.step import Step


def place_of(step_id: str, root: str | Path) -> dict[str, Any]:
    """`file` and `line` of the function or class of a loaded step. The file is relative to the
    project, or absolute for an installed package; both are None when they cannot be known."""
    module, _, name = step_id.partition(":")
    cls = next(
        (
            value
            for value in list(vars(sys.modules[module]).values() if module in sys.modules else ())
            if isinstance(value, type) and issubclass(value, Step) and value.__qualname__ == name
        ),
        None,
    )
    found = _source(cls) if cls is not None else None
    if found is None:
        return {"file": None, "line": None}
    file, line = found
    shown = inside(Path(file), Path(root).absolute())
    if shown is None or "site-packages" in Path(shown).parts:
        shown = str(Path(file).absolute())
    return {"file": shown, "line": line}


def _source(cls: type[Step]) -> tuple[str, int] | None:
    """A decorator of the person is followed to the function it wraps."""
    try:
        if "fn" in cls.__dict__:  # made by `@then` and the like
            function = inspect.unwrap(cls.__dict__["fn"].__func__)
            file, line = inspect.getsourcefile(function), function.__code__.co_firstlineno
        else:
            file, line = inspect.getsourcefile(cls), inspect.getsourcelines(cls)[1]
    except (AttributeError, OSError, TypeError, ValueError):
        return None
    return (file, line) if file else None
