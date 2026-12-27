"""The text of docstrings as a page shows it, much of it written by the maker of a service."""

from __future__ import annotations

import inspect
import re

# A link to a place of the maker's own site leads nowhere from a page of a repository.
DEAD_LINK = re.compile(r"\[([^\]\n]*)\]\((?!https?://|mailto:|#)[^()\s]*(?:\s+\"[^\"\n]*\")?\)")
VERSION = re.compile(r", version ([^\n]*)\.$")
NUMBER = re.compile(r"\d+(\.\d+)*")


def doc(thing: object) -> str:
    """The docstring, without dead links, and without a version that is not a plain number."""
    text = DEAD_LINK.sub(r"\1", inspect.getdoc(thing) or "")
    first, mark, rest = text.partition("\n\n")
    found = VERSION.search(first)
    if found and not NUMBER.fullmatch(found[1]):
        first = first[: found.start()] + "."
    return first + mark + rest
