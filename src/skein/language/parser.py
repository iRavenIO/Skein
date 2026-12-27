"""Parse logical lines into a Flow (docs/20)."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta

from skein.language.errors import SyntaxProblem, syntax
from skein.language.keywords import (
    CONTINUATIONS,
    CONTROL_KEYWORDS,
    NAMED_RETURN,
    SHAPES,
    SOFT_KEYWORDS,
    STRUCTURE_KEYWORDS,
    KeywordTable,
    match_words,
    miscased,
    parse_condition,
    parse_duration,
    parse_marks,
    parse_size,
    split_cap,
)
from skein.language.lexer import RawLine, lex
from skein.language.marks import (
    MARKS_BAD,
    BadMarks,
    read_call,
    read_needs,
    read_once,
    read_requires,
    read_serve,
    read_with,
)
from skein.language.references import PLACEHOLDER_RE, check_references, split_literal_and_refs
from skein.model.binding import Cell, Literal, Reference, Table, Template
from skein.model.feature import (
    ROOT,
    Background,
    Control,
    Fail,
    Feature,
    Given,
    GoTo,
    Line,
    Location,
    Needs,
    Once,
    Per,
    Requires,
    RetrySpec,
    Return,
    Route,
    Run,
    Scenario,
    Serve,
    SubLines,
    With,
    scenarios_of,
)
from skein.model.plan import Problem

CONTROL_BAD = "S020"
SUBLINE_UNKNOWN = "S030"
SUBLINE_TWICE = "S031"
DURATION_BAD = "S032"
SUBLINE_MISPLACED = "S034"
DOC_TWICE = "S035"
ON_FAIL_TWICE = "S036"
SOURCE_SUBLINE_BAD = "S038"  # also the planner's: the sub-line does not fit the source
TAGS_OLD = "S040"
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
KEYWORD_CASE = "S069"
CONTINUATION_BAD = "S071"
ROOT_LATE = "S072"
NAME_BAD = "S073"
ON_GO_BAD = "S074"
CONDITION_BAD = "S075"
PER_BAD = "S076"
TABLE_ROW_BAD = "S077"
DOC_AND_TABLE = "S078"
RETURN_NAME_TWICE = "S079"
SCENARIO_END_BAD = "S080"
PARALLEL_BAD = "S081"
OTHERWISE_BAD = "S082"

# Which lines a sub-line may stand under: the "Under" column of the sub-lines table in
# docs/20 (tests/unit/language/test_sublines.py keeps the two in step). `step` is any step
# line; `THEN`, `WAIT` and `RUN` name the kind or keyword: `THEN` is every task line
# (`GIVEN`, `WHEN`, `THEN`).
SUBLINE_UNDER: dict[str, frozenset[str]] = {
    "AS": frozenset({"step", "RUN"}),
    "ON": frozenset({"step", "RUN"}),  # under RUN only with [failed]
    "RETRY": frozenset({"THEN", "WAIT", "OTHERWISE"}),
    "TIMEOUT": frozenset({"THEN", "WAIT", "OTHERWISE"}),
    "WITH": frozenset({"step", "OTHERWISE"}),
    "ONCE": frozenset({"THEN"}),
    "REQUIRES": frozenset({"step"}),
    "OTHERWISE": frozenset({"THEN", "WAIT", "RUN"}),
    '"""': frozenset({"step"}),
    "|": frozenset({"step"}),
}
PER_SUBLINES = (
    "IN BATCHES OF",
    "IN CHUNKS OF",
    "IN PARALLEL",
    "SAMPLE",
    "STOP ON FAILURE",
    "ALLOW",
)
SCENARIO_END = ("IN PARALLEL", "AFTER")
Marked = With | Once | Requires | Needs | Serve
SCENARIO_HEAD = ("NEEDS", "ONCE", "REQUIRES")  # under the title, before the first line
LAST_WORDS = (*SCENARIO_END, "PER")
_KIND_NAMES = {"task": "THEN", "wait": "WAIT", "start": "START", "watch": "WATCH"}

_RETRY = re.compile(r"(\d+) TIMES EVERY (.+)")
_ALLOW = re.compile(r"\{(\d+|(\d+(?:\.\d+)?)%)\} FAILURES")


def _allowance(rest: str) -> str | None:
    """`3` or `5%` from the text after ALLOW: a whole number, or 0 to 100 percent."""
    found = _ALLOW.fullmatch(rest)
    if found is None or (found[2] is not None and float(found[2]) > 100):
        return None
    return found[1]


def _blank(found: re.Match[str]) -> str:
    return " " * len(found[0])


