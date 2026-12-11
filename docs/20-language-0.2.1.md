# 20 · The language of 0.2.1

> This document is the record of the 0.2.1 change. [04](04-feature-language.md) and the other documents now hold the language; where they and this record differ, they win.

Version 0.2.1 changes how a feature is written, so that a person and an AI agent can read it like a plan of the code. It also adds data tables, validation rules on steps, outlines over list files, sampling, rejected rows and a result cache.

This document is the specification of the change. Where it disagrees with [04](04-feature-language.md), [05](05-steps.md), [06](06-kinds.md) or [19](19-large-sources.md), this document wins. Task T13.14 rewrites those docs to match it.

## Contents

1. [A complete feature](#a-complete-feature)
2. [Lines](#lines)
3. [Structure](#structure)
4. [Step lines and kinds](#step-lines-and-kinds)
5. [Control lines](#control-lines)
6. [Sub-lines](#sub-lines)
7. [Names and references](#names-and-references)
8. [Outlines](#outlines)
9. [Data tables](#data-tables)
10. [Validation rules](#validation-rules)
11. [The result cache](#the-result-cache)
12. [Problem codes](#problem-codes)
13. [From 0.2.0 to 0.2.1](#from-020-to-021)

## A complete feature

```gherkin
FEATURE: Support triage
  Reads tickets one by one, sorts them, gathers evidence, answers and judges the answer.

  BACKGROUND:
    ON the run has [failed]
      GO to [Report failure]

  GIVEN the documents in {input.docs}
    AS [docs]
  RUN [Triage ticket]
    AS [triage]
  THEN {triage.results} are written to output.csv

  SCENARIO OUTLINE: Triage ticket
    WHEN the ticket {ticket.issue} about {ticket.company} is validated
      AS [validation]
      ON the ticket is not [!valid]
        GO to [Invalid ticket]
    AND {ticket.issue} is checked for orders to the agent
      ON it is an [injection]
        GO to [Injection]
    RUN [Gather evidence]
      AS [evidence]
    THEN the answer to {ticket.issue}
      is written from {evidence.value}
      AS [answer]
    RETURN {answer.file}

    PER [ticket] IN {input.tickets}

  SCENARIO: Gather evidence
    WHEN the quality of {ticket.issue} is rated
      ON the quality is [level = poor]
        GO to [Poor evidence]
    GIVEN the 5 passages about {ticket.issue} from {docs.index}
      AS [passages]
    RETURN {passages.file}

  SCENARIO: Poor evidence
    WHEN the missing details of {ticket.issue} are listed
      AS [missing]
    RETURN {missing.file}

  SCENARIO: Invalid ticket
    THEN a reply to {ticket.issue} is written from {triage_ticket.validation.problems}
      AS [reply]
    RETURN {reply.file}

  SCENARIO: Injection
    THEN a refusal to {ticket.issue} is written
      AS [refusal]
    RETURN {refusal.file}

  SCENARIO: Report failure
    THEN the failure of {run.failure.step} is reported
```

```console
skein run features/triage.feature --input tickets=support_tickets.csv --input docs=data
```

## Lines

### Keywords are written in capitals

Every keyword is written in capital letters, its first word and every word that completes it. A word in small letters is ordinary text, wherever it stands.

| Group | Keywords |
|---|---|
| Structure | `FEATURE:`, `BACKGROUND:`, `SCENARIO:`, `SCENARIO OUTLINE:` |
| Step lines | `START`, `GIVEN`, `WHEN`, `THEN`, `AND`, `BUT`, `WAIT`, `WATCH` |
| Control lines | `RUN`, `GO`, `RETURN`, `FAIL` |
| Sub-lines of a line | `AS`, `ON`, `RETRY … TIMES EVERY`, `TIMEOUT`, `WITH` |
| The outline line and its sub-lines | `PER … IN`, `IN BATCHES OF`, `IN CHUNKS OF`, `SAMPLE`, `STOP ON FAILURE` |
| Inside a `GO` line | `AT MOST … TIMES` |

The first word of a line decides what the line is. A line whose first word is a keyword in small or mixed letters (`Then`, `then`, `Scenario:`) is `S069`, and the hint gives the word in capitals.

### Reserved words

The keywords above (`FEATURE`, `BACKGROUND`, `SCENARIO`, `OUTLINE`, `START`, `GIVEN`, `WHEN`, `THEN`, `AND`, `BUT`, `WAIT`, `WATCH`, `RUN`, `GO`, `RETURN`, `FAIL`, `AS`, `ON`, `RETRY`, `TIMEOUT`, `WITH`, `PER`, `IN`, `SAMPLE`, `STOP`), in any letter case, and the namespaces `input`, `config`, `run` and `each` are reserved. No scenario name, `AS` name or `PER` variable may be one of them (`P011`).

### Free text and slots

A line is a keyword, then free text, then the places that matter, which are marked:

| Mark | Holds | Known | Example |
|---|---|---|---|
| `{…}` | a **value**: a reference | at run time | `{ticket.issue}` |
| `[…]` | a **name**: a scenario, a line name, a loop variable or a condition | at plan time | `[Escalate ticket]`, `[!valid]` |

The free text of a step line is matched against the step's pattern, as before. The free text of `RUN`, `GO`, `ON`, `AS`, `PER`, `RETURN` and `FAIL` is for the reader and is not checked: only their marks are read. Whether the text says what the marks do is the reviewer's concern.

| Line | Marks it must have |
|---|---|
| `RUN` | exactly one `[scenario]` |
| `GO` | exactly one `[scenario]` |
| `ON` | exactly one `[condition]` |
| `AS` | exactly one `[name]` |
| `PER` | exactly one `[variable]`, then `IN`, then exactly one `{reference}` |
| `RETURN` | exactly one `{reference}` |
| `FAIL` | exactly one `"reason"` in double quotes |

A line with a missing mark, or more marks than it allows, is `S070`. `[` and `]` inside the free text of a step line are ordinary characters.

### Continuation

A step line may go on over several physical lines. A line indented one level deeper than a step line, that does not start with a keyword, `"""` or `|`, continues the step's sentence. Continuation lines come before the step's first sub-line, doc string or table; a continuation after one of them is `S071`. The parts are joined with one space before the sentence is matched.

```gherkin
    THEN the answer to {ticket.issue}
      is written from {evidence.value}
      AS [answer]
```

Only step lines continue. A continuation under any other line is `S071`.

### Comments, tags, doc strings and indentation

Unchanged: `#` comments, `@needs:<tag>` tags, two spaces per level (`S001`, `S002`), doc strings between `"""` (`S003`).

## Structure

```gherkin
@needs:gpu
FEATURE: <name>
  <description lines>

  BACKGROUND:
    <WATCH lines and the global handler>

  <root lines>

  SCENARIO: <name>
    <lines>

  SCENARIO OUTLINE: <name>
    <lines>

    PER [<variable>] IN {<reference>}
      <sub-lines of PER>
```

| Part | Rule |
|---|---|
| `FEATURE: <name>` | The first line; one per file. |
| Description | The lines under `FEATURE:` before the first line that starts with a keyword. |
| `BACKGROUND:` | Optional, before the root lines and the scenarios. It holds `WATCH` lines and at most one global handler: an `ON` whose condition is `[failed]`, with a `GO` under it (`S036` for a second one). |
| **Root lines** | Lines directly under `FEATURE:`, after `BACKGROUND:` and before the first scenario. They are the main flow. A root line after a scenario is `S072`. |
| `SCENARIO: <name>` | A named part, run by `RUN`, `GO`, a route or a handler. |
| `SCENARIO OUTLINE: <name>` | A scenario that runs once per item of a source. It ends with one `PER` line (see [Outlines](#outlines)). |

**The entry.** When the feature has root lines, the run starts at the first root line, and the root lines are stored as a scenario with the name `(root)`, which no feature can write (scenario names may contain letters, digits, spaces, `_` and `-`; anything else is `S073`). When the feature has no root lines, the run starts at the first `SCENARIO`, as in 0.2.0. A feature whose first scenario is an outline and that has no root lines is `K009`: an outline runs only through `RUN`.

The root scenario is the **root scope** (see [Names and references](#names-and-references)). Without root lines, the first scenario is the root scope.

## Step lines and kinds

A step line starts with a step keyword. The keyword picks the kind; the kind picks which steps can match.

| Keyword | Kind | Steps it matches |
|---|---|---|
| `START` | start | steps made with `@start` (class `Start`) |
| `GIVEN`, `WHEN`, `THEN` | task | steps made with `@given`, `@when` or `@then` (classes `Given`, `When`, `Then`); any of the three matches any of the three keywords |
| `AND`, `BUT` | the kind of the step line above | as that line |
| `WAIT` | wait | `@wait` |
| `WATCH` | watch | `@watch` |

- `GIVEN`, `WHEN` and `THEN` mean the same to the engine. The writer chooses the one that reads best: `GIVEN` for what is there, `WHEN` for an action, `THEN` for a result.
- `Given` and `When` are subclasses of `Then`. `StepDef.keyword` keeps the word of the decorator (`Given`, `When`, `Then`) for the catalog; matching uses `StepDef.kind`.
- **`START`** is what `When` was in 0.2.0: the trigger, with read-only capabilities only (`K003`). It is the first root line, or the first line of the first scenario when there are no root lines (`K002`).
- `AND` or `BUT` as the first line of a block is `S060`. An `AND` under a `RUN` or `GO` is `S060` too: it repeats a step keyword only.

## Control lines

| Line | Meaning |
|---|---|
| `RUN … [S] …` | Call scenario S, then continue. When S is an outline, run it once per item of its source and continue after the last pass. |
| `GO … [S] …` | Jump to S in the same frame. Does not come back. |
| `RETURN … {ref} …` | Last line of a scenario: the value of this call. |
| `FAIL … "reason" …` | Fail here. |

`RUN` and `GO` targets are scenario names written as in their `SCENARIO:` line (`K004` when unknown; the hint names the closest). A `GO`, route or handler whose target is an outline is `K010`.

A `GO` that may come back to its own line needs a cap, written inside the `GO` line: `GO back to [Fix] AT MOST 3 TIMES` (`P013` without it). The cap is the same as `, at most N times` in 0.2.0.

## Sub-lines

| Sub-line | Under | Meaning |
|---|---|---|
| `AS … [name]` | a step line, `RUN` | The name of the line's outputs. |
| `ON … [condition]` with one `GO … [S]` under it | a step line, `RUN` (only `[failed]`), `BACKGROUND` (only `[failed]`) | A route: when the condition holds, go to S. |
| `RETRY <n> TIMES EVERY <d>` | `THEN`-kind lines, `WAIT` | Override the step's retry. |
| `TIMEOUT <d>` | `THEN`-kind lines, `WAIT` | Override the step's timeout. |
| `WITH <driver> = <binding>` | a step line | Use another binding for this line. |
| `"""` … `"""` | a step line | A doc string, passed to `text`. |
| `\| … \|` rows | a step line | A data table, passed to `table` ([Data tables](#data-tables)). |

A sub-line under a line it does not belong to is `S034`; given twice, `S031` (`ON` may be given many times).

### `ON` and its `GO`

```gherkin
    WHEN the ticket {ticket.issue} is validated
      ON the ticket is not [!valid]
        GO to [Invalid ticket]
      ON the ticket is [level = poor]
        GO to [Poor ticket]
```

An `ON` has exactly one `GO` line under it, indented one level deeper (`S074` for none, two, or another line). A `GO` under an `ON` is the route's jump; it may carry a cap. Routes under one line are tried top to bottom; the first that holds wins.

### Conditions

| Condition | Holds when |
|---|---|
| `[failed]` | the line failed: the local handler. Under `BACKGROUND`: the global handler. |
| `[name]` | `name` is a `bool` output of the step and it is true, or `name` is a code the step declares, by name, and the step returned it |
| `[!name]` | `name` is a `bool` output and it is false |
| `[<n>]` | the step returned code `n` (`0` or a declared code) |
| `[output = value]`, `[output != value]` | the output equals, or does not equal, the value (converted to the output's type) |
| `[output < n]`, `<=`, `>`, `>=` | a number output compared with a number |
| `[output contains value]` | a `str` output contains the text, or a `list` output contains the item |

A value may be written bare (`poor`, `60`, `true`) or in double quotes (`"two words"`). A condition that does not parse is `S075`. A condition that names an undeclared output or code, uses an operator that does not fit the output's type, or where `[name]` is both a `bool` output and a code name, is `P026`.

## Names and references

### Scopes

Every line belongs to the scenario it is written in. **Line names are local to their scenario.** The lines of the root scope (the root lines, or the first scenario when there are none) are visible everywhere.

- A line's name is its `AS` name. Without `AS`, a step line is named after its step (`step.name`, as in 0.2.0), and a `RUN` line after its target scenario in snake_case.
- Names are unique within a scenario (`P010`). A name in another scenario may not equal a name of the root scope (`P010`, the hint names both lines). Two other scenarios may use the same name.
- A `RUN` line may have the snake_case name of its own target (as in 0.2.0); no other line may have the snake_case name of a scenario (`P010`).

### Reading a value

| Form | Reads |
|---|---|
| `{name.output}` | an output of the line `name` in this scenario, else in the root scope |
| `{scenario.name.output}` | an output of the line `name` of another scenario; `scenario` is that scenario's name in snake_case (`Triage ticket` is `triage_ticket`) |
| `{x}`, `{x.field}` | the `PER` variable `x` and a field of it ([Outlines](#outlines)) |
| `{input.x}`, `{config.a.b}`, `{run.id}`, `{run.failure.*}` | unchanged |

`{a.b…}` is resolved in this order: (1) a line named `a` in this scenario, (2) a line named `a` in the root scope, (3) a `PER` variable named `a` visible here, (4) a scenario whose snake_case name is `a`, then `b` is a line of that scenario. A reference that fits none is `D001`. A reference to a line of another scenario written without its scenario (`{answer.file}` read in scenario B while `answer` is a line of scenario A) is `D012`, and the hint gives `{a.answer.file}`.

Because (1) and (2) come before (4), a `RUN` line that keeps the default name of its target (`RUN [Triage ticket]` is `triage_ticket`) hides that scenario's lines from qualified reads in the same scopes: `{triage_ticket.validation.problems}` then reads an output `validation` of the `RUN` line (`D003`). Name such a `RUN` line with `AS`.

`{each.x}` is no longer written; it is `D006` with the hint `{x}`.

The data-flow checks (`D001`, `D002`, `D003`, `D004`, `D010`) apply to every form, as in 0.2.0.

### Context keys

The run context stores a line's outputs under its **key**: its name for a line of the root scope, `<scenario>.<name>` for any other line (`gather_evidence.passages`). The planner turns every reference into a reference to a key, so the engine looks up keys only. `BoundLine` gets `key`; `ref_name` stays the written name and names step folders and events. `Run.outputs(key)` in `skein.testing` takes the key.

## Outlines

```gherkin
  SCENARIO OUTLINE: Triage ticket
    WHEN the ticket {ticket.issue} about {ticket.company} is validated
    RETURN {answer.file}

    PER [ticket] IN {input.tickets}
      SAMPLE 20
```

### The `PER` line

- It is the last line of an outline, after the body; the body may end with `RETURN`. An outline without a `PER` line, with two, or a `PER` line in a plain scenario or among the body lines, is `S076`.
- `PER [x] IN {ref}`: `x` is the loop variable; `{ref}` is the source, read when a `RUN` line runs the outline, in the frame of that `RUN` line. The data-flow checks of `{ref}` are made at every `RUN` line that runs the outline.
- `RUN [Outline]` runs one pass per item, in order, each in its own frame on a branch of the caller's context, as `Each` did in 0.2.0. The `Each` control line is removed.

### Sources

| Source value | Items | Sub-line |
|---|---|---|
| a list | its elements | none (`S038` for `IN BATCHES OF` or `IN CHUNKS OF`) |
| a `Rows` value | `Slice`s of `IN BATCHES OF n` rows; **1 by default** | `IN BATCHES OF n` (optional) |
| a list file: a path (text) or a `File`, without `IN CHUNKS OF` | as `Rows`; the run indexes the file first ([Indexing](#indexing)) | `IN BATCHES OF n` (optional) |
| a file with `IN CHUNKS OF <size>` | `Chunk`s | `IN CHUNKS OF <size>` (required for bytes) |

A list file is one whose extension is `.csv`, `.tsv`, `.jsonl`, `.json`, `.yaml`, `.yml` or `.txt`. A path with another extension and no `IN CHUNKS OF` is `S039` at plan time when the value is known (a literal or a given input), and fails the `RUN` line with reason `error` otherwise.

### Sub-lines of `PER`

| Sub-line | Meaning | Default |
|---|---|---|
| `IN BATCHES OF <n>` | rows per pass | 1 |
| `IN CHUNKS OF <size>` | bytes per pass | none |
| `SAMPLE <n>` | run only `n` items, chosen as `sorted(random.Random(0).sample(range(count), min(n, count)))`, so the same items every time | all items |
| `STOP ON FAILURE` | a failed pass fails the `RUN` line and no later pass runs | a failed pass is recorded and the next pass runs |

`skein run --sample <n>` (and `run_feature(..., sample=n)`) applies `SAMPLE <n>` to every `PER` line that has no `SAMPLE` of its own. The plan records the sample, so a sampled and an unsampled run of the same feature have different plan hashes.

### Outputs of a `RUN` line that runs an outline

| Output | Type | Value |
|---|---|---|
| `results` | `list` | the `RETURN` value of each pass in item order; `None` for a failed pass or a pass without `RETURN` |
| `failed` | `int` | the number of failed passes |
| `rejected` | `File \| None` | `rejected.jsonl`: one record per failed pass, `{"pass", "item", "reason", "message", "step"}`, written by a job ([below](#the-engine-writes-no-data)); `None` when no pass failed, so it is read as `{triage.rejected?}` |
| `rows` | `Rows` | only when the run indexed the source |

The cap on `results` ([19, rule 7](19-large-sources.md#the-rules)) is unchanged. The run log gets one record `pass.finished` per pass: `line`, `pass`, `item`, `status` (`passed` or `failed`) and `path` (the scenarios the pass went through).

A plain `RUN` (not an outline) still has the single output `value`.

### The engine writes no data

The engine sends jobs and decides what runs next. It reads and writes only its own records: the journal, `run.json`, the context snapshots and the run log. **Every file a feature can read is made by a job**, which runs on an executor like any step, wherever that executor is. So the engine is never the place where data passes through, and never the one machine whose disk or memory a large run fills.

For an outline this means:

| Work | Done by |
|---|---|
| indexing a list file | the job of `skein.builtin.rows:IndexRows` ([Indexing](#indexing)) |
| reading one row for `{x.field}` | the worker of the step that reads it |
| writing `rejected.jsonl` | one job of `skein.builtin.rows:WriteRejected` (pattern `write the rejected passes {records:json}`, output `file: File`), sent when the last pass ends and at least one pass failed. Its parameter is the list of records the engine kept for the failed passes (small: no data, only the numbers and messages of the failures). |

`WriteRejected` is safe, is retried like a safe step, and cannot be matched by a feature line. When it fails, the `RUN` line fails with its failure.

### Loop variables

| Source | `{x}` | `{x.field}` |
|---|---|---|
| a list | the element | a key of the element, when it is a dict |
| rows, 1 per pass | the row, as a dict | the column `field` of the row |
| rows, more than 1 per pass | the `Slice` | `D014` |
| bytes | the `Chunk` | `D014` |

- `x` is visible in the outline and in every scenario a pass reaches through `RUN`, `GO`, routes and local handlers, never in the global handler (`D006`).
- A reference of one part (`{x}`) is allowed only for a loop variable (`D011`).
- **Rows are read by the worker, never by the engine.** For rows, `{x}` and `{x.field}` may only fill a whole step parameter or a whole table cell. The engine passes `{"$row": <Slice>, "field": <name or null>}`; the worker reads the one row with `skein.rows.read` and passes the value. `{x.field}` of rows inside a template, in `RETURN`, in a `PER` source or in a condition is `D013`.
- A column that the header of the file does not have fails the index job, naming the column and the line that reads it, before any pass runs.

### Indexing

When the source of an outline is a list file, the `RUN` line first runs one job of the built-in step `skein.builtin.rows:IndexRows` (pattern `index the rows of {data:file} with the fields {fields:list}`). The job:

1. reads the file once with `skein.rows.index` (a CSV, TSV, JSONL or text file is streamed line by line, so its memory does not grow with its size) and writes a copy of it (JSON and YAML as JSONL) and the offsets file into its workdir;
2. checks that every column read as `{x.field}` anywhere in the feature is in the header (CSV and TSV) or in the first record (JSONL, JSON, YAML); text rows have no fields;
3. returns `rows: Rows`, committed under the `RUN` line's key before the first pass.

The job is a normal job: it has a step folder, an attempt, a `step.started` and a `step.finished` record, and it is retried like a safe step. The built-in step cannot be matched by a feature line. `skein.rows` is new in the core and uses only the standard library and PyYAML: `index(path, out_dir, format="") -> dict` (the fields of `Rows`) and `read(rows, start, stop) -> list`. A CSV or TSV record that spans two lines fails indexing, naming its line ([19, rule 6](19-large-sources.md#the-rules)).

Resume rebuilds the source of an indexed outline from the `rows` output the line committed and the first `call` record of the line.

## Data tables

```gherkin
    WHEN the agent answers {ticket.issue}
      | field  | values             |
      | status | replied, escalated |
      | source | {passages.file}    |
```

- The first row is the header. Every row has as many cells as the header (`S077`). Cells are split on `|`; `\|` is a `|` inside a cell; cells are trimmed.
- The step receives `table: list[dict[str, Any]]`, one dict per row after the header, keyed by the header.
- A cell is text, unless it holds references: a cell that is exactly one reference is that value; a cell with text and references is a template (text). A cell that is a row field is passed as `$row`, as for parameters.
- A step takes a table when its main method has a parameter named `table`; a table under a step that does not is `P030`. A line with both a doc string and a table is `S078`.
- `BoundLine.params["table"]` is a new binding, `Table(header, rows)`, in `model/binding.py`, where each cell is a `Literal`, a `Reference` or a `Template`.

## Validation rules

A step declares rules for its parameters and its outputs. The worker checks them; the step code does not.

```python
@then(
    "the answer to {issue} is written from {evidence:file}",
    rules={"issue": "required|text|max:20000"},
    outputs={
        "status": "required|in:replied,escalated|convert",
        "response": "required|text|max:4000",
        "file": File,
    },
)
```

- `rules` maps a parameter to a rule string. An `outputs` value is a type, as before, or a rule string. A rule string is rules separated by `|`.
- The type of an output with a rule string comes from its type rule: `text`, `date`, `email`, `url` and `in` give `str`, `int` gives `int`, `number` gives `float`, `bool` gives `bool`, `list` gives `list`, `dict` gives `dict`. A rule string without a type rule gives `str`.

| Rule | Checks |
|---|---|
| `required` | the value is present and not empty (`None`, `""`, `[]` and `{}` are empty). Without it, an empty value passes every other rule. |
| `text`, `int`, `number`, `bool`, `list`, `dict` | the type. `number` accepts an `int` and gives a `float`. |
| `date:<format>` | text that is a date in `<format>`. The format uses `Y`, `m`, `d`, `H`, `i`, `s`; other characters stand for themselves. |
| `email`, `url` | text with one `@` and a dot after it; text that starts with `http://` or `https://` and has a host |
| `in:a,b,c` | one of the values |
| `min:n`, `max:n` | for text and lists the length, for numbers the value |
| `regex:<pattern>` | `re.fullmatch`; it must be the last rule, and its pattern is everything after `regex:`, `\|` included |
| `convert` | before the other checks, change a value that can be changed: trim text; `"12"` to `12` for `int`; an `int` or numeric text to `float` for `number`; `true`, `false`, `yes`, `no`, `1`, `0` to `bool`; a value of `in` in other letter case to the declared value; a date in ISO 8601, `Y/m/d`, `d-m-Y` or `d.m.Y` to the declared format |

- A parameter that breaks its rules fails the line before the step runs, with reason `failed`: running again cannot help, so it is not retried. An output that breaks them fails the line after the step ran, with reason `error`, and nothing is committed; a safe step is retried, since a model may answer correctly the second time. The message lists every broken rule of every value: `issue: required; status: not one of replied, escalated`.
- A literal parameter is checked at plan time (`P031`).
- A rule string that does not parse raises `TypeError` when the step class is defined, naming the step, the field and the rule.
- `skein.sdk.rules` holds `parse(text) -> Rules`, `check(value, rules) -> tuple[Any, list[str]]` (the converted value and the broken rules) and `type_name(rules) -> str`. `StepDef` gets `rules: dict[str, str]` and `output_rules: dict[str, str]`, both part of the step hash.
- The catalog and the wiki pages show the rules next to each parameter and output.

## The result cache

A step that is safe to repeat and whose answer depends only on its parameters (a model call, a pure transformation) can ask for its results to be reused:

```python
@then("the answer to {issue} is written from {evidence:file}", cache=True, ...)
```

- `cache=True` on a step that is not safe on a line is `P032`.
- **Key**: the SHA-256 of the canonical JSON of: the step hash; the job's parameters, where every file-like value is replaced by a hash of its content (a `File` by the SHA-256 of its bytes, a `Rows` by its `sha256`, `count`, `format` and `header`, a `Slice` by those and `start` and `stop`, a `Chunk` by the SHA-256 of its bytes, a `$row` by the row's JSON); for each driver its binding name, `use` and non-secret settings; and the value of each non-secret environment variable the step reads (`env`, an unset one as null). Secrets are never part of the key.
- **Store**: `<runs>/.cache/<key[:2]>/<key>/` holds `result.json` and `files/`, written by the worker after a successful attempt (code 0, not a dry run). Writing is atomic: a temporary folder, then a rename.
- **Hit**: the worker finds the key before running the step, copies the files into the job's workdir, rewrites `File` outputs to them, and returns the stored result with `cached: true`. The step does not run, no driver is built, and the result has no metrics. `result.json` of the attempt and the run log's `step.finished` record carry `cached: true`.
- It is computed by the worker, which may read data; the engine passes `options["cache"]`.
- **On or off**: `[skein] cache = true` by default; `skein run --no-cache` turns it off for one run; `run_feature(..., cache=False)` is the default in tests. `skein cache clear` removes `<runs>/.cache/`.
- A cached result is not a replay: resume works as before, and a resumed run may hit the cache again.

## Problem codes

New:

| Code | Problem |
|---|---|
| `S069` | a keyword that is not in capitals |
| `S070` | a missing mark, or too many, on `RUN`, `GO`, `ON`, `AS`, `PER`, `RETURN` or `FAIL` |
| `S071` | a continuation line after a sub-line, or under a line that is not a step line |
| `S072` | a root line after a scenario |
| `S073` | a scenario name with a character other than letters, digits, spaces, `_` and `-` |
| `S074` | an `ON` without exactly one `GO` under it, or a `GO` sub-line not under an `ON` |
| `S075` | a condition that does not parse |
| `S076` | an outline without one `PER` line at its end, or a `PER` line in the wrong place |
| `S077` | a table row that does not end with `\|`, or with a different number of cells than the header |
| `S078` | a doc string and a table under one line |
| `K009` | a feature that would start at an outline |
| `K010` | a `GO`, a route or a handler whose target is an outline |
| `D011` | a one-part reference that is not a loop variable |
| `D012` | a line of another scenario read without the scenario's name |
| `D013` | a row field where only the worker can read it is used elsewhere |
| `D014` | a field of a `Slice` or a `Chunk` |
| `P030` | a table under a step that takes none |
| `P031` | a literal parameter that breaks the step's rules |
| `P032` | `cache=True` on a line that is not safe |

Changed: `K002` names `START`; `S033` is removed (there is no `Keep going`); `S038` and `S039` speak of `PER`; `D006` speaks of loop variables; `P013`'s hint shows `AT MOST N TIMES`.

## From 0.2.0 to 0.2.1

| 0.2.0 | 0.2.1 |
|---|---|
| `Feature:`, `Background:`, `Scenario:` | `FEATURE:`, `BACKGROUND:`, `SCENARIO:` |
| `When` (the trigger) | `START` |
| `Then`, `And`, `But`, `Wait`, `Watch` | `THEN`, `AND`, `BUT`, `WAIT`, `WATCH` (and `GIVEN`, `WHEN` as task keywords) |
| `As: x` | `AS [x]` |
| `On <code> go to: S` | `ON [<code>]` + `GO to [S]` |
| `On out is v go to: S` / `is not` | `ON [out = v]` / `ON [out != v]` + `GO to [S]` |
| `On fail go to: S` (a line, Background) | `ON [failed]` + `GO to [S]` |
| `, at most N times` | `AT MOST N TIMES` at the end of the `GO` line |
| `Go to: S` | `GO to [S]` |
| `Run "S"` | `RUN [S]` |
| `Each x in {r} run "S"` + `In batches of n`, `Keep going` | `RUN [S]` (with `AS`), and S becomes `SCENARIO OUTLINE` ending with `PER [x] IN {r}` + `IN BATCHES OF n`; without `Keep going`, add `STOP ON FAILURE` |
| `{each.x}` | `{x}` |
| `Return {r}`, `Fail with "r"` | `RETURN {r}`, `FAIL with "r"` |
| `@when` (start steps), class `When` | `@start`, class `Start` |

`scripts/migrate_features.py` (task T13.6) does these changes on `.feature` files and on feature text inside Python test files.

**The interface stays 0.** The step contract changes (`@start`, `@given`, `@when`, `rules`, `table`, `cache`), and [18](18-interface-and-packages.md) says an interface change means 1.0.0. No package has been released against interface 0 (skein-drivers and skein-steps have no code yet), so 0.2.1 changes interface 0 in place. This is recorded in `DECISIONS.md`. From the first released package on, the rule of docs/18 applies without exception.

**Runs started on 0.2.0 cannot be resumed on 0.2.1**: their plan hash no longer matches.

**Not in 0.2.1**, recorded in `DECISIONS.md`: passes that run at the same time (`IN PARALLEL n`; it needs its own design of the frame stack and the journal); a route on an `in:` value by the value alone (`[poor]` for `[level = poor]`); a declared `Inputs:` section.
