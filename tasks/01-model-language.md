# Stage 1 · Model and language

Result: a feature file is parsed into the model. No steps, no running.

Read first: [docs/01](../docs/01-concepts.md), [docs/04](../docs/04-feature-language.md), [docs/06 · The kind interface](../docs/06-kinds.md#the-kind-interface), [docs/07 · The step job](../docs/07-executors.md#the-step-job), [docs/09 · The run context](../docs/09-data-and-context.md#the-run-context).

---

### T1.1 · Feature model

Build `model/feature.py`, all frozen dataclasses:

| Class | Fields |
|---|---|
| `Location` | `file: str`, `line: int`, `column: int` |
| `Feature` | `name`, `description`, `tags: tuple[str, ...]`, `background: Background`, `scenarios: tuple[Scenario, ...]`, `location` |
| `Background` | `watch_lines: tuple[Line, ...]`, `on_fail: str \| None` (scenario name), `location` |
| `Scenario` | `name`, `tags`, `lines: tuple[Line, ...]`, `location` |
| `Line` | `keyword: str` (after `And`/`But` are replaced), `written_keyword: str`, `kind: str`, `text: str` (the sentence after the keyword), `control: Control \| None`, `sublines: SubLines`, `tags`, `location` |
| `Control` | one of `GoTo(target)`, `Run(target)`, `Each(var, source: Reference, target)`, `Return(value: Reference)`, `Fail(reason)` |
| `SubLines` | `as_name: str \| None`, `retry: RetrySpec \| None`, `timeout: timedelta \| None`, `with_drivers: dict[str, str]`, `routes: tuple[Route, ...]`, `on_fail: str \| None`, `keep_going: bool`, `doc_string: str \| None` |
| `Route` | `condition: CodeCondition \| OutputCondition`, `target: str`, `cap: int \| None`, `location` |
| `CodeCondition` | `code: int \| str` (a number or a code name) |
| `OutputCondition` | `output: str`, `op: str`, `value: str \| int \| float \| bool` |
| `RetrySpec` | `attempts: int`, `every: timedelta` |

Also `model/serialize.py`: `to_json(obj)` and `from_json(cls, data)` for every dataclass in `model/` (handle tuples, `timedelta` as seconds, tagged unions with a `"type"` key).

Tests: round-trip every class through `to_json`/`from_json`.

Done when: `uv run pytest tests/unit/model -q`

---

### T1.2 · Results, jobs, context, events, plan, protocols

Build:
- `model/result.py`: `Result(code, outputs, metrics, reason, message, retryable=True)`; `Failure(reason, message, code, attempt)`; `Outcome` with constructors `ok(result)`, `failed(failure)`, `paused()` and an optional `action`. Reasons are the fixed set in [docs/03 §4](../docs/03-execution.md#4-deciding-what-is-next): `failed`, `error`, `timeout`, `crashed`, `vetoed`, `loop_cap`, `interrupted`, `fail_line`.
- `model/job.py`: `StepJob` exactly as in docs/07.
- `model/context.py`: `RunContext` exactly as in docs/09, plus `commit(ref, outputs, metrics) -> RunContext` and `branch(frame, each) -> RunContext` that return new objects.
- `model/events.py`: the event names of [docs/06](../docs/06-kinds.md#watch-steps) as constants and an `Event(name, data)` class.
- `model/definitions.py`: `ParamDef(name, type, description)`, `StepDef` (every field of [docs/05 · Fields](../docs/05-steps.md#fields) plus `id: str` = `"module:Name"`, `keyword`, `kind`, `methods: frozenset[str]`), `CapabilityDef(name, read_only, idempotent, params, returns)`, `DriverDef(name, env, capabilities)`.
- `model/plan.py`: `Literal(value)`, `Reference(namespace, path, optional)`, `Binding = Literal | Reference`, `BoundLine(line, step_id, params: dict[str, Binding], ref_name, safe, executor, drivers)`, `Plan(feature, lines, entry, start, required_inputs, hash)`, `Problem(code, message, location, hint)`.
- `model/protocols.py`: `Kind`, `Runtime`, `Executor`, `Handle`, `FrameView`, `PlanView` as `typing.Protocol`s, as written in docs/06 and docs/07.

Details:
- `Result.code` is validated: 0–99.
- `RunContext.commit` replaces the entry for `ref`; it never merges with an older entry of the same `ref`.
- `Plan.hash`: SHA-256 of the canonical JSON of the plan without `hash` itself.

Tests: construction, validation errors, `commit` and `branch` immutability, hash stability.

Done when: `uv run pytest tests/unit/model -q` and `make check`.

---

### T1.3 · Lexer

Build `language/lexer.py`: text to a list of logical lines `RawLine(indent, text, location)`.

Details:
- Indentation is two spaces per level. Tabs or odd indentation are a `SyntaxProblem`.
- `#` starts a comment when it is the first non-space character of a line. Blank lines are dropped.
- `"""` opens and closes a doc string; its content keeps inner indentation relative to the opening line and is returned as one `RawLine` with `kind="doc"`.
- Lines starting with `@` are tag lines; several tags may share a line.
- The lexer never raises on the first error: it returns `(lines, problems)`.

Build `language/errors.py`: `SyntaxProblem(Problem)` with code prefix `S`.

Tests: indentation, comments, doc strings (including an unterminated one), tags, Windows line endings.

Done when: `uv run pytest tests/unit/language -q`

---

### T1.4 · References

Read: [docs/04 · References](../docs/04-feature-language.md#references).

Build `language/references.py`:
- `find_references(text) -> list[tuple[span, Reference]]`.
- `Reference.namespace` is `input`, `config`, `each`, `run`, or `ref` (anything else; then `path[0]` is the reference name).
- A trailing `?` sets `optional=True`.
- `split_literal_and_refs(text)` returns the text with each reference replaced by a placeholder token, for the pattern matcher of T2.1.

Details:
- A `{` without a matching `}`, an empty `{}`, or a name with characters outside `[A-Za-z0-9_.]` is a `SyntaxProblem`.
- There is no escape for braces in V1; a literal brace cannot be written in a line. Doc strings are not scanned for references.

Tests: every form in the references table; the error cases.

Done when: `uv run pytest tests/unit/language -q`

---

### T1.5 · Parser

Read: all of [docs/04](../docs/04-feature-language.md) up to "How a line finds its step".

Build `language/keywords.py` and `language/parser.py`:

```python
KeywordTable = dict[str, str]          # keyword -> kind name, e.g. {"When": "start", "Then": "task", ...}

def parse(text: str, keywords: KeywordTable, path: str = "<string>") -> tuple[Feature | None, list[Problem]]: ...
```

Details:
- The table is passed in. The language package contains no list of kinds. Longest keyword wins (`Go to:` before `Go`, `Fail with` before `Fail`).
- `And` and `But` take the keyword and kind of the nearest line above in the same scenario or Background block. As a first line they are a problem.
- Control lines are parsed here, by their fixed shapes: `Go to: <S>`, `Run "<S>"`, `Each <x> in {ref} run "<S>"`, `Return {ref}`, `Fail with "<reason>"`.
- Sub-lines are the lines one level deeper than a step or control line. Recognise exactly the forms in the sub-lines table. Durations: a number, optional space, `ms`, `s`, `min`, `h`, `d`.
- Route forms: `On <name-or-number> go to: <S>`; `On <output> <op> <value> go to: <S>`; `On fail go to: <S>`; each optionally ending in `, at most N times`. `On fail` is stored in `SubLines.on_fail`, not as a route.
- Structure rules checked here: `Feature:` first; `Background:` at most once and before the first scenario; scenario names unique; a `Return` only as the last line of a scenario.
- Placement rules that need the kind (`When` first only, `Watch` in Background only) are **not** checked here; they belong to the kinds (T2.4).
- Collect all problems; return `None` for the feature only if nothing usable was parsed.

Tests: one test per keyword, per sub-line, per rule above; several errors in one file are all reported with correct line numbers.

Done when: `uv run pytest tests/unit/language -q`

---

### T1.6 · Golden tests for the documented features

Build:
- `tests/unit/language/fixtures/route-new-mr.feature` and `readiness.feature`: copied exactly from the two examples in docs/04.
- A test keyword table fixture: `When→start`, `Then→task`, `Wait→wait`, `Watch→watch`, `Go to:`/`Run`/`Each`/`Return`/`Fail with`→`scenario`.
- Golden JSON files of the parsed model, generated once, reviewed by reading them, and compared in tests.

Tests: both features parse with zero problems; the model matches the golden files.

Done when: `make check`
