"""Rewrite features from the syntax of 0.2.0 to that of 0.2.1 (docs/20 · From 0.2.0 to 0.2.1).

    uv run python scripts/migrate_features.py <path>...

`.feature` files are rewritten whole. In `.py` files only string literals that hold feature
text are changed (a string with `Feature:`, `Scenario:` or `Background:`, or one whose
lines are all lines of a scenario); Python code is never changed. In `.md` files only the
```gherkin blocks are changed. The script prints one line per changed file and one line per
place it could not convert (file, line, why), and exits 1 when there is any such place.
Running it twice changes nothing the second time. A `.py` file whose first lines hold
`# skein: no-migrate` is left alone (the tests of the parser keep the old syntax on purpose).
"""

from __future__ import annotations

import io
import re
import sys
import tokenize
from dataclasses import dataclass, field
from pathlib import Path

STEP_WORDS = {
    "Then": "THEN",
    "And": "AND",
    "But": "BUT",
    "Wait": "WAIT",
    "Watch": "WATCH",
    "When": "START",  # the trigger; every 0.2.0 `When` was a start line
}
OLD_LINE = re.compile(
    r"^(?P<indent> *)(?P<word>Feature:|Background:|Scenario:|Then|And|But|Wait|Watch|When|"
    r"Go to:|Run|Each|Return|Fail with|As:|Retry|Timeout|With|On|Keep going|In batches of|"
    r"In chunks of)(?P<rest>(?: .*)?|:.*)$"
)
HEADER = re.compile(r"^\s*(Feature:|Scenario:|Background:)")
FENCES = ('"""', '\\"\\"\\"')
ROUTE = re.compile(r"On (.+?) go to: (.+?)(?:, at most (\d+) times?)?")
COMPARE = re.compile(r"(\w+) (is not|is|<=|>=|<|>|contains) (.+)")
EACH = re.compile(r'Each (\w+) in (\{[^{}]*\}) run "(.+)"')
EACH_REF = re.compile(r"\{each\.(\w+)")


def snake(name: str) -> str:
    """The 0.2.0 default name of a call: the scenario name in snake_case."""
    name = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    return re.sub(r"\W+", "_", name).strip("_").lower()


@dataclass
class Report:
    """What could not be converted: (line, why)."""

    problems: list[tuple[int, str]] = field(default_factory=list)

    def add(self, line: int, why: str) -> None:
        self.problems.append((line, why))


def is_fence(text: str) -> bool:
    return text.strip() in FENCES


def convert_condition(text: str) -> str:
    if text == "fail":
        return "failed"
    found = COMPARE.fullmatch(text)
    if found:
        name, op, value = found.groups()
        return f"{name} {'!=' if op == 'is not' else '=' if op == 'is' else op} {value}"
    return text


