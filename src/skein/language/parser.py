"""Parse logical lines into a Feature (docs/20)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import timedelta

from skein.language.errors import SyntaxProblem, syntax
from skein.language.keywords import (
    CONTINUATIONS,
    CONTROL_KEYWORDS,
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
from skein.language.references import PLACEHOLDER_RE, check_references, split_literal_and_refs
from skein.model.binding import Cell, Literal, Reference, Table, Template
from skein.model.feature import (
    ROOT,
    Background,
    Control,
    Fail,
    Feature,
    GoTo,
    Line,
    Location,
    Per,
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
KEYWORD_CASE = "S069"
MARKS_BAD = "S070"
CONTINUATION_BAD = "S071"
ROOT_LATE = "S072"
NAME_BAD = "S073"
ON_GO_BAD = "S074"
CONDITION_BAD = "S075"
PER_BAD = "S076"
TABLE_ROW_BAD = "S077"
DOC_AND_TABLE = "S078"

# Which lines a sub-line may stand under: the "Under" column of the sub-lines table in
# docs/20 (tests/unit/language/test_sublines.py keeps the two in step). `step` is any step
# line; `THEN`, `WAIT` and `RUN` name the kind or keyword: `THEN` is every task line
# (`GIVEN`, `WHEN`, `THEN`).
SUBLINE_UNDER: dict[str, frozenset[str]] = {
    "AS": frozenset({"step", "RUN"}),
    "ON": frozenset({"step", "RUN"}),  # under RUN only with [failed]
    "RETRY": frozenset({"THEN", "WAIT"}),
    "TIMEOUT": frozenset({"THEN", "WAIT"}),
    "WITH": frozenset({"step"}),
    '"""': frozenset({"step"}),
    "|": frozenset({"step"}),
}
PER_SUBLINES = ("IN BATCHES OF", "IN CHUNKS OF", "SAMPLE", "STOP ON FAILURE")
_KIND_NAMES = {"task": "THEN", "wait": "WAIT", "start": "START", "watch": "WATCH"}