def _mark(found: re.Match[str]) -> str:
    return found[0][0] if len(found[0]) > 1 else ""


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
        if code == KEYWORD_CASE and any(
            p.code == code and p.location == loc for p in self.problems
        ):
            return  # a line is read more than once; its keyword is reported once
        self.problems.append(syntax(code, message, loc, hint))

    def every(self) -> tuple[str, ...]:
        return (
            *self.keywords,
            *CONTINUATIONS,
            *STRUCTURE_KEYWORDS,
            *SOFT_KEYWORDS,
        )

    def read(self, raw: RawLine, lowercase_is_text: bool = False) -> tuple[str, str] | None:
        """The keyword a line starts with and the rest of the line. A keyword written in other
        letters is S069, and is read as the keyword so that the rest of the file still parses."""
        found = match_words(raw.text, self.every())
        if found is not None:
            return found
        wrong = miscased(raw.text, self.keywords, lowercase_is_text)
        if wrong is None:
            return None
        self.problem(
            KEYWORD_CASE,
            f"{raw.text.split()[0]!r} is not written in capitals",
            raw.location,
            f"Write the keyword in capitals: {wrong}.",
        )
        rest = raw.text[len(wrong) :]
        return wrong, (rest if wrong.endswith(":") else rest.lstrip(":")).strip()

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
        feature: Feature | None = None
        for node in roots:
            raw = node.raw
            found = self.read(raw) if feature is None else None
            if feature is None and found is not None and found[0] == "FLOW:":
                feature = self.feature_body(node, found[1])
                continue
            if feature is None:
                self.problem(
                    FEATURE_MISSING,
                    "a flow file starts with 'FLOW: <name>'",
                    raw.location,
                    "'FEATURE:' is 'FLOW:' now; `skein migrate flow` changes a project."
                    if raw.text.startswith("FEATURE:")
                    else "Add a 'FLOW:' line before everything else.",
                )
                return None
            self.problem(
                TOP_LEVEL_EXTRA,
                "only one FLOW per file, and nothing outside it",
                raw.location,
                "Indent the line under the FLOW, or move it to another file.",
            )
        if feature is not None:
            self.values_without_needs(feature)
        if feature is None and not roots:
            self.problem(FEATURE_MISSING, "the file is empty", Location(self.path, 1))
        return feature

    def values_without_needs(self, feature: Feature) -> None:
        """A call gives values only to a scenario that says with `NEEDS` what it takes."""
        plain = {scenario.name for scenario in feature.scenarios if scenario.needs is None}
        background = feature.background
        calls = [(background.handler, background.handler_given, background.location)]
        for line in [
            *(line for scenario in scenarios_of(feature) for line in scenario.lines),
            *background.watch_lines,
        ]:
            if isinstance(line.control, Run | GoTo):
                calls.append((line.control.target, line.control.given, line.location))
            calls += [(r.target, r.given, r.location) for r in line.sublines.routes]
        for target, given, at in calls:
            if given is not None and target in plain and at is not None:
                self.problem(
                    MARKS_BAD,
                    f"the scenario {target!r} takes no value: it has no NEEDS line",
                    at,
                    f"Write NEEDS {{<name>}} under SCENARIO: {target}, or remove the value.",
                )

    def feature_body(self, node: _Node, name: str) -> Feature:
        if not name:
            self.problem(NAME_MISSING, "the FLOW has no name", node.raw.location)
        description: list[str] = []
        background: Background | None = None
        scenarios: list[Scenario] = []
        names: set[str] = set()
        root_nodes: list[_Node] = []
        requires: Requires | None = None
        seen_keyword = False
        for child in node.children:
            raw = child.raw
            found = self.read(raw)
            if found is None:
                if not seen_keyword and not child.children and raw.kind == "line":
                    description.append(raw.text)
                    continue
                self.problem(
                    KEYWORD_MISSING,
                    f"{raw.text!r} does not start with a keyword",
                    raw.location,
                    "Start the line with a step keyword (for example GIVEN), RUN, GO, "
                    "BACKGROUND: or SCENARIO:.",
                )
                continue
            keyword, rest = found
            if keyword == "REQUIRES" and not (background or scenarios or root_nodes):
                value = self.head_line(child, keyword, rest, twice=requires is not None)
                requires = requires or (value if isinstance(value, Requires) else None)
                continue
            seen_keyword = True
            if keyword == "BACKGROUND:":
                if background is not None:
                    self.problem(BACKGROUND_TWICE, "a flow has one BACKGROUND", raw.location)
                elif scenarios or root_nodes:
                    self.problem(
                        BACKGROUND_LATE,
                        "BACKGROUND comes before the root lines and the first SCENARIO",
                        raw.location,
                        "Move the BACKGROUND block up.",
                    )
                else:
                    background = self.background(child)
            elif keyword in ("SCENARIO:", "SCENARIO OUTLINE:"):
                scenario = self.scenario(child, rest, keyword)
                if scenario.name in names:
                    self.problem(
                        SCENARIO_TWICE,
                        f"there is already a scenario named {scenario.name!r}",
                        raw.location,
                        "Give every scenario its own name.",
                    )
                names.add(scenario.name)
                scenarios.append(scenario)
            elif keyword in self.keywords or keyword in CONTINUATIONS:
                if scenarios:
                    self.problem(
                        ROOT_LATE,
                        f"{raw.text!r} comes after a scenario, so it belongs to no flow",
                        raw.location,
                        "Move the root lines above the first SCENARIO, or indent them under "
                        "a scenario.",
                    )
                    continue
                root_nodes.append(child)
            elif keyword == "PER":
                self.per_misplaced(raw)
            elif keyword in SCENARIO_END:
                self.scenario_end_misplaced(raw, keyword)
            else:
                self.problem(
                    SUBLINE_MISPLACED,
                    f"{keyword} cannot stand directly under the FLOW",
                    raw.location,
                    "Indent it under the line it belongs to.",
                )
        root: Scenario | None = None
        if root_nodes:
            first = root_nodes[0]
            lines, _ = self.block(root_nodes, outline=False)
            root = Scenario(ROOT, (), tuple(lines), first.raw.location)
        return Feature(
            name,
            "\n".join(description),
            (),
            background or Background(),
            tuple(scenarios),
            node.raw.location,
            root,
            requires,
        )

    def background(self, node: _Node) -> Background:
        watch: list[Line] = []
        serves: list[Serve] = []
        handler: str | None = None
        given: Given | None = None
        previous: str | None = None
        for child in node.children:
            raw = child.raw
            if raw.kind != "line":
                self.stray(raw)
                continue
            found = self.read(raw)
            if found is not None and found[0] == "ON":
                route = self.route(child, found[1])
                if route is None:
                    continue
                if route.condition.kind != "failed":
                    self.problem(
                        CONDITION_BAD,
                        "only [failed] can stand under BACKGROUND",
                        raw.location,
                        "Write 'ON the run has [failed]' with 'GO to [<scenario>]' under it.",
                    )
                elif handler is not None:
                    self.problem(
                        ON_FAIL_TWICE,
                        "the BACKGROUND has one ON [failed]",
                        raw.location,
                        "Keep one global handler.",
                    )
                else:
                    handler, given = route.target, route.given
                continue
            if found is not None and found[0] == "SERVE":
                value = self.head_line(child, *found)
                if isinstance(value, Serve):
                    if any(value.name == other.name for other in serves):
                        self.twice(f"SERVE [{value.name}]", raw)
                    else:
                        serves.append(value)
                continue
            if found is not None and found[0] == "PER":
                self.per_misplaced(raw)
                continue
            if found is not None and found[0] in SCENARIO_END:
                self.scenario_end_misplaced(raw, found[0])
                continue
            line = self.line(child, previous)
            previous = self.keyword_of(child, line, previous)
            if line is not None:
                watch.append(line)
        return Background(tuple(watch), handler, node.raw.location, tuple(serves), given)

    def scenario(self, node: _Node, name: str, keyword: str) -> Scenario:
        raw = node.raw
        outline = keyword == "SCENARIO OUTLINE:"
        if not name:
            self.problem(NAME_MISSING, f"the {keyword[:-1]} has no name", raw.location)
        elif not all(c.isalnum() or c in " _-" for c in name):
            self.problem(
                NAME_BAD,
                f"the scenario name {name!r} has a character other than a letter, digit, "
                "space, _ or -",
                raw.location,
                "Rename the scenario.",
            )
        body, needs, requires, once = self.head(node.children)
        body, otherwise = self.scenario_otherwise(body)
        children, parallel, after, after_at = self.ending(body)
        lines, per = self.block(children, outline, owner=raw.location)
        return Scenario(
            name,
            (),
            tuple(lines),
            raw.location,
            outline,
            per,
            parallel,
            after,
            after_at,
            needs,
            requires,
            once,
            otherwise,
        )

    def scenario_otherwise(self, children: list[_Node]) -> tuple[list[_Node], Line | None]:
        """The `OTHERWISE` at the end of a scenario, and the other lines. It stands after the
        last line and before what ends a scenario (`PER`, `IN PARALLEL`, `AFTER`)."""
        words = [self.word_of(child.raw) for child in children]
        lines: list[_Node] = []
        found: Line | None = None
        seen = False
        for position, child in enumerate(children):
            if words[position] != "OTHERWISE":
                lines.append(child)
                continue
            _, rest = self.read(child.raw) or ("", "")
            others = (*LAST_WORDS, "OTHERWISE")
            if seen:
                self.twice("OTHERWISE", child.raw)
            elif any(word in LAST_WORDS for word in words[:position]) or any(
                word not in others for word in words[position + 1 :]
            ):
                self.problem(
                    OTHERWISE_BAD,
                    "the OTHERWISE of a scenario stands at its end, before PER",
                    child.raw.location,
                    "Put it after the last line of the scenario, or one level deeper under the "
                    "line it belongs to.",
                )
            else:
                found = self.otherwise(child, rest)
            seen = True
        return lines, found

    def otherwise(self, node: _Node, rest: str) -> Line | None:
        """An `OTHERWISE` line: a sentence on one line, with its own settings under it."""
        raw = node.raw
        if not rest:
            self.problem(
                OTHERWISE_BAD,
                "OTHERWISE has no sentence of a step",
                raw.location,
                f"Write {SHAPES['OTHERWISE']}, on one line.",
            )
            return None
        self.problems.extend(check_references(rest, _rest_location(raw, "OTHERWISE")))
        held, sublines = self.held, self.sublines(node, None, "otherwise", [], [])
        self.held = held
        return Line("OTHERWISE", "OTHERWISE", "otherwise", rest, None, sublines, (), raw.location)

    def head(
        self, children: list[_Node]
    ) -> tuple[list[_Node], Needs | None, Requires | None, Once | None]:
        """The sub-lines under the title of a scenario, and the other lines."""
        found: dict[str, object] = {}
        count = 0
        for child in children:
            read = self.read(child.raw) if self.is_head(child.raw) else None
            if read is None:
                break
            count += 1
            value = self.head_line(child, *read, twice=read[0] in found)
            found.setdefault(read[0], value)
        needs, requires, once = (found.get(name) for name in ("NEEDS", "REQUIRES", "ONCE"))
        return (
            children[count:],
            needs if isinstance(needs, Needs) else None,
            requires if isinstance(requires, Requires) else None,
            once if isinstance(once, Once) else None,
        )

    def is_head(self, raw: RawLine) -> bool:
        return self.word_of(raw) in SCENARIO_HEAD

    def head_line(self, node: _Node, keyword: str, rest: str, twice: bool = False) -> Marked | None:
        """A line of its own that has only marks: one under a title, or a SERVE line."""
        for deeper in node.children:
            self.problem(INDENT_DEEP, f"{keyword} cannot have lines under it", deeper.raw.location)
        if twice:
            self.twice(keyword, node.raw)
            return None
        return self.marked(keyword, rest, node.raw)

    def marked(self, keyword: str, rest: str, raw: RawLine) -> Marked | None:
        """The value of a line that is read by its marks alone."""
        wrong = check_references(rest, _rest_location(raw, keyword))
        self.problems.extend(wrong)
        if wrong:
            return None
        readers: dict[str, Callable[[str, Location], Marked]] = {
            "WITH": read_with,
            "ONCE": read_once,
            "REQUIRES": read_requires,
            "NEEDS": read_needs,
            "SERVE": read_serve,
        }
        try:
            return readers[keyword](rest, raw.location)
        except BadMarks as error:
            self.problem(error.code, error.message, raw.location, error.hint)
            return None

    def twice(self, name: str, raw: RawLine) -> None:
        self.problem(SUBLINE_TWICE, f"{name} is given twice here", raw.location)

    def ending(
        self, children: list[_Node]
    ) -> tuple[list[_Node], bool, tuple[str, ...], Location | None]:
        """What stands beside `PER` at the end of a scenario, and the other lines."""
        parallel = False
        after: tuple[str, ...] = ()
        after_at: Location | None = None
        lines = []
        seen: set[str] = set()
        for position, child in enumerate(children):
            if self.word_of(child.raw) not in SCENARIO_END:
                lines.append(child)
                continue
            keyword, rest = self.read(child.raw) or ("", "")
            following = [self.word_of(later.raw) for later in children[position + 1 :]]
            if keyword in seen or any(word not in LAST_WORDS for word in following):
                self.scenario_end_misplaced(child.raw, keyword)
                continue
            seen.add(keyword)
            for deeper in child.children:
                self.problem(
                    INDENT_DEEP, f"{keyword} cannot have lines under it", deeper.raw.location
                )
            if keyword == "IN PARALLEL":
                parallel = True
                if rest:
                    self.problem(
                        SCENARIO_END_BAD,
                        "IN PARALLEL at the end of a scenario takes nothing after it",
                        child.raw.location,
                        "IN PARALLEL {<n>} stands under a PER line.",
                    )
            elif re.fullmatch(r"\[[^\[\]]+\]( AND \[[^\[\]]+\])*", rest):
                after, after_at = tuple(re.findall(r"\[([^\[\]]+)\]", rest)), child.raw.location
            else:
                self.problem(
                    MARKS_BAD,
                    "AFTER takes the names of one or more scenarios",
                    child.raw.location,
                    f"Write {SHAPES['AFTER']}.",
                )
        return lines, parallel, after, after_at

    def word_of(self, raw: RawLine) -> str:
        """The keyword a line starts with, in capitals or not. Reports nothing."""
        found = match_words(raw.text, self.every()) if raw.kind == "line" else None
        if found is not None:
            return found[0]
        return (miscased(raw.text, self.keywords) or "") if raw.kind == "line" else ""

    def scenario_end_misplaced(self, raw: RawLine, keyword: str) -> None:
        self.problem(
            SCENARIO_END_BAD,
            f"{keyword} stands once, at the end of a SCENARIO",
            raw.location,
            "Put it after the last line of the scenario, beside PER.",
        )

    def stray(self, raw: RawLine) -> None:
        what = "a doc string" if raw.kind == "doc" else "a table"
        self.problem(
            SUBLINE_UNKNOWN,
            f"{what} belongs under a step line",
            raw.location,
            "Indent it one level under the line it belongs to.",
        )

    def old_tags(self, raw: RawLine) -> None:
        tags = [tag.removeprefix("needs:") for tag in raw.tags]
        written = " AND ".join(f"[{tag}]" for tag in tags)
        self.problem(
            TAGS_OLD,
            "a tag line is no longer part of the language",
            raw.location,
            f"Write REQUIRES {written} under the FLOW, the SCENARIO or the line; "
            "`skein migrate requires` changes a project.",
        )

    # -- blocks of lines ---------------------------------------------------------

    def block(
        self, children: list[_Node], outline: bool, owner: Location | None = None
    ) -> tuple[list[Line], Per | None]:
        """The lines of a scenario (or of the root), and the `PER` line of an outline."""
        lines: list[Line] = []
        per: Per | None = None
        per_nodes: list[_Node] = []
        previous: str | None = None
        for child in children:
            raw = child.raw
            if raw.kind != "line":
                self.stray(raw)
                continue
            found = self.read(raw)
            if found is not None and found[0] == "PER":
                per_nodes.append(child)
                continue
            if found is not None and found[0] in SCENARIO_END:
                self.scenario_end_misplaced(raw, found[0])
                continue
            line = self.line(child, previous)
            previous = self.keyword_of(child, line, previous)
            if line is not None:
                lines.append(line)
        for line in lines[:-1]:
            if isinstance(line.control, Return):
                self.problem(
                    RETURN_NOT_LAST,
                    "RETURN is only allowed as the last line of a scenario",
                    line.location,
                    "Move RETURN to the end, or remove the lines after it.",
                )
        if not outline:
            for node in per_nodes:
                self.per_misplaced(node.raw)
            return lines, None
        last = children[-1] if children else None
        if len(per_nodes) != 1 or last is not per_nodes[0]:
            at = per_nodes[0].raw.location if per_nodes else (owner or Location(self.path, 1))
            if len(per_nodes) > 1:
                at = per_nodes[1].raw.location
            self.problem(
                PER_BAD,
                "a SCENARIO OUTLINE ends with exactly one PER line",
                at,
                "Write 'PER [<x>] IN {<reference>}' as the last line of the outline.",
            )
        if per_nodes:
            per = self.per(last if last in per_nodes else per_nodes[0])
        return lines, per

    def per_misplaced(self, raw: RawLine) -> None:
        self.problem(
            PER_BAD,
            "PER ends a SCENARIO OUTLINE; it cannot stand here",
            raw.location,
            "Use a SCENARIO OUTLINE and put the PER line last.",
        )

    def per(self, node: _Node) -> Per | None:
        raw = node.raw
        found = self.read(raw)
        rest = found[1] if found else ""
        names, refs, _ = parse_marks(rest)
        for p in check_references(rest, _rest_location(raw, "PER")):
            self.problems.append(p)
        if len(names) != 1 or len(refs) != 1 or " IN " not in f" {rest} " or not _name(names[0]):
            self.problem(
                MARKS_BAD,
                "a PER line has one [variable], then IN, then one {reference}",
                raw.location,
                f"Write {SHAPES['PER']}.",
            )
            return None
        values: dict[str, object] = {}
        for child in node.children:
            sub = child.raw
            for deeper in child.children:
                self.problem(
                    INDENT_DEEP, "a sub-line cannot have lines under it", deeper.raw.location
                )
            if sub.kind != "line":
                self.problem(SUBLINE_UNKNOWN, "a PER line has only its own sub-lines", sub.location)
                continue
            self.per_subline(sub, values)
        if "batch" in values and "chunk" in values:
            self.problem(
                SOURCE_SUBLINE_BAD,
                "IN BATCHES OF and IN CHUNKS OF cannot both stand under one PER",
                raw.location,
                "Rows are cut by IN BATCHES OF, bytes by IN CHUNKS OF.",
            )
        return Per(
            names[0],
            refs[0],
            _opt_int(values.get("batch")),
            _opt_int(values.get("chunk")),
            _opt_int(values.get("sample")),
            values.get("stop") is True,
            raw.location,
            _opt_str(values.get("allow")),
            _opt_int(values.get("in parallel")),
        )

    def per_subline(self, raw: RawLine, values: dict[str, object]) -> None:
        found = self.read(raw, lowercase_is_text=True)
        keyword, rest = found if found else ("", "")
        if keyword == "AFTER":
            self.scenario_end_misplaced(raw, keyword)
            return
        if keyword in (*SCENARIO_HEAD, "SERVE"):
            self.problem(
                SUBLINE_MISPLACED,
                f"{keyword} cannot stand under PER",
                raw.location,
                "NEEDS, ONCE and REQUIRES stand directly under the title of a scenario.",
            )
            return
        if keyword not in PER_SUBLINES:
            self.problem(
                SUBLINE_UNKNOWN,
                f"{raw.text!r} is not a sub-line of PER",
                raw.location,
                "Under PER: IN BATCHES OF <n>, IN CHUNKS OF <size>, IN PARALLEL {<n>}, "
                "SAMPLE <n>, STOP ON FAILURE or ALLOW {<n>} FAILURES.",
            )
            return
        value: object
        hint = ""
        key = {"IN BATCHES OF": "batch", "IN CHUNKS OF": "chunk"}.get(keyword, keyword.lower())
        if keyword == "STOP ON FAILURE":
            key, value = "stop", (True if not rest else None)
        elif keyword == "ALLOW":
            value, hint = _allowance(rest), "Write ALLOW {3} FAILURES or ALLOW {5%} FAILURES."
        elif keyword == "IN PARALLEL":
            number = re.fullmatch(r"\{(\d+)\}", rest)
            value, hint = (int(number[1]) if number else None), "Write IN PARALLEL {4}."
        elif keyword == "IN CHUNKS OF":
            value, hint = parse_size(rest), "Write a size above 0 in B, KB, MB or GB, as 64 MB."
        else:
            value = int(rest) if re.fullmatch(r"\d+", rest) and int(rest) >= 1 else None
            hint = "Write a whole number of 1 or more."
        if not value:
            self.problem(
                PARALLEL_BAD if keyword == "IN PARALLEL" else SOURCE_SUBLINE_BAD,
                f"{rest!r} is not a valid value for {keyword}",
                raw.location,
                "STOP ON FAILURE takes nothing after it." if keyword == "STOP ON FAILURE" else hint,
            )
            return
        self.set_once(values, key, value, raw, keyword)

    # -- lines -------------------------------------------------------------------

    def keyword_of(self, node: _Node, line: Line | None, previous: str | None) -> str | None:
        """The keyword an `AND` or `BUT` below this line repeats. A control line leaves none
        (S060). A line that did not parse still has its keyword."""
        if line is not None:
            return None if line.keyword in CONTROL_KEYWORDS else line.keyword
        found = match_words(node.raw.text, self.every())
        if found is None or found[0] in CONTINUATIONS:
            return previous
        if found[0] in CONTROL_KEYWORDS:
            return None
        return found[0] if found[0] in self.keywords else previous

    def line(self, node: _Node, previous: str | None) -> Line | None:
        raw = node.raw
        found = self.read(raw)
        if found is None:
            self.problem(
                KEYWORD_MISSING,
                f"{raw.text!r} does not start with a keyword",
                raw.location,
                "Start the line with one of: " + ", ".join(sorted(self.keywords)) + ".",
            )
            return None
        written, rest = found
        if written not in self.keywords and written not in CONTINUATIONS:
            self.problem(
                SUBLINE_MISPLACED,
                f"{written} cannot stand here",
                raw.location,
                "It belongs under the line it describes, one level deeper."
                if written in SOFT_KEYWORDS
                else "A scenario starts at FLOW level.",
            )
            return None
        keyword = written
        if written in CONTINUATIONS:
            if previous is None:
                self.problem(
                    CONTINUATION_FIRST,
                    f"{written} repeats the step keyword above, but there is none",
                    raw.location,
                    "Start the block with START, GIVEN, WHEN, THEN, WAIT or WATCH.",
                )
                return None
            keyword = previous
        kind = self.keywords[keyword]
        if keyword in CONTROL_KEYWORDS:
            return self.control_line(node, keyword, written, rest, kind)
        parts = [rest]
        locations = [_rest_location(raw, written)]
        sublines = self.sublines(node, None, kind, parts, locations)
        for text, at in zip(parts, locations, strict=True):
            self.problems.extend(check_references(text, at))
        return Line(keyword, written, kind, " ".join(parts), None, sublines, (), raw.location)

    def control_line(
        self, node: _Node, keyword: str, written: str, rest: str, kind: str
    ) -> Line | None:
        raw = node.raw
        control = self.control(keyword, rest, raw)
        if control is None:
            return None
        if isinstance(control, Return):
            self.problems.extend(check_references(rest, _rest_location(raw, written)))
        sublines = self.sublines(node, control, kind, [], [])
        return Line(keyword, written, kind, rest, control, sublines, (), raw.location)

    def control(self, keyword: str, rest: str, raw: RawLine) -> Control | None:
        text, cap = split_cap(rest) if keyword == "GO" else (rest, None)
        names, refs, quoted = parse_marks(text)
        control: Control | None = None
        if keyword in ("RUN", "GO") and len(names) == 1 and names[0]:
            call = read_call(text)
            if call is None:
                self.problem(
                    MARKS_BAD,
                    f"this {keyword} line has a value before its [scenario]",
                    raw.location,
                    "Write the values of a scenario with NEEDS after its [scenario].",
                )
                return None
            given = None
            if call[0]:  # without a value, the text of the line is free
                given = Given(*call)
                texts = re.sub(r'"[^"]*"', _blank, rest)
                self.problems.extend(check_references(texts, _rest_location(raw, keyword)))
            control = Run(names[0], given) if keyword == "RUN" else GoTo(names[0], cap, given)
        elif keyword == "RETURN" and len(refs) == 1 and not names:
            control = Return(refs[0])
        elif keyword == "RETURN" and refs and names:
            control = self.named_return(text, names, refs, raw)
            if control is None:
                return None
        elif keyword == "FAIL" and len(quoted) == 1:
            control = Fail(quoted[0])
        if control is None:
            self.problem(
                MARKS_BAD,
                f"this {keyword} line has a missing mark or too many",
                raw.location,
                f"Write {SHAPES[keyword]}."
                + (f" Or name every value: {NAMED_RETURN}." if keyword == "RETURN" else ""),
            )
        return control

    def named_return(
        self, text: str, names: list[str], refs: list[Reference], raw: RawLine
    ) -> Return | None:
        """`RETURN {a} AS [x] AND {b} AS [y]`: a name after every value."""
        order = re.sub(r"\{[^}]*\}|\[[^\]]*\]|.", _mark, text)
        if order != "{[" * len(refs) or not all(_name(name) for name in names):
            self.problem(
                MARKS_BAD,
                "this RETURN line has values without a [name] of letters, digits and _",
                raw.location,
                f"Return one value, or name every value: {NAMED_RETURN}.",
            )
            return None
        twice = next((name for name in names if names.count(name) > 1), None)
        if twice is not None:
            self.problem(
                RETURN_NAME_TWICE,
                f"this RETURN line has two values named {twice}",
                raw.location,
                "Give every value its own name.",
            )
            return None
        return Return(None, tuple(zip(names, refs, strict=True)))

    def route(self, node: _Node, rest: str) -> Route | None:
        """An `ON … [condition]` line with its one `GO … [S]` child."""
        raw = node.raw
        names, _, _ = parse_marks(rest)
        if len(names) != 1:
            self.problem(
                MARKS_BAD,
                "an ON line has exactly one [condition]",
                raw.location,
                f"Write {SHAPES['ON']}.",
            )
            return None
        condition = parse_condition(names[0])
        if condition is None:
            self.problem(
                CONDITION_BAD,
                f"[{names[0]}] is not a condition",
                raw.location,
                "Write [failed], [name], [!name], [<code>] or [<output> <op> <value>]; "
                "<op> is =, !=, <, <=, >, >= or contains, with spaces around it.",
            )
            return None
        go = node.children[0] if len(node.children) == 1 else None
        found = self.read(go.raw, lowercase_is_text=True) if go is not None else None
        if go is None or go.raw.kind != "line" or found is None or found[0] != "GO":
            self.problem(
                ON_GO_BAD,
                "an ON line has exactly one GO line under it",
                raw.location,
                f"Write {SHAPES['GO']} one level deeper.",
            )
            return None
        for deeper in go.children:
            self.problem(INDENT_DEEP, "a GO line has no lines under it", deeper.raw.location)
        control = self.control("GO", found[1], go.raw)
        if not isinstance(control, GoTo):
            return None
        return Route(condition, control.target, control.cap, raw.location, control.given)

    def sublines(
        self,
        node: _Node,
        control: Control | None,
        kind: str,
        parts: list[str],
        locations: list[Location],
    ) -> SubLines:
        """The children of a line. Under a step line, the first children without a keyword
        continue its sentence (appended to `parts`)."""
        values: dict[str, object] = {}
        routes: list[Route] = []
        withs: list[With] = []
        rows: list[RawLine] = []
        step = control is None and kind != "otherwise"  # an OTHERWISE is one line
        self.held = _held(control, kind)
        started = False  # a sub-line, doc string or table has been seen
        instead: _Node | None = None  # the OTHERWISE above; only ON lines come after it
        for child in node.children:
            raw = child.raw
            if instead is not None and self.word_of(raw) not in ("ON", "OTHERWISE"):
                self.otherwise_order(raw)
                continue
            if raw.kind == "doc":
                started = True
                if self.allowed('"""', raw):
                    self.set_once(values, "doc_string", raw.text, raw, "a doc string")
                continue
            if raw.kind == "table":
                started = True
                if self.allowed("|", raw):
                    rows.append(raw)
                continue
            found = self.read(raw, lowercase_is_text=True)
            if found is None:
                if step and not started:
                    parts.append(raw.text)
                    locations.append(raw.location)
                else:
                    self.problem(
                        CONTINUATION_BAD,
                        f"{raw.text!r} does not belong to the line above",
                        raw.location,
                        "Only a step line goes on over several lines, before its first "
                        "sub-line, doc string or table.",
                    )
                continue
            started = True
            if found[0] == "OTHERWISE" and self.allowed("OTHERWISE", raw):
                if instead is not None:
                    self.twice("OTHERWISE", raw)
                elif routes:
                    self.otherwise_order(raw)
                else:
                    instead = child
                    values["otherwise"] = self.otherwise(child, found[1])
            if found[0] == "OTHERWISE":
                continue
            for deeper in child.children:
                if found[0] != "ON":
                    self.problem(
                        INDENT_DEEP, "a sub-line cannot have lines under it", deeper.raw.location
                    )
            self.subline(child, found, values, routes, withs)
        table = self.table(rows, values)
        once, requires = values.get("once"), values.get("requires")
        retry, timeout = values.get("retry"), values.get("timeout")
        otherwise = values.get("otherwise")
        return SubLines(
            as_name=_opt_str(values.get("as_name")),
            retry=retry if isinstance(retry, RetrySpec) else None,
            timeout=timeout if isinstance(timeout, timedelta) else None,
            withs=tuple(withs),
            routes=tuple(routes),
            doc_string=_opt_str(values.get("doc_string")),
            table=table,
            once=once if isinstance(once, Once) else None,
            requires=requires if isinstance(requires, Requires) else None,
            otherwise=otherwise if isinstance(otherwise, Line) else None,
        )

    def otherwise_order(self, raw: RawLine) -> None:
        self.problem(
            OTHERWISE_BAD,
            "OTHERWISE stands after the settings of its line and before every ON",
            raw.location,
            "Write AS, WITH, REQUIRES, RETRY, TIMEOUT and ONCE, a doc string or a table first, "
            "then OTHERWISE, then ON.",
        )

    def subline(
        self,
        node: _Node,
        found: tuple[str, str],
        values: dict[str, object],
        routes: list[Route],
        withs: list[With],
    ) -> None:
        raw, (keyword, rest) = node.raw, found
        loc = raw.location
        if keyword == "AS":
            names, _, _ = parse_marks(rest)
            if len(names) != 1 or not _name(names[0]):
                self.problem(
                    MARKS_BAD,
                    "an AS line has exactly one [name] of letters, digits and _",
                    loc,
                    f"Write {SHAPES['AS']}.",
                )
            elif self.allowed("AS", raw):
                self.set_once(values, "as_name", names[0], raw, "AS")
        elif keyword == "ON":
            route = self.route(node, rest)
            if route is None:
                return
            if "RUN" in self.held and "step" not in self.held and route.condition.kind != "failed":
                self.problem(
                    SUBLINE_MISPLACED,
                    "only ON [failed] can stand under a RUN line",
                    loc,
                    "Other routes belong under a step line.",
                )
            elif self.allowed("ON", raw):
                routes.append(route)
        elif keyword == "RETRY":
            m = _RETRY.fullmatch(rest)
            every = self.duration(m.group(2), loc) if m else None
            if m is None:
                self.problem(
                    SUBLINE_UNKNOWN,
                    f"{raw.text!r} is not a RETRY line",
                    loc,
                    "Write RETRY 3 TIMES EVERY 10 s.",
                )
            elif every is not None and self.allowed("RETRY", raw):
                self.set_once(values, "retry", RetrySpec(int(m.group(1)), every), raw, "RETRY")
        elif keyword == "TIMEOUT":
            timeout = self.duration(rest, loc)
            if timeout is not None and self.allowed("TIMEOUT", raw):
                self.set_once(values, "timeout", timeout, raw, "TIMEOUT")
        elif keyword == "WITH":
            if self.allowed("WITH", raw):
                chosen = self.marked("WITH", rest, raw)
                if isinstance(chosen, With):
                    withs.append(chosen)
        elif keyword in ("ONCE", "REQUIRES"):
            if self.allowed(keyword, raw):
                value = self.marked(keyword, rest, raw)
                if value is not None:
                    self.set_once(values, keyword.lower(), value, raw, keyword)
        elif keyword == "GO":
            self.problem(
                ON_GO_BAD,
                "a GO sub-line stands only under an ON line",
                loc,
                "Write the ON line, then GO one level deeper.",
            )
        elif keyword in SCENARIO_END:
            self.scenario_end_misplaced(raw, keyword)
        else:
            self.problem(
                SUBLINE_MISPLACED,
                f"{keyword} cannot stand under this line",
                loc,
                "PER and its sub-lines belong to a SCENARIO OUTLINE; step lines take AS, ON, "
                'RETRY, TIMEOUT, WITH, ONCE, REQUIRES, OTHERWISE, a """ doc string or a table.',
            )

    def table(self, rows: list[RawLine], values: dict[str, object]) -> Table | None:
        if not rows:
            return None
        if "doc_string" in values:
            self.problem(
                DOC_AND_TABLE,
                "a line has a doc string or a table, not both",
                rows[0].location,
                "Remove one of them.",
            )
            return None
        header = rows[0].cells
        body: list[tuple[Cell, ...]] = []
        for row in rows[1:]:
            if len(row.cells) != len(header):
                self.problem(
                    TABLE_ROW_BAD,
                    f"this row has {len(row.cells)} cells; the header has {len(header)}",
                    row.location,
                    "Give every row as many cells as the header.",
                )
                continue
            body.append(tuple(self.cell(text, row.location) for text in row.cells))
        return Table(header, tuple(body))

    def cell(self, text: str, loc: Location) -> Cell:
        self.problems.extend(check_references(text, loc))
        marked, refs = split_literal_and_refs(text)
        if not refs:
            return Literal(text)
        pieces: list[str | Reference] = []
        last = 0
        for m in PLACEHOLDER_RE.finditer(marked):
            if m.start() > last:
                pieces.append(marked[last : m.start()])
            pieces.append(refs[int(m.group(1))])
            last = m.end()
        if last < len(marked):
            pieces.append(marked[last:])
        if len(pieces) == 1 and isinstance(pieces[0], Reference):
            return pieces[0]
        return Template(tuple(pieces))

    def allowed(self, subline: str, raw: RawLine) -> bool:
        """Report a sub-line that stands under a line it does not belong to."""
        if self.held & SUBLINE_UNDER[subline]:
            return True
        under = ", ".join(sorted(SUBLINE_UNDER[subline]))
        self.problem(
            SUBLINE_MISPLACED,
            f"{subline} cannot stand under this line",
            raw.location,
            f"It belongs under: {under} (step means any step line).",
        )
        return False

    def set_once(
        self, values: dict[str, object], key: str, value: object, raw: RawLine, name: str
    ) -> bool:
        if key in values:
            self.problem(
                SUBLINE_TWICE if key != "doc_string" else DOC_TWICE,
                f"{name} is given twice for this line",
                raw.location,
            )
            return False
        values[key] = value
        return True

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


def _held(control: Control | None, kind: str) -> frozenset[str]:
    """The names a line answers to in SUBLINE_UNDER."""
    if kind == "otherwise":
        return frozenset({"OTHERWISE"})
    if control is None:
        return frozenset({"step", _KIND_NAMES.get(kind, kind.upper())})
    if isinstance(control, Run):
        return frozenset({"RUN"})
    return frozenset()


def _name(text: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_]+", text))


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
    """Parse a flow. Every problem is collected; the flow is None only if none was found."""
    lines, lex_problems = lex(text, path)
    parser = _Parser(dict(keywords), path)
    parser.problems.extend(lex_problems)
    for raw in lines:
        if raw.kind == "tags":
            parser.old_tags(raw)
    feature = parser.feature(parser.tree([raw for raw in lines if raw.kind != "tags"]))
    problems = sorted(
        parser.problems,
        key=lambda p: (p.location.line, p.location.column) if p.location else (0, 0),
    )
    return feature, problems


__all__ = ["KeywordTable", "Reference", "SyntaxProblem", "parse", "parse_duration"]