def convert_lines(
    lines: list[str], report: Report, first_line: int = 1, strict: bool = True
) -> list[str]:
    """Convert the lines of a feature (or of a fragment of one). `strict` is false inside
    Python strings, where a line that starts with `Run` may be a message, not a feature."""
    each = _find_each(lines, report, first_line)
    out: list[str] = []
    in_doc = False
    i = 0
    while i < len(lines):
        text = lines[i]
        number = first_line + i
        i += 1
        if is_fence(text):
            in_doc = not in_doc
            out.append(text)
            continue
        found = None if in_doc else OLD_LINE.match(text)
        if found and number in each.consumed:
            continue  # moved to the RUN or the PER line
        if not found:
            out.append(_each_refs(text, each.variables))
            continue
        indent, word, rest = found["indent"], found["word"], found["rest"]
        if word in ("Feature:", "Background:", "Scenario:"):
            if word == "Scenario:":
                name = rest.strip()
                if name in each.outlines:
                    out.append(f"{indent}SCENARIO OUTLINE:{rest}")
                    continue
            out.append(f"{indent}{word.upper()}{rest}")
        elif word in STEP_WORDS:
            out.append(f"{indent}{STEP_WORDS[word]}{_each_refs(rest, each.variables)}")
        elif word == "Go to:":
            out.append(f"{indent}GO to [{rest.strip()}]")
        elif word == "Run":
            quoted = re.fullmatch(r' "(.+)"', rest)
            out.append(f"{indent}RUN [{quoted.group(1)}]" if quoted else text)
            if not quoted and strict:
                report.add(number, 'a Run line that is not Run "<scenario>"')
        elif word == "Return":
            out.append(f"{indent}RETURN{_each_refs(rest, each.variables)}")
        elif word == "Fail with":
            out.append(f"{indent}FAIL with{rest}")
        elif word == "As:":
            out.append(f"{indent}AS [{rest.strip()}]")
        elif word in ("Retry", "Timeout", "With"):
            out.append(f"{indent}{_retry(word, rest)}")
        elif word == "On":
            route = ROUTE.fullmatch(f"On{rest}")
            if not route:
                out.append(text)
                if " go to: " in text:
                    report.add(number, "an On line that is not On <condition> go to: <scenario>")
                continue
            condition, target, cap = route.groups()
            go = f"{indent}  GO to [{target}]" + (f" AT MOST {cap} TIMES" if cap else "")
            out += [f"{indent}ON [{convert_condition(condition)}]", go]
        elif word == "Each":
            out += each.lines.get(number, [text])
        else:  # Keep going, In batches of, In chunks of (not under an Each line)
            if word == "Keep going":
                out.append(text)
                report.add(number, "Keep going outside an Each line")
            else:
                out.append(f"{indent}{word.upper()}{rest}")
    return _add_per(out, each, report, first_line)


def _retry(word: str, rest: str) -> str:
    if word == "Retry":
        return "RETRY" + re.sub(r"^( \d+) times? every", r"\1 TIMES EVERY", rest)
    return f"{word.upper()}{rest}"


def _each_refs(text: str, variables: set[str]) -> str:
    return EACH_REF.sub(lambda m: "{" + m[1] if m[1] in variables else m[0], text)


@dataclass
class EachInfo:
    variables: set[str] = field(default_factory=set)
    outlines: dict[str, dict[str, str]] = field(default_factory=dict)  # scenario -> PER data
    lines: dict[int, list[str]] = field(default_factory=dict)  # Each line number -> new lines
    consumed: set[int] = field(default_factory=set)  # sub-lines moved to the PER line
    outline_ends: dict[str, list[str]] = field(default_factory=dict)


def _find_each(lines: list[str], report: Report, first_line: int) -> EachInfo:
    """Plan the change of every `Each` line: the `RUN`, and the `PER` of its scenario."""
    info = EachInfo()
    targets: dict[str, list[int]] = {}
    other_uses: dict[str, int] = {}
    in_doc = False
    for i, text in enumerate(lines):
        if is_fence(text):
            in_doc = not in_doc
            continue
        if in_doc:
            continue
        stripped = text.strip()
        found = EACH.fullmatch(stripped)
        if found:
            targets.setdefault(found[3], []).append(i)
            continue
        for pattern in (r'Run "(.+)"', r"Go to: (.+)", r".* go to: (.+?)(?:, at most \d+ times?)?"):
            use = re.fullmatch(pattern, stripped)
            if use:
                other_uses[use.group(1).strip()] = first_line + i
    for target, positions in targets.items():
        number = first_line + positions[0]
        if len(positions) > 1 or target in other_uses:
            for position in positions:
                report.add(
                    first_line + position,
                    f"the scenario {target!r} is run by an Each line and also elsewhere; "
                    "convert it by hand",
                )
            continue
        if f"Scenario: {target}" not in {line.strip() for line in lines}:
            report.add(number, f"the scenario {target!r} is not in this text; convert it by hand")
            continue
        i = positions[0]
        indent = len(lines[i]) - len(lines[i].lstrip(" "))
        var, ref, _ = EACH.fullmatch(lines[i].strip()).groups()  # type: ignore[union-attr]
        subs, j = [], i + 1
        while j < len(lines) and (
            not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip(" ")) > indent
        ):
            if lines[j].strip():
                subs.append(j)
            j += 1
        name, batch, chunk, keep = snake(target), None, None, False
        for k in subs:
            sub = lines[k].strip()
            sub_indent = len(lines[k]) - len(lines[k].lstrip(" "))
            if sub_indent != indent + 2:
                continue
            if sub.startswith("As: "):
                name = sub[4:].strip()
            elif sub.startswith("In batches of "):
                batch = sub
                info.consumed.add(first_line + k)
            elif sub.startswith("In chunks of "):
                chunk = sub
                info.consumed.add(first_line + k)
            elif sub == "Keep going":
                keep = True
                info.consumed.add(first_line + k)
        pad = " " * indent
        info.lines[number] = [f"{pad}RUN [{target}]", f"{pad}  AS [{name}]"]
        info.consumed.update(first_line + k for k in subs if lines[k].strip().startswith("As: "))
        info.variables.add(var)
        data = {"var": var, "ref": ref, "keep": "1" if keep else ""}
        if batch:
            data["batch"] = batch[len("In batches of ") :]
        if chunk:
            data["chunk"] = chunk[len("In chunks of ") :]
        info.outlines[target] = data
    return info