_RETRY = re.compile(r"(\d+) TIMES EVERY (.+)")
_WITH = re.compile(r"(\w+) = (\w+)")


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
        tags: tuple[str, ...] = ()
        feature: Feature | None = None
        for node in roots:
            raw = node.raw
            if raw.kind == "tags":
                tags += raw.tags
                continue
            found = self.read(raw) if feature is None else None
            if feature is None and found is not None and found[0] == "FEATURE:":
                feature = self.feature_body(node, found[1], tags)
                tags = ()
                continue
            if feature is None:
                self.problem(
                    FEATURE_MISSING,
                    "a feature file starts with 'FEATURE: <name>'",
                    raw.location,
                    "Add a 'FEATURE:' line before everything else.",
                )
                return None
            self.problem(
                TOP_LEVEL_EXTRA,
                "only one FEATURE per file, and nothing outside it",
                raw.location,
                "Indent the line under the FEATURE, or move it to another file.",
            )
        if tags:
            self.dangling(roots[-1].raw.location)
        if feature is None and not roots:
            self.problem(FEATURE_MISSING, "the file is empty", Location(self.path, 1))
        return feature

    def feature_body(self, node: _Node, name: str, tags: tuple[str, ...]) -> Feature:
        if not name:
            self.problem(NAME_MISSING, "the FEATURE has no name", node.raw.location)
        description: list[str] = []
        background: Background | None = None
        scenarios: list[Scenario] = []
        names: set[str] = set()
        pending: list[_Node] = []
        root_nodes: list[_Node] = []
        seen_keyword = False
        for child in node.children:
            raw = child.raw
            if raw.kind == "tags":
                pending.append(child)
                continue
            found = self.read(raw)
            if found is None:
                if not seen_keyword and not child.children and not pending and raw.kind == "line":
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
            seen_keyword = True
            keyword, rest = found
            if keyword == "BACKGROUND:":
                if pending:
                    self.dangling(raw.location)
                    pending = []
                if background is not None:
                    self.problem(BACKGROUND_TWICE, "a feature has one BACKGROUND", raw.location)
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
                scenario = self.scenario(child, rest, keyword, _tags(pending))
                pending = []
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
                    pending = []
                    continue
                root_nodes.extend(pending)
                pending = []
                root_nodes.append(child)
            elif keyword == "PER":
                self.per_misplaced(raw)
            else:
                self.problem(
                    SUBLINE_MISPLACED,
                    f"{keyword} cannot stand directly under the FEATURE",
                    raw.location,
                    "Indent it under the line it belongs to.",
                )
        if pending:
            self.dangling(pending[-1].raw.location)
        root: Scenario | None = None
        if root_nodes:
            first = next(n for n in root_nodes if n.raw.kind != "tags")
            lines, _ = self.block(root_nodes, outline=False)
            root = Scenario(ROOT, (), tuple(lines), first.raw.location)
        return Feature(
            name,
            "\n".join(description),
            tags,
            background or Background(),
            tuple(scenarios),
            node.raw.location,
            root,
        )

    def background(self, node: _Node) -> Background:
        watch: list[Line] = []
        handler: str | None = None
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
            found = self.read(raw)
            if found is not None and found[0] == "ON":
                if pending:
                    self.dangling(raw.location)
                    pending = ()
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
                    handler = route.target
                continue
            if found is not None and found[0] == "PER":
                self.per_misplaced(raw)
                continue
            line = self.line(child, previous, pending)
            pending = ()
            previous = self.keyword_of(child, line, previous)
            if line is not None:
                watch.append(line)
        if pending:
            self.dangling(node.children[-1].raw.location)
        return Background(tuple(watch), handler, node.raw.location)

    def scenario(self, node: _Node, name: str, keyword: str, tags: tuple[str, ...]) -> Scenario:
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
        lines, per = self.block(node.children, outline, owner=raw.location)
        return Scenario(name, tags, tuple(lines), raw.location, outline, per)

    def dangling(self, loc: Location) -> None:
        self.problem(
            TAGS_MISPLACED,
            "tags belong directly above a FEATURE, a SCENARIO or a line",
            loc,
        )

    # -- blocks of lines ---------------------------------------------------------

    def block(
        self, children: list[_Node], outline: bool, owner: Location | None = None
    ) -> tuple[list[Line], Per | None]:
        """The lines of a scenario (or of the root), and the `PER` line of an outline."""
        lines: list[Line] = []
        per: Per | None = None
        per_nodes: list[_Node] = []
        pending: tuple[str, ...] = ()
        previous: str | None = None
        body = [c for c in children if c.raw.kind != "tags"]
        for child in children:
            raw = child.raw
            if raw.kind == "tags":
                pending += raw.tags
                continue
            if raw.kind == "doc":
                self.problem(
                    SUBLINE_UNKNOWN,
                    "a doc string belongs under a step line",
                    raw.location,
                    "Indent it one level under the line it belongs to.",
                )
                continue
            if raw.kind == "table":
                self.problem(
                    SUBLINE_UNKNOWN,
                    "a table belongs under a step line",
                    raw.location,
                    "Indent it one level under the line it belongs to.",
                )
                continue
            found = self.read(raw)
            if found is not None and found[0] == "PER":
                per_nodes.append(child)
                continue
            line = self.line(child, previous, pending)
            pending = ()
            previous = self.keyword_of(child, line, previous)
            if line is not None:
                lines.append(line)
        if pending:
            self.dangling(children[-1].raw.location)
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
        last = body[-1] if body else None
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
        )

    def per_subline(self, raw: RawLine, values: dict[str, object]) -> None:
        found = self.read(raw, lowercase_is_text=True)
        keyword, rest = found if found else ("", "")
        if keyword not in PER_SUBLINES:
            self.problem(
                SUBLINE_UNKNOWN,
                f"{raw.text!r} is not a sub-line of PER",
                raw.location,
                "Under PER: IN BATCHES OF <n>, IN CHUNKS OF <size>, SAMPLE <n> or STOP ON FAILURE.",
            )
            return
        value: object
        hint = ""
        key = {"IN BATCHES OF": "batch", "IN CHUNKS OF": "chunk"}.get(keyword, keyword.lower())
        if keyword == "STOP ON FAILURE":
            key, value = "stop", (True if not rest else None)
        elif keyword == "IN CHUNKS OF":
            value, hint = parse_size(rest), "Write a size above 0 in B, KB, MB or GB, as 64 MB."
        else:
            value = int(rest) if re.fullmatch(r"\d+", rest) and int(rest) >= 1 else None
            hint = "Write a whole number of 1 or more."
        if not value:
            self.problem(
                SOURCE_SUBLINE_BAD,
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

    def line(self, node: _Node, previous: str | None, tags: tuple[str, ...]) -> Line | None:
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
                else "A scenario starts at FEATURE level.",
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
            return self.control_line(node, keyword, written, rest, kind, tags)
        parts = [rest]
        locations = [_rest_location(raw, written)]
        sublines = self.sublines(node, None, kind, parts, locations)
        for text, at in zip(parts, locations, strict=True):
            self.problems.extend(check_references(text, at))
        return Line(keyword, written, kind, " ".join(parts), None, sublines, tags, raw.location)

    def control_line(
        self, node: _Node, keyword: str, written: str, rest: str, kind: str, tags: tuple[str, ...]
    ) -> Line | None:
        raw = node.raw
        control = self.control(keyword, rest, raw)
        if control is None:
            return None
        if isinstance(control, Return):
            self.problems.extend(check_references(rest, _rest_location(raw, written)))
        sublines = self.sublines(node, control, kind, [], [])
        return Line(keyword, written, kind, rest, control, sublines, tags, raw.location)

    def control(self, keyword: str, rest: str, raw: RawLine) -> Control | None:
        text, cap = split_cap(rest) if keyword == "GO" else (rest, None)
        names, refs, quoted = parse_marks(text)
        control: Control | None = None
        if keyword in ("RUN", "GO") and len(names) == 1 and names[0]:
            control = Run(names[0]) if keyword == "RUN" else GoTo(names[0], cap)
        elif keyword == "RETURN" and len(refs) == 1:
            control = Return(refs[0])
        elif keyword == "FAIL" and len(quoted) == 1:
            control = Fail(quoted[0])
        if control is None:
            self.problem(
                MARKS_BAD,
                f"this {keyword} line has a missing mark or too many",
                raw.location,
                f"Write {SHAPES[keyword]}.",
            )
        return control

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
        return Route(condition, control.target, control.cap, raw.location)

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
        with_drivers: dict[str, str] = {}
        rows: list[RawLine] = []
        step = control is None
        self.held = _held(control, kind)
        started = False  # a sub-line, doc string or table has been seen
        for child in node.children:
            raw = child.raw
            if raw.kind == "tags":
                self.dangling(raw.location)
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
            for deeper in child.children:
                if found[0] != "ON":
                    self.problem(
                        INDENT_DEEP, "a sub-line cannot have lines under it", deeper.raw.location
                    )
            self.subline(child, found, values, routes, with_drivers)
        table = self.table(rows, values)
        retry, timeout = values.get("retry"), values.get("timeout")
        return SubLines(
            as_name=_opt_str(values.get("as_name")),
            retry=retry if isinstance(retry, RetrySpec) else None,
            timeout=timeout if isinstance(timeout, timedelta) else None,
            with_drivers=with_drivers,
            routes=tuple(routes),
            doc_string=_opt_str(values.get("doc_string")),
            table=table,
        )

    def subline(
        self,
        node: _Node,
        found: tuple[str, str],
        values: dict[str, object],
        routes: list[Route],
        with_drivers: dict[str, str],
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
            m = _WITH.fullmatch(rest)
            if m is None:
                self.problem(
                    SUBLINE_UNKNOWN,
                    f"{raw.text!r} is not a WITH line",
                    loc,
                    "Write WITH <driver> = <binding>.",
                )
            elif self.allowed("WITH", raw):
                if m.group(1) in with_drivers:
                    self.problem(
                        WITH_TWICE,
                        f"WITH is given twice for the driver {m.group(1)!r}",
                        loc,
                        "Keep one binding per driver.",
                    )
                else:
                    with_drivers[m.group(1)] = m.group(2)
        elif keyword == "GO":
            self.problem(
                ON_GO_BAD,
                "a GO sub-line stands only under an ON line",
                loc,
                "Write the ON line, then GO one level deeper.",
            )
        else:
            self.problem(
                SUBLINE_MISPLACED,
                f"{keyword} cannot stand under this line",
                loc,
                "PER and its sub-lines belong to a SCENARIO OUTLINE; step lines take AS, ON, "
                'RETRY, TIMEOUT, WITH, a """ doc string or a table.',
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
    if control is None:
        return frozenset({"step", _KIND_NAMES.get(kind, kind.upper())})
    if isinstance(control, Run):
        return frozenset({"RUN"})
    return frozenset()


def _tags(nodes: list[_Node]) -> tuple[str, ...]:
    return tuple(tag for node in nodes for tag in node.raw.tags)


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
