"""A driver page that is too long to be shown becomes an index and a page for each group.

The groups are those of the list in the docstring of the contract, `- group: name, name`.
Long names may begin on the next line. A capability that no line names is in the group `other`.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

LIMIT = 400_000  # bytes: GitHub does not show a much longer file as Markdown
ITEM = re.compile(r"^- (.+):[ \n](.*(?:\n  .*)*)$", re.MULTILINE)


def groups(description: str, names: Sequence[str]) -> tuple[dict[str, list[str]], str]:
    """The capabilities of each group, and the description without the lines that list them."""
    known = set(names)
    found: dict[str, list[str]] = {}
    taken: set[str] = set()

    def take(item: re.Match[str]) -> str:
        listed = [n.strip() for n in item[2].split(",") if n.strip()]
        if not listed or not known.issuperset(listed):
            return item[0]
        found.setdefault(item[1], []).extend(n for n in listed if n not in taken)
        taken.update(listed)
        return ""

    rest = re.sub(r"\n{3,}", "\n\n", ITEM.sub(take, description)).strip()
    other = [n for n in names if n not in taken]
    if other:
        found.setdefault("other", []).extend(other)
    return {group: listed for group, listed in found.items() if listed}, rest


def _size(text: str) -> int:
    return len(text.encode())


def parts(
    page: str, title: str, found: dict[str, list[str]], blocks: dict[str, str]
) -> tuple[dict[str, str], list[str]]:
    """The pages of the groups, and the lines of the index that lead to them."""
    stem = page.removesuffix(".md")
    pages: dict[str, str] = {}
    lines: list[str] = []
    for group, names in found.items():
        slug = re.sub(r"[^a-z0-9]+", "-", group.lower()).strip("-") or "group"
        head = f"# {title}: {group}\n\n[All groups]({page})\n\n## Capabilities\n\n"
        chunks: list[list[str]] = [[]]
        size = _size(head)
        for name in names:
            length = _size(blocks[name]) + 1
            if chunks[-1] and size + length > LIMIT:
                chunks.append([])
                size = _size(head)
            chunks[-1].append(name)
            size += length
        for chunk in chunks:
            number, target = 1, f"{stem}--{slug}.md"
            while target in pages:
                number += 1
                target = f"{stem}--{slug}-{number}.md"
            pages[target] = head + "\n".join(blocks[n] for n in chunk).rstrip("\n") + "\n"
            label = group if number == 1 else f"{group} {number}"
            lines.append(f"- [{label}]({target}): {', '.join(f'`{n}`' for n in chunk)}")
    return pages, lines