def _add_per(out: list[str], info: EachInfo, report: Report, first_line: int) -> list[str]:
    """Append `PER … IN …` and its sub-lines at the end of each outline."""
    if not info.outlines:
        return out
    result: list[str] = []
    i = 0
    while i < len(out):
        text = out[i]
        result.append(text)
        i += 1
        found = re.fullmatch(r"( *)SCENARIO OUTLINE: ?(.*)", text)
        if not found:
            continue
        indent, name = len(found[1]), found[2].strip()
        data = info.outlines.get(name)
        while i < len(out) and (
            not out[i].strip() or len(out[i]) - len(out[i].lstrip(" ")) > indent
        ):
            result.append(out[i])
            i += 1
        while result and not result[-1].strip():
            result.pop()
        if data is None:
            continue
        pad = " " * (indent + 2)
        result += ["", f"{pad}PER [{data['var']}] IN {data['ref']}"]
        if "batch" in data:
            result.append(f"{pad}  IN BATCHES OF {data['batch']}")
        if "chunk" in data:
            result.append(f"{pad}  IN CHUNKS OF {data['chunk']}")
        if not data["keep"]:
            result.append(f"{pad}  STOP ON FAILURE")
        result.append("")
    while result and not result[-1].strip() and out and out[-1].strip():
        result.pop()
    return result


def convert_text(text: str, report: Report, first_line: int = 1) -> str:
    """The text of a whole `.feature` file or a block of one."""
    trailing = text.endswith("\n")
    lines = text.split("\n")
    if trailing:
        lines.pop()
    converted = convert_lines(lines, report, first_line)
    return "\n".join(converted) + ("\n" if trailing else "")


# -- Python files -------------------------------------------------------------

_BODY = re.compile(r'^(?P<prefix>[A-Za-z]*)(?P<quote>"""|\'\'\'|"|\')(?P<body>.*)(?P=quote)$', re.S)
_SEPARATOR = re.compile(r"\\n|\n")
_LONE = re.compile(r"(Then|When|Wait|Watch) \S.*")


def _is_fragment(parts: list[str]) -> bool:
    lines = [part for part in parts if part.strip()]
    if not lines:
        return False
    if any(HEADER.match(line) for line in lines):
        return True
    return all(
        (m := OLD_LINE.match(line)) is not None
        and len(m["indent"]) >= 2
        and m["word"] not in ("Feature:", "Scenario:", "Background:")
        for line in lines
    )


