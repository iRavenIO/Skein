"""Parse logical lines into a Feature."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta

from skein.language.errors import SyntaxProblem, syntax
from skein.language.keywords import (
    CONTINUATIONS,
    CONTROL_SHAPES,
    KeywordTable,
    match_keyword,
    parse_condition,
    parse_control,
    parse_duration,
    parse_size,
)
from skein.language.lexer import RawLine, lex
from skein.language.references import check_references
from skein.model.binding import Reference
from skein.model.feature import (
    Background,
    Control,
    Each,
    Feature,
    Line,
    Location,
    RetrySpec,
    Return,
    Route,
    Run,
    Scenario,
    SubLines,
)
from skein.model.plan import Problem

CONTROL_BAD = "S020"
SUBLINE_UNKNOWN = "S030"
SUBLINE_TWICE = "S031"
DURATION_BAD = "S032"
KEEP_GOING_MISPLACED = "S033"
SUBLINE_MISPLACED = "S034"
DOC_TWICE = "S035"
ON_FAIL_TWICE = "S036"
WITH_TWICE = "S037"
SOURCE_SUBLINE_BAD = "S038"  # also the planner's: the sub-line does not fit the source
TAGS_MISPLACED = "S040"
INDENT_DEEP = "S050"
CONTINUATION_FIRST = "S060"
RETURN_NOT_LAST = "S061"
SCENARIO_TWICE = "S062"
FEATURE_MISSING = "S063"
BACKGROUND_TWICE = "S064"
BACKGROUND_LATE = "S065"
KEYWORD_MISSING = "S066"
TOP_LEVEL_EXTRA = "S067"
NAME_MISSING = "S068"

# Which lines a sub-line may stand under: the "Under" column of the sub-lines table in
# docs/04 (tests/unit/language/test_sublines.py keeps the two in step). `step` is any line
# without a control keyword; `Then`, `Wait`, `Run` and `Each` name that keyword.
SUBLINE_UNDER: dict[str, frozenset[str]] = {
    "As:": frozenset({"step", "Run", "Each"}),
    "Retry": frozenset({"Then", "Wait"}),
    "Timeout": frozenset({"Then", "Wait"}),
    "With": frozenset({"step"}),
    "On <code> go to:": frozenset({"Then", "Wait"}),
    "On fail go to:": frozenset({"Then", "Wait", "Run", "Each"}),
    "Keep going": frozenset({"Each"}),
    "In batches of": frozenset({"Each"}),
    "In chunks of": frozenset({"Each"}),
    '"""': frozenset({"step"}),
}

_ROUTE = re.compile(r"On (.+?) go to: (.+?)(?:, at most (\d+) times?)?")
_RETRY = re.compile(r"Retry (\d+) times? every (.+)")
_WITH = re.compile(r"With (\w+) = (\w+)")
_AS = re.compile(r"As: (\w+)")


@dataclass
class _Node:
    raw: RawLine
    children: list[_Node] = field(default_factory=list)


