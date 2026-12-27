"""`skein migrate with` and `skein migrate requires`: the sub-lines of 0.7.0 (docs/11).

Both change the text of flows: flow files, code blocks of Markdown, strings of Python."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from skein import look
from skein.api import Skein
from skein.api.naming import OLD_SUFFIX
from skein.cli.common import changed
from skein.cli.migrate import git_files, project_of, python_parts, rewrite, texts_of
from skein.language.parser import parse
from skein.look.say import done as result
from skein.model.definitions import StepDef
from skein.model.feature import FEATURE_SUFFIX
from skein.model.plan import Problem
from skein.planner.match import match_line
from skein.planner.withs import choose
from skein.registry import Registry

OLD_WITH = re.compile(r"(\s*)WITH (\w+) = (\w+)(\s*)")
TAGS = re.compile(r"\s*@\S+(?:\s+@\S+)*\s*")
STEP = re.compile(r"(\s*)(GIVEN|WHEN|THEN|AND|BUT|WAIT|WATCH|START)\b\s*(.*)")
TITLE = re.compile(r"(\s*)(?:FLOW|FEATURE|SCENARIO|SCENARIO OUTLINE):.*")
FENCE = re.compile(r"(?ms)^([ \t]*)(```+|~~~+)[^\n]*\n.*?^\1\2")
QUOTES = re.compile(r"(?s)([a-zA-Z]*)(\"\"\"|\'\'\'|\"|\')(.*)\2")

Change = Callable[[list[str], int, list[str]], list[str]]


@dataclass
class _Block:
    """A step line and its old `WITH` lines."""

    step: str | None = None
    number: int = 0
    withs: list[tuple[int, re.Match[str]]] = field(default_factory=list)


def with_binding(project: str | None) -> int:
    """`WITH <driver> = <binding>` to `WITH [<binding>]`."""
    root, _, _ = project_of(project)
    registry = _registry(root)

    def change(lines: list[str], first: int, left: list[str]) -> list[str]:
        out = list(lines)
        for block in _blocks(lines):
            chosen = {found[2]: found[3] for _, found in block.withs}
            wrong = _unclear(block, chosen, registry)
            for number, found in block.withs:
                if wrong is None:
                    out[number] = f"{found[1]}WITH [{found[3]}]{found[4]}"
            if wrong is not None:
                left.append(f"{first + block.withs[0][0]}: {wrong}")
        return out

    return _run(project, change)


def requires(project: str | None) -> int:
    """`@needs:<tag>` above a line to `REQUIRES [<tag>]` under it."""
    return _run(project, _requires)


def _registry(root: Path) -> Registry | None:
    """The steps and drivers of the project, or None when it does not load."""
    try:
        return Skein(root).registry
    except Exception:  # the project of an older skein; its texts are changed all the same
        return None


def _run(project: str | None, change: Change) -> int:
    root, _, store = project_of(project)
    left: list[str] = []
    done = []
    for file in texts_of(root, git_files(root), store, set()):
        if file.suffix not in (FEATURE_SUFFIX, OLD_SUFFIX, ".py", ".md"):
            continue
        found: list[str] = []
        done.append(rewrite(file, _in_file(file, change, found), root))
        numbered = sorted(found, key=lambda text: int(text.split(":")[0]))
        left += [f"{file.relative_to(root).as_posix()}:{text}" for text in numbered]
    for text in left:
        look.failure(
            f"not changed: {text}",
            "The command changes only what has one meaning.",
            "Change this line by hand, as docs/20 shows.",
        )
    if not any(done) and not left:
        result("ok", "nothing to do: the project has the forms of today")
    changed(sum(done), len(left))
    return 2 if left else 0


def _in_file(file: Path, change: Change, left: list[str]) -> Callable[[str], str]:
    def lines(text: str, first: int, end: str = "\n") -> str:
        return end.join(change(text.split(end), first, left))

    def string(part: str, line: int) -> str:
        """A Python string: in one with single quotes, a line ends with a written `\\n`."""
        if part.startswith("#"):
            return part
        quoted = QUOTES.fullmatch(part)
        body = quoted[3] if quoted else part  # else a piece of an f-string
        more: list[str] = []
        end = "\n" if "\n" in body else "\\n"
        new = end.join(change(body.split(end), line, more))
        # The lines written in one string all stand on the line of the string.
        left.extend(f"{line}:{text.split(':', 1)[1]}" if end != "\n" else text for text in more)
        return part[: quoted.start(3)] + new + part[quoted.end(3) :] if quoted else new

    def whole(text: str) -> str:
        if file.suffix == ".py":
            return python_parts(text, string)
        if file.suffix == ".md":
            return FENCE.sub(lambda m: lines(m[0], 1 + text.count("\n", 0, m.start())), text)
        return lines(text, 1)

    return whole


def _blocks(lines: list[str]) -> list[_Block]:
    found: list[_Block] = []
    current = _Block()
    primary = "THEN"
    for number, line in enumerate(lines):
        old = OLD_WITH.fullmatch(line)
        if old is not None:
            if not current.withs:
                found.append(current)
            current.withs.append((number, old))
            continue
        step = STEP.fullmatch(line)
        if step is not None:
            primary = primary if step[2] in ("AND", "BUT") else step[2]
            current = _Block(f"{primary} {step[3]}", number)
        elif TITLE.fullmatch(line):
            current = _Block()
    return found


def _unclear(block: _Block, chosen: Mapping[str, str], registry: Registry | None) -> str | None:
    """Why the new form would not say what the old lines say, or None."""
    step = _step(block.step, registry)
    using = "a WITH line needs a `using` sentence of the step to say which gets which"
    if step is not None and registry is not None:
        if any(name not in registry.contracts for name in chosen.values()):
            return None if len(chosen) == 1 else f"the step {step.name} has bindings not known here"
        text = "".join(f"    WITH [{name}]\n" for name in chosen.values())
        feature, _ = parse(f"FLOW: F\n  {block.step}\n{text}", registry.keyword_table())
        if feature is None or feature.root is None:
            return None
        found, problems = choose(feature.root.lines[0], step, registry.contracts)
        if problems or found != dict(chosen):
            return f"the step {step.name} has more than one driver of one contract; {using}"
        return None
    if len(block.withs) == 1:
        return None
    contracts = registry.contracts if registry is not None else {}
    names = [contracts[name].name if name in contracts else "" for name in chosen.values()]
    if "" in names or len(set(names)) < len(names):
        return f"two WITH lines under {block.step or 'one line'!r}, a step not known here; {using}"
    return None


def _step(text: str | None, registry: Registry | None) -> StepDef | None:
    if text is None or registry is None:
        return None
    feature, _ = parse(f"FLOW: F\n  {text}\n", registry.keyword_table())
    if feature is None or feature.root is None or not feature.root.lines:
        return None
    line = feature.root.lines[0]
    if line.control is not None:
        return None
    found = match_line(line, registry.sources, registry.known_contracts)
    return None if found is None or isinstance(found, Problem) else found


def _requires(lines: list[str], first: int, left: list[str]) -> list[str]:
    out: dict[int, list[str]] = {}
    pending: list[int] = []  # tag lines that wait for the line below them
    for number, line in enumerate(lines):
        out[number] = [line]
        if TAGS.fullmatch(line):
            pending.append(number)
            continue
        if not pending or not line.strip() or line.lstrip().startswith("#"):
            continue
        tags = [tag for above in pending for tag in lines[above].split()]
        head = STEP.fullmatch(line) or TITLE.fullmatch(line)
        if head is not None and all(re.fullmatch(r"@needs:\S+", tag) for tag in tags):
            below = next((text for text in lines[number + 1 :] if text.strip()), "")
            deeper = below[: len(below) - len(below.lstrip())]
            indent = deeper if len(deeper) > len(head[1]) else f"{head[1]}  "
            names = dict.fromkeys(tag.removeprefix("@needs:") for tag in tags)
            end = "\r" if line.endswith("\r") else ""
            out[number].append(
                indent + "REQUIRES " + " AND ".join(f"[{name}]" for name in names) + end
            )
            out.update({above: [] for above in pending})
            pending = []
        else:
            _keep(pending, lines, first, left, "it stands above no FLOW, scenario or step line")
            pending = []
    _keep(pending, lines, first, left, "no line stands below it")
    return [text for number in sorted(out) for text in out[number]]


def _keep(pending: list[int], lines: list[str], first: int, left: list[str], why: str) -> None:
    for number in pending:
        if "@needs:" in lines[number]:
            left.append(f"{first + number}: {lines[number].strip()}: {why}")