def convert_python(source: str, report: Report) -> str:
    """Convert the feature text inside string literals; leave code alone."""
    out = source
    edits: list[tuple[int, int, str]] = []
    offsets = [0]
    for line in source.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    except (tokenize.TokenError, IndentationError, SyntaxError):
        return source
    fstring_depth = 0
    for token in tokens:
        if token.type == getattr(tokenize, "FSTRING_START", -1):
            fstring_depth += 1
        elif token.type == getattr(tokenize, "FSTRING_END", -1):
            fstring_depth -= 1
        elif token.type == getattr(tokenize, "FSTRING_MIDDLE", -1) and (
            HEADER.search(token.string) or "\\nScenario" in token.string
        ):
            report.add(token.start[0], "feature text inside an f-string; convert it by hand")
        if token.type != tokenize.STRING or fstring_depth:
            continue
        found = _BODY.match(token.string)
        if found is None or "f" in found["prefix"].lower() or "b" in found["prefix"].lower():
            if found is not None and HEADER.search(token.string):
                report.add(token.start[0], "feature text inside an f-string or bytes literal")
            continue
        body = found["body"]
        raw = "r" in found["prefix"].lower()
        pieces = re.split(f"({_SEPARATOR.pattern})", body) if not raw else [body]
        parts, separators = pieces[0::2], pieces[1::2]
        lone = _LONE.fullmatch(body) if found["quote"] in ('"', "'") else None
        if lone:
            converted = STEP_WORDS[body.split(" ", 1)[0]] + body[body.index(" ") :]
        elif not _is_fragment(parts):
            continue
        else:
            local = Report()
            lines = convert_lines(parts, local, token.start[0], strict=False)
            report.problems += local.problems
            if len(lines) == len(parts):
                converted = lines[0] + "".join(
                    sep + line for sep, line in zip(separators, lines[1:], strict=True)
                )
            elif separators:
                converted = separators[0].join(lines)
            else:
                report.add(token.start[0], "a one-line string needs more lines; convert by hand")
                continue
        if converted == body:
            continue
        start = (
            offsets[token.start[0] - 1]
            + token.start[1]
            + len(found["prefix"])
            + len(found["quote"])
        )
        edits.append((start, start + len(body), converted))
    for start, end, text in sorted(edits, reverse=True):
        out = out[:start] + text + out[end:]
    return out


# -- Markdown files -----------------------------------------------------------

_BLOCK = re.compile(r"^```gherkin\n(.*?)^```$", re.M | re.S)


def convert_markdown(source: str, report: Report) -> str:
    def block(found: re.Match[str]) -> str:
        line = source.count("\n", 0, found.start()) + 2
        local = Report()
        text = found.group(1)
        if text.lstrip().startswith("# invalid"):
            return found.group(0)
        converted = convert_text(text, local, line)
        report.problems += local.problems
        return "```gherkin\n" + converted + "```"

    return _BLOCK.sub(block, source)


# -- Files and folders --------------------------------------------------------


NO_MIGRATE = "# skein: no-migrate"


def migrate_file(path: Path) -> tuple[bool, Report]:
    report = Report()
    source = path.read_text(encoding="utf-8")
    if NO_MIGRATE in source[:400]:  # a file that keeps the old syntax on purpose
        return False, report
    if path.suffix == ".feature":
        converted = convert_text(source, report)
    elif path.suffix == ".py":
        converted = convert_python(source, report)
    elif path.suffix == ".md":
        converted = convert_markdown(source, report)
    else:
        return False, report
    if converted != source:
        path.write_text(converted, encoding="utf-8")
    return converted != source, report


def main(argv: list[str]) -> int:
    paths: list[Path] = []
    for argument in argv:
        root = Path(argument)
        paths += (
            [root]
            if root.is_file()
            else sorted(p for p in root.rglob("*") if p.is_file() and ".venv" not in p.parts)
        )
    failed = False
    for path in paths:
        if path.suffix not in (".feature", ".py", ".md"):
            continue
        changed, report = migrate_file(path)
        if changed:
            print(f"changed {path}")
        for line, why in report.problems:
            failed = True
            print(f"{path}:{line}: cannot convert: {why}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