@dataclass
class _Parser:
    keywords: KeywordTable
    path: str
    problems: list[Problem] = field(default_factory=list)
    held: frozenset[str] = frozenset()

    def problem(self, code: str, message: str, loc: Location, hint: str | None = None) -> None:
        self.problems.append(syntax(code, message, loc, hint))

    # -- structure ---------------------------------------------------------------

    def tree(self, lines: list[RawLine]) -> list[_Node]:
        roots: list[_Node] = []
        stack: list[_Node] = []
        for raw in lines:
            while stack and stack[-1].raw.indent >= raw.indent:
                stack.pop()
            depth = stack[-1].raw.indent + 1 if stack else 0
            if raw.indent != depth:
                self.problem(
                    INDENT_DEEP,
                    "the line is indented deeper than the line above allows",
                    raw.location,
                    f"Indent it by {depth * 2} spaces.",
                )
                continue
            node = _Node(raw)
            (stack[-1].children if stack else roots).append(node)
            stack.append(node)
        return roots

    def feature(self, roots: list[_Node]) -> Feature | None:
        tags: tuple[str, ...] = ()
        feature: Feature | None = None
        for node in roots:
            raw = node.raw
            if raw.kind == "tags":
                tags += raw.tags
                continue
            if feature is None and raw.text.startswith("Feature:"):
                feature = self.feature_body(node, tags)
                tags = ()
                continue
            if feature is None:
                self.problem(
                    FEATURE_MISSING,
                    "a feature file starts with 'Feature: <name>'",
                    raw.location,
                    "Add a 'Feature:' line before everything else.",
                )
                return None
            self.problem(
                TOP_LEVEL_EXTRA,
                "only one Feature per file, and nothing outside it",
                raw.location,
                "Indent the line under the Feature, or move it to another file.",
            )
        if tags:
            self.dangling(roots[-1].raw.location)
        if feature is None and not roots:
            self.problem(FEATURE_MISSING, "the file is empty", Location(self.path, 1))
        return feature

    def feature_body(self, node: _Node, tags: tuple[str, ...]) -> Feature:
        name = node.raw.text[len("Feature:") :].strip()
        if not name:
            self.problem(NAME_MISSING, "the Feature has no name", node.raw.location)
        description: list[str] = []
        background: Background | None = None
        scenarios: list[Scenario] = []
        names: set[str] = set()
        pending: tuple[str, ...] = ()
        for child in node.children:
            raw = child.raw
            if raw.kind == "tags":
                pending += raw.tags
                continue
            if raw.text == "Background:" or raw.text.startswith("Background:"):
                if pending:
                    self.dangling(raw.location)
                    pending = ()
                if background is not None:
                    self.problem(BACKGROUND_TWICE, "a feature has one Background", raw.location)
                elif scenarios:
                    self.problem(
                        BACKGROUND_LATE,
                        "Background comes before the first Scenario",
                        raw.location,
                        "Move the Background block up.",
                    )
                else:
                    background = self.background(child)
                continue
            if raw.text.startswith("Scenario:"):
                scenario = self.scenario(child, pending)
                pending = ()
                if scenario.name in names:
                    self.problem(
                        SCENARIO_TWICE,
                        f"there is already a scenario named {scenario.name!r}",
                        raw.location,
                        "Give every scenario its own name.",
                    )
                names.add(scenario.name)
                scenarios.append(scenario)
                continue
            if background is None and not scenarios and not child.children and not pending:
                description.append(raw.text)
                continue
            self.problem(
                KEYWORD_MISSING,
                f"{raw.text!r} is not a Background or Scenario",
                raw.location,
                "Indent lines of a scenario under 'Scenario: <name>'.",
            )
        if pending:
            self.dangling(node.children[-1].raw.location)
        return Feature(
            name,
            "\n".join(description),
            tags,
            background or Background(),
            tuple(scenarios),
            node.raw.location,
        )

    def background(self, node: _Node) -> Background:
        watch: list[Line] = []
        on_fail: str | None = None
        previous: str | None = None
        pending: tuple[str, ...] = ()
        for child in node.children:
            raw = child.raw
            if raw.kind == "tags":
                pending += raw.tags
                continue
            if raw.kind != "line":
                self.dangling(raw.location)
                continue
            m = re.fullmatch(r"On fail go to: (.+)", raw.text)
            if m:
                if pending:
                    self.dangling(raw.location)
                    pending = ()
                if on_fail is not None:
                    self.problem(
                        ON_FAIL_TWICE,
                        "the Background has one 'On fail go to:'",
                        raw.location,
                        "Keep one global handler.",
                    )
                else:
                    on_fail = m.group(1).strip()
                continue
            line = self.line(child, previous, pending, first=previous is None)
            pending = ()
            previous = self.keyword_of(child, line, previous)
            if line is not None:
                watch.append(line)
        if pending:
            self.dangling(node.children[-1].raw.location)
        return Background(tuple(watch), on_fail, node.raw.location)

    def scenario(self, node: _Node, tags: tuple[str, ...]) -> Scenario:
        raw = node.raw
        name = raw.text[len("Scenario:") :].strip()
        if not name:
            self.problem(NAME_MISSING, "the Scenario has no name", raw.location)
        lines: list[Line] = []
        pending: tuple[str, ...] = ()
        previous: str | None = None
        for child in node.children:
            if child.raw.kind == "tags":
                pending += child.raw.tags
                continue
            if child.raw.kind == "doc":
                self.problem(
                    SUBLINE_UNKNOWN,
                    "a doc string belongs under a step line",
                    child.raw.location,
                    "Indent it one level under the line it belongs to.",
                )
                continue
            line = self.line(child, previous, pending, first=previous is None)
            pending = ()
            previous = self.keyword_of(child, line, previous)
            if line is not None:
                lines.append(line)
        if pending:
            self.dangling(node.children[-1].raw.location)
        for line in lines[:-1]:
            if isinstance(line.control, Return):
                self.problem(
                    RETURN_NOT_LAST,
                    "Return is only allowed as the last line of a scenario",
                    line.location,
                    "Move Return to the end, or remove the lines after it.",
                )
        return Scenario(name, tags, tuple(lines), raw.location)

    def dangling(self, loc: Location) -> None:
        self.problem(
            TAGS_MISPLACED,
            "tags belong directly above a Feature, a Scenario or a line",
            loc,
        )

    # -- lines -------------------------------------------------------------------

    def keyword_of(self, node: _Node, line: Line | None, previous: str | None) -> str | None:
        """The keyword an `And` or `But` below this line repeats. A line that did not parse
        still has its keyword; a line without one leaves the keyword above in force."""
        if line is not None:
            return line.keyword
        found = match_keyword(node.raw.text, self.keywords)
        if found is None or found[0] in CONTINUATIONS:
            return previous
        return found[0]

    def line(
        self, node: _Node, previous: str | None, tags: tuple[str, ...], first: bool
    ) -> Line | None:
        raw = node.raw
        found = match_keyword(raw.text, self.keywords)
        if found is None:
            self.problem(
                KEYWORD_MISSING,
                f"{raw.text!r} does not start with a keyword",
                raw.location,
                "Start the line with one of: " + ", ".join(sorted(self.keywords)) + ".",
            )
            return None
        written, rest = found
        keyword = written
        if written in CONTINUATIONS:
            if first or previous is None:
                self.problem(
                    CONTINUATION_FIRST,
                    f"{written} repeats the keyword above, but there is no line above",
                    raw.location,
                    "Start the block with When, Then, Wait or Watch.",
                )
                return None
            keyword = previous
        kind = self.keywords[keyword]
        control = self.control(keyword, rest, raw.location)
        if control is None and keyword in CONTROL_SHAPES:
            return None
        if control is None:
            for p in check_references(rest, _rest_location(raw, written)):
                self.problems.append(p)
        sublines = self.sublines(node, control, keyword)
        return Line(keyword, written, kind, rest, control, sublines, tags, raw.location)

    def control(self, keyword: str, rest: str, loc: Location) -> Control | None:
        shape = CONTROL_SHAPES.get(keyword)
        if shape is None:
            return None
        control = parse_control(keyword, rest)
        if control is None:
            self.problem(CONTROL_BAD, f"this {keyword} line is not well formed", loc, shape)
        return control

    def sublines(self, node: _Node, control: Control | None, keyword: str = "") -> SubLines:
        values: dict[str, object] = {}
        routes: list[Route] = []
        with_drivers: dict[str, str] = {}
        self.held = _held(control, keyword)
        for child in node.children:
            raw = child.raw
            for deeper in child.children:
                self.problem(
                    INDENT_DEEP,
                    "a sub-line cannot have lines under it",
                    deeper.raw.location,
                )
            if raw.kind == "doc":
                if self.allowed('"""', raw):
                    if "doc_string" in values:
                        self.problem(
                            DOC_TWICE,
                            "a line has one doc string",
                            raw.location,
                            "Merge the two doc strings or remove one.",
                        )
                    else:
                        values["doc_string"] = raw.text
                continue
            if raw.kind == "tags":
                self.dangling(raw.location)
                continue
            self.subline(raw, control, values, routes, with_drivers)
        retry, timeout = values.get("retry"), values.get("timeout")
        return SubLines(
            as_name=_opt_str(values.get("as_name")),
            retry=retry if isinstance(retry, RetrySpec) else None,
            timeout=timeout if isinstance(timeout, timedelta) else None,
            with_drivers=with_drivers,
            routes=tuple(routes),
            on_fail=_opt_str(values.get("on_fail")),
            keep_going=values.get("keep_going") is True,
            doc_string=_opt_str(values.get("doc_string")),
            batch=_opt_int(values.get("batch")),
            chunk=_opt_int(values.get("chunk")),
        )

    def subline(
        self,
        raw: RawLine,
        control: Control | None,
        values: dict[str, object],
        routes: list[Route],
        with_drivers: dict[str, str],
    ) -> None:
        text, loc = raw.text, raw.location
        if m := _AS.fullmatch(text):
            if self.allowed("As:", raw):
                self.set_once(values, "as_name", m.group(1), raw)
        elif m := _RETRY.fullmatch(text):
            every = self.duration(m.group(2), loc)
            if every is not None and self.allowed("Retry", raw):
                self.set_once(values, "retry", RetrySpec(int(m.group(1)), every), raw)
        elif text.startswith("Timeout "):
            timeout = self.duration(text[len("Timeout ") :], loc)
            if timeout is not None and self.allowed("Timeout", raw):
                self.set_once(values, "timeout", timeout, raw)
        elif m := _WITH.fullmatch(text):
            if self.allowed("With", raw):
                if m.group(1) in with_drivers:
                    self.problem(
                        WITH_TWICE,
                        f"With is given twice for the driver {m.group(1)!r}",
                        loc,
                        "Keep one binding per driver.",
                    )
                else:
                    with_drivers[m.group(1)] = m.group(2)
        elif text == "Keep going":
            if not isinstance(control, Each):
                self.problem(KEEP_GOING_MISPLACED, "Keep going belongs under an Each line", loc)
            else:
                self.set_once(values, "keep_going", True, raw)
        elif text.startswith(("In batches of ", "In chunks of ")):
            self.pass_size(raw, values)
        elif m := _ROUTE.fullmatch(text):
            condition, target, cap = m.group(1), m.group(2).strip(), m.group(3)
            if condition == "fail":
                if cap is not None:
                    self.problem(
                        SUBLINE_UNKNOWN, "On fail go to: cannot carry 'at most N times'", loc
                    )
                if self.allowed("On fail go to:", raw):
                    self.set_once(values, "on_fail", target, raw)
            else:
                parsed = parse_condition(condition)
                if parsed is None:
                    self.problem(
                        SUBLINE_UNKNOWN,
                        f"{condition!r} is not a code or an output test",
                        loc,
                        "Write 'On <code> go to: S' or 'On <output> <op> <value> go to: S'; "
                        "<op> is is, is not, <, <=, >, >= or contains.",
                    )
                else:
                    # Kept even when misplaced, so the planner also reports P026.
                    self.allowed("On <code> go to:", raw)
                    routes.append(Route(parsed, target, int(cap) if cap else None, loc))
        else:
            self.problem(
                SUBLINE_UNKNOWN,
                f"{text!r} is not a sub-line",
                loc,
                "Sub-lines are As:, Retry, Timeout, With, On ... go to:, Keep going, "
                'In batches of, In chunks of, or a """ doc string.',
            )

    def pass_size(self, raw: RawLine, values: dict[str, object]) -> None:
        """`In batches of <n>` (rows) or `In chunks of <size>` (bytes) under an Each line."""
        batches = raw.text.startswith("In batches of ")
        name = "In batches of" if batches else "In chunks of"
        if not self.allowed(name, raw):
            return
        rest = raw.text[len(name) + 1 :].strip()
        if batches:
            value = int(rest) if re.fullmatch(r"\d+", rest) else None
            hint = "Write a whole number of rows of 1 or more, for example 'In batches of 500'."
        else:
            value = parse_size(rest)
            hint = "Write a size above 0 in B, KB, MB or GB, for example 'In chunks of 64 MB'."
        if not value:
            self.problem(
                SOURCE_SUBLINE_BAD, f"{rest!r} is not a size for {name}", raw.location, hint
            )
            return
        self.set_once(values, "batch" if batches else "chunk", value, raw)

    def allowed(self, subline: str, raw: RawLine) -> bool:
        """Report a sub-line that stands under a keyword it does not belong to."""
        if self.held & SUBLINE_UNDER[subline]:
            return True
        word = subline if subline != "On <code> go to:" else "On ... go to:"
        under = ", ".join(sorted(SUBLINE_UNDER[subline]))
        self.problem(
            SUBLINE_MISPLACED,
            f"{word} cannot stand under this line",
            raw.location,
            f"It belongs under: {under} (step means any step line).",
        )
        return False

    def set_once(self, values: dict[str, object], key: str, value: object, raw: RawLine) -> None:
        if key in values:
            self.problem(
                SUBLINE_TWICE,
                f"{(raw.text.split(':')[0].split() or ['this'])[0]!r} is given twice for this line",
                raw.location,
            )
            return
        values[key] = value

    def duration(self, text: str, loc: Location) -> timedelta | None:
        value = parse_duration(text)
        if value is None:
            self.problem(
                DURATION_BAD,
                f"{text!r} is not a duration",
                loc,
                "Write a number and a unit: ms, s, min, h or d, for example '10 s'.",
            )
        return value


def _held(control: Control | None, keyword: str) -> frozenset[str]:
    """The names a line answers to in SUBLINE_UNDER."""
    if control is None:
        return frozenset({"step", keyword})
    if isinstance(control, Each):
        return frozenset({"Each"})
    if isinstance(control, Run):
        return frozenset({"Run"})
    return frozenset()


def _opt_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _opt_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _rest_location(raw: RawLine, keyword: str) -> Location:
    loc = raw.location
    return Location(loc.file, loc.line, loc.column + len(keyword) + 1)


def parse(
    text: str, keywords: KeywordTable, path: str = "<string>"
) -> tuple[Feature | None, list[Problem]]:
    """Parse a feature. Every problem is collected; the feature is None only if none was found."""
    lines, lex_problems = lex(text, path)
    parser = _Parser(dict(keywords), path)
    parser.problems.extend(lex_problems)
    feature = parser.feature(parser.tree(lines))
    problems = sorted(
        parser.problems,
        key=lambda p: (p.location.line, p.location.column) if p.location else (0, 0),
    )
    return feature, problems


__all__ = ["KeywordTable", "Reference", "SyntaxProblem", "parse", "parse_duration"]
