"""What a person sees of `skein config`: every setting, its value and where it comes from."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from skein.api.placing import ENVIRONMENT
from skein.cli.views import _dim, _headed, _text
from skein.look import Cell, Screen, table
from skein.look import out as output
from skein.look.screen import columns_of, one_line, plain

Row = Sequence[str | Cell]


def config(entries: Iterable[tuple[str, str | None, str]]) -> None:
    """`skein config`: address, value (None: it is missing) and source, by driver or service."""
    screen = output()
    groups: dict[str, list[Row]] = {}
    for address, value, source in entries:
        group, _, name = address.rpartition(".")
        shown = Cell.state("missing") if value is None else Cell(value)
        where = _source(address, source)
        # What somebody has set is plain: it is what a person looks for.
        cell = Cell(where) if where.startswith("from ") else _dim(where)
        groups.setdefault(group, []).append([name, shown, cell])
    every = [row for rows in groups.values() for row in rows]
    fits = _fitting(screen, every)
    # One table, so that the columns of all groups stand under each other.
    lines = iter(table(screen, fits, whole=(0,), indent=2))
    for group, rows in groups.items():
        screen.gap()
        if group:
            _headed(screen, group)
        for row in rows:
            if any(row is one for one in fits):
                screen.write(next(lines))
            else:
                screen.write("\n".join(_setting(screen, row)))


def _source(address: str, source: str) -> str:
    """Where a value comes from, in one form: `from drivers/mail.yaml` (a file in config/),
    `from skein.toml`, `from drivers.mail`, `from the environment`, or `default`."""
    kind, _, rest = address.partition(".")
    if source == "file":
        named = kind in ("drivers", "services")
        return f"from {kind}/{rest.partition('.')[0]}.yaml" if named else "from skein.toml"
    if source in ("env", ENVIRONMENT):
        return "from the environment"
    if source.startswith("["):
        return f"from {source}"
    base = source.removeprefix("from ")
    if base != source and kind == "drivers" and base != "skein.toml":
        return f"from drivers.{base}"
    return source


def _fitting(screen: Screen, rows: list[Row]) -> list[Row]:
    """The rows that have room beside each other; the widest ones go until the rest fits."""
    left = list(rows)
    while left and screen.width is not None:
        widths = [[columns_of(one_line(_text(cell))) for cell in row] for row in left]
        if sum(max(column) for column in zip(*widths, strict=True)) + 6 <= screen.width:
            break  # 6: the indent, and the space between three columns
        del left[max(range(len(left)), key=lambda i: sum(widths[i][1:]))]
    return left


def _setting(screen: Screen, row: Row) -> list[str]:
    """A setting with a long value: the value is whole, below its name."""
    name, value, source = map(_text, row)
    style, dim = (one.style if isinstance(one, Cell) else None for one in row[1:])
    lines = [f"    {screen.paint(line, style)}" for line in screen.wrap(value, 4, wide=True)]
    if columns_of(plain(lines[-1])) + 2 + columns_of(source) <= (screen.width or 0):
        lines[-1] += f"  {screen.paint(source, dim)}"
    else:
        lines.append(f"    {screen.paint(source, dim)}")
    return [f"  {name}", *lines]
