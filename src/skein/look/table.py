"""Lines whose columns stand under each other."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from skein.look.screen import STATES, Part, Screen, columns_of, cut, fold, one_line

GAP = "  "
LEAST = 6  # columns that are left of a value when the terminal is narrow
READABLE = 20  # columns in which a sentence that goes on below itself can be read


@dataclass(frozen=True)
class Cell:
    """A value of a table and its style. `labels`: the parts of a value without a style that are
    dim, such as the names of what a line returned."""

    text: str
    style: str | None = None
    labels: tuple[Part, ...] = ()

    @classmethod
    def state(cls, word: str, more: str = "") -> Cell:
        """The word of a state in its colour, and what is said beside it."""
        return cls(f"{word} {more}".rstrip(), STATES.get(word))


def table(
    screen: Screen,
    rows: Sequence[Sequence[str | Cell]],
    heads: Sequence[str] = (),
    whole: Collection[int] = (),
    indent: int = 0,
    right: Collection[int] = (),
    least: Mapping[int, int] | None = None,
    wraps: int | None = None,
) -> list[str]:
    """The rows as lines. In a terminal the widest columns are cut until a row fits; the columns
    in `whole`, such as an id that a person copies, are cut last. Elsewhere nothing is cut. The
    columns in `right` hold times and numbers: they end at the same place. `least` is how wide a
    column is even when its values are shorter. The values of the column `wraps` say what a row is
    about: they are never cut and go on below themselves, and the other columns stay whole."""
    all_rows = [[Cell(head, "head") for head in heads]] if heads else []
    all_rows += [[c if isinstance(c, Cell) else Cell(c) for c in row] for row in rows]
    if not all_rows:
        return []
    clean = [[one_line(cell.text) for cell in row] for row in all_rows]
    count = max(map(len, clean))
    floor = least or {}
    widths = [max((columns_of(r[i]) for r in clean if i < len(r)), default=0) for i in range(count)]
    widths = [max(width, floor.get(i, 0)) for i, width in enumerate(widths)]
    if screen.width is not None:
        room = screen.width - indent - len(GAP) * (count - 1)
        if wraps is not None:
            left = room - sum(widths) + widths[wraps]
            widths[wraps] = min(widths[wraps], max(left, READABLE))
        _shrink(widths, room, {*whole, *([] if wraps is None else [wraps])})
    lines = []
    for row, texts in zip(all_rows, clean, strict=True):
        line = " " * indent
        more: list[str] = []
        for index, (cell, text) in enumerate(zip(row, texts, strict=True)):
            shown = [cut(text, widths[index])]
            if index == wraps and screen.width is not None:
                shown = fold(text, widths[index])
            word = shown[0] = shown[0].rstrip()  # the space behind it has no style
            space = " " * (widths[index] - columns_of(word))
            if cell.labels:
                painted, *below = screen.dim_parts(
                    shown, text if index == wraps else word, cell.labels
                )
            else:
                painted, *below = (screen.paint(part, cell.style) for part in shown)
            more += below
            line += space + painted if index in right else painted + space
            if index < len(row) - 1:
                line += GAP
        lines.append(line.rstrip())
        if wraps is not None:
            before = " " * (indent + sum(widths[:wraps]) + len(GAP) * wraps)
            lines[-1] = "\n".join([lines[-1], *(before + part for part in more)])
    return lines


def _shrink(widths: list[int], room: int, whole: set[int]) -> None:
    for chosen in ([i for i in range(len(widths)) if i not in whole], list(range(len(widths)))):
        while sum(widths) > room:
            widest = max(chosen, key=lambda i: widths[i], default=None)
            if widest is None or widths[widest] <= LEAST:
                break
            widths[widest] -= 1
