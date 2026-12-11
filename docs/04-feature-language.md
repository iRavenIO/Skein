# 04 · Feature language

A feature file is plain text, indented with two spaces. It reads like a plan of the code: a **keyword** in capitals, free text for the reader, and **marked places** for what the engine reads. The text of a step line must match one step pattern exactly. `skein list steps` shows the sentences that exist, and an unknown line is reported with the closest patterns.

The change that made this language is recorded in [20](20-language-0.2.1.md), with the table that moves a feature from 0.2.0 to 0.2.1 (`scripts/migrate_features.py` does it).

## Keywords are written in capitals

Every keyword is written in capital letters, its first word and every word that completes it. A word in small letters is ordinary text, wherever it stands. A line whose first word is a keyword in small or mixed letters (`Then`, `then`, `Scenario:`) is `S069`, and the hint gives the word in capitals.

| Group | Keywords |
|---|---|
| Structure | `FEATURE:`, `BACKGROUND:`, `SCENARIO:`, `SCENARIO OUTLINE:` |
| Step lines | `START`, `GIVEN`, `WHEN`, `THEN`, `AND`, `BUT`, `WAIT`, `WATCH` |
| Control lines | `RUN`, `GO`, `RETURN`, `FAIL` |
| Sub-lines of a line | `AS`, `ON`, `RETRY … TIMES EVERY`, `TIMEOUT`, `WITH` |
| The outline line and its sub-lines | `PER … IN`, `IN BATCHES OF`, `IN CHUNKS OF`, `SAMPLE`, `STOP ON FAILURE` |
| Inside a `GO` line | `AT MOST … TIMES` |

The keywords, in any letter case, and the namespaces `input`, `config`, `run` and `each` are reserved: no scenario name, `AS` name or `PER` variable may be one of them (`P011`).

## The keyword of a step line decides the kind

| Keyword | Kind | Steps it matches |
|---|---|---|
| `START` | start | steps made with `@start` (class `Start`) |
| `GIVEN`, `WHEN`, `THEN` | task | steps made with `@given`, `@when` or `@then` (classes `Given`, `When`, `Then`); any of the three matches any of the three keywords |
| `AND`, `BUT` | the kind of the step line above | as that line |
| `WAIT` | wait | `@wait` |
| `WATCH` | watch | `@watch`; Background only |
| `RUN`, `GO`, `RETURN`, `FAIL` | scenario | built-in control; no step |

`GIVEN`, `WHEN` and `THEN` mean the same to the engine; the writer chooses the one that reads best: `GIVEN` for what is there, `WHEN` for an action, `THEN` for a result. Each kind owns its keywords ([06](06-kinds.md)); the parser gets the keyword table from the kinds. `AND` or `BUT` as the first line of a block, or under a `RUN`, `GO`, `RETURN` or `FAIL` line, is `S060`.

## A complete feature

```gherkin
# features/route-new-mr.feature
@needs:network:internal
FEATURE: Route new merge requests
  Sends each new merge request to the right reviewers.

  BACKGROUND:
    WATCH every step
    WATCH the budget before each step
    ON [failed]
      GO to [Report the failure]

  SCENARIO: Main
    START a merge request is opened in {input.repo}
    THEN collect the changed files of {input.mr_iid}
      AS [collect]
      RETRY 5 TIMES EVERY 10 s
    AND classify the risk of {collect.diff} as low, medium, high
      ON [high_risk]
        GO to [Ask for approval]
    GO to [Assign reviewers]

  SCENARIO: Ask for approval
    WAIT for approval from {config.owners.lead}
      TIMEOUT 2 h
    GO to [Assign reviewers]

  SCENARIO: Assign reviewers
    THEN assign 2 reviewers from {config.gitlab.group}
    AND comment {classify.reason} on {input.mr_iid}

  SCENARIO: Report the failure
    THEN notify the channel {config.team.channel} about {run.failure.step}
```

## Fan-out, return values and a capped loop

```gherkin
FEATURE: Readiness score

  SCENARIO: Main
    THEN list the checks in {config.checks_file}
    RUN [Score one check]
      AS [scores]
    THEN sum {scores.results}
      ON [total < 60]
        GO to [Fix]

  SCENARIO OUTLINE: Score one check
    THEN score the check {check}
    RETURN {score.value}

    PER [check] IN {list_checks.checks}
      STOP ON FAILURE

  SCENARIO: Fix
    THEN fix the failing checks
      AS [fix_patch]
    AND judge the fix with the rubric
      """
      Pass if every failing check passes and none was removed.
      """
      ON [rejected]
        GO to [Fix] AT MOST 3 TIMES
```

After `RUN [Score one check]`, `{scores.results}` is the list of returned values in item order, for example `[8, 5, 9]`. `Score one check` is an outline: it runs once per item of the list that its `PER` line reads.

## Structure

```text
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
| `SCENARIO: <name>` | A named part, run by `RUN`, `GO`, a route or a handler. Names are unique (`S062`) and have letters, digits, spaces, `_` and `-` only (`S073`). |
| `SCENARIO OUTLINE: <name>` | A scenario that runs once per item of a source. It ends with one `PER` line ([Outlines](#outlines)). |
| `@needs:<tag>` | Above `FEATURE:`, a scenario or a line: what the place that runs these lines must offer ([16](16-placement.md)). |
| `#` | A comment, anywhere. |

**The entry.** When the feature has root lines, the run starts at the first root line, and the root lines are stored as a scenario with the name `(root)`, which no feature can write. When it has none, the run starts at the first `SCENARIO`. A feature whose first scenario is an outline and that has no root lines is `K009`: an outline runs only through `RUN`. The root scenario is the **root scope** ([Names](#names-and-references)); without root lines, the first scenario is the root scope.

## Free text and marked places

A line is a keyword, then free text, then the places that matter, which are marked:

| Mark | Holds | Known | Example |
|---|---|---|---|
| `{…}` | a **value**: a reference | at run time | `{ticket.issue}` |
| `[…]` | a **name**: a scenario, a line name, a loop variable or a condition | at plan time | `[Escalate ticket]`, `[!valid]` |

The free text of a step line is matched against the step's pattern. The free text of `RUN`, `GO`, `ON`, `AS`, `PER`, `RETURN` and `FAIL` is for the reader and is not checked: only their marks are read. A line with a missing mark, or more marks than it allows, is `S070`; `[` and `]` inside the free text of a step line are ordinary characters.

| Line | Marks it must have |
|---|---|
| `RUN` | exactly one `[scenario]` |
| `GO` | exactly one `[scenario]` |
| `ON` | exactly one `[condition]` |
| `AS` | exactly one `[name]` |
| `PER` | exactly one `[variable]`, then `IN`, then exactly one `{reference}` |
| `RETURN` | exactly one `{reference}` |
| `FAIL` | exactly one `"reason"` in double quotes |

**Continuation.** A step line may go on over several physical lines. A line indented one level deeper than a step line, that does not start with a keyword, `"""` or `|`, continues the step's sentence. Continuation lines come before the step's first sub-line, doc string or table; after one of them, or under any line that is not a step line, it is `S071`. The parts are joined with one space before the sentence is matched.

```gherkin
FEATURE: Continuation
  SCENARIO: Main
    THEN comment {input.name}
      on {input.mr_iid}
      AS [commented]
```

### Control lines

| Line | Meaning |
|---|---|
| `RUN … [S] …` | Call scenario S, then continue. When S is an outline, run it once per item of its source and continue after the last pass. |
| `GO … [S] …` | Jump to S in the same frame. Does not come back. |
| `RETURN … {ref} …` | Last line of a scenario: the value of this call. |
| `FAIL … "reason" …` | Fail here. |

`RUN` and `GO` targets are scenario names written as in their `SCENARIO:` line (`K004` when unknown; the hint names the closest). A `GO`, route or handler whose target is an outline is `K010`. A `GO` that may come back to its own line needs a cap written inside the `GO` line: `GO back to [Fix] AT MOST 3 TIMES` (`P013` without it).

### Sub-lines

| Sub-line | Under | Meaning |
|---|---|---|
| `AS … [name]` | a step line, `RUN` | The name of the line's outputs. |
| `ON … [condition]` with one `GO … [S]` under it | a step line, `RUN` (only `[failed]`), `BACKGROUND` (only `[failed]`) | A route: when the condition holds, go to S. |
| `RETRY <n> TIMES EVERY <d>` | `THEN`-kind lines, `WAIT` | Override the step's retry. |
| `TIMEOUT <d>` | `THEN`-kind lines, `WAIT` | Override the step's timeout. For `WAIT`: the total deadline. |
| `WITH <driver> = <binding>` | a step line | Use another configured binding of a driver for this line. |
| `""" … """` | a step line | A doc string, passed to the step's `text` parameter. |
| `\| … \|` rows | a step line | A data table, passed to `table` ([Data tables](#data-tables)). |

A sub-line under a line it does not belong to is `S034`; given twice, `S031` (`ON` may be given many times). `RETRY <n> TIMES EVERY <d>` sets the total attempt limit and a fixed delay; it does not change which reasons the step retries. Durations use `ms`, `s`, `min`, `h` or `d`, for example `500 ms` or `1.5 min` (`S032` otherwise). Tabs and odd indentation are syntax problems (`S001`, `S002`).

### `ON` and its `GO`

```gherkin
FEATURE: Routes
  SCENARIO: Main
    THEN collect the changed files of {input.mr_iid}
      AS [collect]
    THEN classify the risk of {collect.diff} as low, medium, high
      ON the risk is [high_risk]
        GO to [Ask for approval]
      ON the risk is [risk = low]
        GO to [Done]
    GO to [Done]

  SCENARIO: Ask for approval
    WAIT for approval from {config.owners.lead}

  SCENARIO: Done
    THEN comment all done on {input.mr_iid}
```

An `ON` has exactly one `GO` line under it, indented one level deeper (`S074` for none, two, or another line; a `GO` sub-line anywhere else is `S074` too). A `GO` under an `ON` is the route's jump; it may carry a cap. Routes under one line are tried top to bottom; the first that holds wins; a route tests only the step it stands under.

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

A value may be written bare (`poor`, `60`, `true`) or in double quotes (`"two words"`). A condition that does not parse is `S075`. A condition that names an undeclared output or code, uses an operator that does not fit the output's type, or where `[name]` is both a `bool` output and a code name, is `P026`. The planner and the engine share these rules in `sdk/routes.py`.

## Outlines

```gherkin
FEATURE: Outline
  THEN list the checks in {config.checks_file}
  RUN [Score one check]
    AS [scores]

  SCENARIO OUTLINE: Score one check
    THEN score the check {check}
    RETURN {score.value}

    PER [check] IN {list_checks.checks}
      SAMPLE 20
```

- `PER [x] IN {ref}` is the last line of an outline, after the body; the body may end with `RETURN`. An outline without a `PER` line, with two, or a `PER` line in a plain scenario or among the body lines, is `S076`.
- `x` is the loop variable; `{ref}` is the source, read when a `RUN` line runs the outline, in the frame of that `RUN` line. The data-flow checks of `{ref}` are made at every `RUN` line that runs the outline.
- `RUN [Outline]` runs one pass per item, in order, each in its own frame on a branch of the caller's context ([03](03-execution.md)).

| Source value | Items | Sub-line |
|---|---|---|
| a list | its elements | none (`S038` for `IN BATCHES OF` or `IN CHUNKS OF`) |
| a `Rows` value | `Slice`s of `IN BATCHES OF n` rows; **1 by default** | `IN BATCHES OF n` (optional) |
| a list file: a path (text) or a `File`, without `IN CHUNKS OF` | as `Rows`; the run indexes the file first ([19](19-large-sources.md)) | `IN BATCHES OF n` (optional) |
| a file with `IN CHUNKS OF <size>` | `Chunk`s | `IN CHUNKS OF <size>` (required for bytes) |

A list file has the extension `.csv`, `.tsv`, `.jsonl`, `.json`, `.yaml`, `.yml` or `.txt`. A path with another extension and no `IN CHUNKS OF` is `S039` at plan time when the value is known (a literal or a given input), and fails the `RUN` line with reason `error` otherwise.

| Sub-line of `PER` | Meaning | Default |
|---|---|---|
| `IN BATCHES OF <n>` | rows per pass (`n ≥ 1`) | 1 |
| `IN CHUNKS OF <size>` | bytes per pass; units `B`, `KB`, `MB`, `GB` (powers of 1024) | none |
| `SAMPLE <n>` | run only `n` items, chosen as `sorted(random.Random(0).sample(range(count), min(n, count)))`, so the same items every time | all items |
| `STOP ON FAILURE` | a failed pass fails the `RUN` line and no later pass runs | a failed pass is recorded and the next pass runs |

A bad number or size, or both `IN BATCHES OF` and `IN CHUNKS OF`, is `S038`. `skein run --sample <n>` applies `SAMPLE <n>` to every `PER` line that has no `SAMPLE` of its own; the plan records the sample, so a sampled and an unsampled run have different plan hashes.

The outputs of a `RUN` line that runs an outline:

| Output | Type | Value |
|---|---|---|
| `results` | `list` | the `RETURN` value of each pass in item order; `None` for a failed pass or a pass without `RETURN` |
| `failed` | `int` | the number of failed passes |
| `rejected` | `File \| None` | `rejected.jsonl`: one record per failed pass, `{"pass", "item", "reason", "message", "step"}`, written by a job; `None` when no pass failed, so it is read as `{triage.rejected?}` |
| `rows` | `Rows` | only when the run indexed the source |

The cap on `results` ([19](19-large-sources.md)) applies. The run log gets one record `pass.finished` per pass ([17](17-settings-and-services.md)). A plain `RUN` has the single output `value`.

**The engine writes no data.** The engine sends jobs and decides what runs next. Every file a feature can read is made by a job: indexing a list file is a job of `skein.builtin.rows:IndexRows`, writing `rejected.jsonl` is a job of `skein.builtin.rows:WriteRejected`, and the row of `{x.field}` is read by the worker of the step that gets it. Neither built-in step can be matched by a feature line.

### Loop variables

| Source | `{x}` | `{x.field}` |
|---|---|---|
| a list | the element | a key of the element, when it is a dict |
| rows, 1 per pass | the row, as a dict | the column `field` of the row |
| rows, more than 1 per pass | the `Slice` | `D014` |
| bytes | the `Chunk` | `D014` |

`x` is visible in the outline and in every scenario a pass reaches through `RUN`, `GO`, routes and local handlers, never in the global handler (`D006`). For rows, `{x}` and `{x.field}` may only fill a whole step parameter or a whole table cell; elsewhere (a template, `RETURN`, a `PER` source) it is `D013`. A column that the header of the file does not have fails the index job, naming the column and the line that reads it, before any pass runs.

## Data tables

```gherkin
FEATURE: Table
  SCENARIO: Main
    THEN post the checklist on {input.mr_iid}
      | item   | state         |
      | tests  | done          |
      | review | {input.event} |
```

The first row is the header. Every row has as many cells as the header, and ends with `|` (`S077`). Cells are split on `|`; `\|` is a `|` inside a cell; cells are trimmed. The step receives `table: list[dict[str, Any]]`, one dict per row after the header. A cell is text, unless it holds references: a cell that is exactly one reference is that value; a cell with text and references is text. A step takes a table when its main method has a parameter named `table`; a table under a step that does not is `P030`. A line with both a doc string and a table is `S078`.

## Names and references

A `{…}` in a feature line always **reads** a value. It never defines a parameter; parameters are defined only by step patterns in Python.

**Scopes.** Every line belongs to the scenario it is written in. **Line names are local to their scenario.** The lines of the root scope (the root lines, or the first scenario when there are none) are visible everywhere. A line's name is its `AS` name; without `AS`, a step line is named after its step (`step.name`) and a `RUN` line after its target scenario in snake_case. Names are unique within a scenario (`P010`). A name in another scenario may not equal a name of the root scope (`P010`, the hint names both lines); two other scenarios may use the same name. A `RUN` line may have the snake_case name of its own target; no other line may have the snake_case name of a scenario (`P010`).

| Form | Reads |
|---|---|
| `{name.output}` | an output of the line `name` in this scenario, else in the root scope |
| `{scenario.name.output}` | an output of the line `name` of another scenario; `scenario` is that scenario's name in snake_case (`Triage ticket` is `triage_ticket`) |
| `{x}`, `{x.field}` | the `PER` variable `x` and a field of it |
| `{input.x}`, `{config.a.b}`, `{run.id}`, `{run.failure.*}` | a run input; a value of `[config]`; facts about the run |
| `{ref.output?}` | the same, but `None` when it was not produced |

`{a.b…}` is resolved in this order: (1) a line named `a` in this scenario, (2) a line named `a` in the root scope, (3) a `PER` variable named `a` visible here, (4) a scenario whose snake_case name is `a`, then `b` is a line of that scenario. A reference that fits none is `D001`. A line of another scenario read without its scenario (`{answer.file}` read in scenario B while `answer` is a line of scenario A) is `D012`, and the hint gives `{a.answer.file}`. A reference of one part is allowed only for a loop variable (`D011`). `{each.x}` is no longer written: `D006` with the hint `{x}`.

Because (1) and (2) come before (4), a `RUN` line that keeps the default name of its target hides that scenario's lines from qualified reads in the same scopes: name such a `RUN` line with `AS`.

**Context keys.** The run context stores a line's outputs under its **key**: its name for a line of the root scope, `<scenario>.<name>` for any other line (`gather_evidence.passages`). The planner turns every reference into a reference to a key, so the engine looks up keys only. `Run.outputs(key)` in `skein.testing` takes the key; the journal's `commit` records carry it as `reference`.

Rules:

1. A line that runs again in a loop overwrites its outputs: a reference reads the latest execution. Every execution stays on disk.
2. **A reference is bound as a value, never as feature syntax.** The planner matches the line as written and records each parameter as a `Literal`, `Reference`, `Template` or `Table`. A template combines fixed text and references for a string parameter. At run time references are resolved and passed as arguments. Values are never parsed as feature lines, so no output can change which step runs or how a line is read.
3. References cannot appear where control is decided: scenario names in `GO`, `RUN` and routes are fixed text. The graph of a feature is known completely at plan time.
4. Secrets are not reachable: there is no `{env.…}`.

The planner treats a `RUN` result as available on every path when every exit is a `RETURN` line, or only on some paths when only some exits are. The call also exposes outputs committed by the called scenario. A `RETURN` of the entry scenario does not commit its value.

## Rules of the language

- Every line starts with a keyword. `AND` and `BUT` repeat the keyword of the line above and cannot be the first line of a block.
- A `START` line, if there is one, is the first root line, or the first line of the first scenario when there are no root lines (`K002`). A feature without one runs whenever it is invoked.
- `WATCH` lines appear only in Background.
- A scenario ends at its last line. If its frame was pushed by `RUN`, control returns to the caller; otherwise the run ends.
- A jump stays in the current frame ([03](03-execution.md#jumps-and-calls)).
- Calls cannot be recursive: a scenario may not reach itself through `RUN`, directly or through other scenarios. Use a capped route to repeat.
- A jump back to a scenario that can lead to this line again must carry `AT MOST N TIMES`. The count is kept per activation of a scenario (every `RUN`, every pass, and the root frame is one activation) and per `GO`, so a second `RUN` of the same scenario counts from zero. Reaching the cap fails the line with reason `loop_cap`, and nothing of that line is committed. The check follows every jump, including a jump from the global handler back into the feature; a cycle that passes through a capped `GO` is bounded and is not reported.
- Passes of an outline run one after another, in item order. By default a failed pass is recorded and the next pass runs; with `STOP ON FAILURE` the first failed pass fails the line.
- A scenario used as an outline should end with `RETURN`; without it each entry of `results` is `None`.

## How a line finds its step

1. The keyword gives the kind. `AND`/`BUT` take the kind of the line above.
2. The rest of the line is tried against the patterns of **that kind's steps only**, from the step sources listed in `[use] steps` of `skein.toml`, **in that order**. Local folders usually come first. The first letter is matched without regard to case.
3. The first source with a match wins. Two matches inside one source are a plan problem.
4. Steps from packages that are installed but not listed in `[use]` are never considered.

So installing a package cannot change or break an existing feature, a `WAIT` step can never answer a `THEN` line, and a local step overrides a package step simply by having the same kind and pattern in a source that is listed earlier. `skein plan --lock` writes `skein.lock` (line to step id and pattern hash); `skein check` reports any line whose step changed since the lock.

The lock is TOML: one table per feature path, keyed by line number, with `step` and `hash` fields. The hash covers the keyword and pattern. Writing one valid feature keeps other features' entries; `check` also reports an unreadable lock.

## Plan checks

Every one of these is a plan problem: exit status 2, nothing ran.

`skein check` omits missing run input values, so it can check features before a run has inputs. `skein plan` still reports missing values. Its required-input list also includes the `START` step's extra parameters, which have defaults.

| Check | Example of a problem |
|---|---|
| Syntax | a keyword that is not in capitals (`S069`), a line without a keyword, bad indentation, unterminated doc string, a missing mark (`S070`), a misplaced continuation (`S071`), a condition that does not parse (`S075`), a table row with the wrong cells (`S077`) |
| Placement | `START` anywhere but first; `WATCH` outside Background; `AND` with no line above; a root line after a scenario (`S072`); an outline without its `PER` line at the end (`S076`) |
| Matching | a line matches no pattern of its kind in use, or two in one source |
| Parameters | a literal that does not fit the parameter type; a reference whose type does not fit, including a `{config.…}` value or a given `{input.…}` value (`D009`); a literal that breaks the step's rules (`P031`) |
| Config (`D008`) | a `{config.a.b}` path that is not in `[config]`, unless it ends in `?` |
| Nested paths (`D010`) | `{ref.output.key}` where the output is not a `dict` |
| Names | duplicate name in a scope or a clash with the root scope (`P010`); reserved word used (`P011`); unknown scenario (`K004`) in a jump, call, route or handler, with the closest scenario in the hint; a jump, route or handler to an outline (`K010`); a feature that starts at an outline (`K009`) |
| References | no line produces the name (`D001`); a one-part reference that is not a loop variable (`D011`); a line of another scenario read without its scenario (`D012`) |
| Data flow | a reference whose producer runs on **no** path to this line; or on only **some** paths and the reference is not marked `?` |
| Loop variables | a variable read where it is not visible, or in the global handler (`D006`); a row field in a template, `RETURN` or a `PER` source (`D013`); a field of a `Slice` or a `Chunk` (`D014`) |
| Inputs | a referenced `{input.x}` that was not given |
| Loops | a jump back without a cap |
| Calls | a scenario that can reach itself through `RUN` |
| Outline sources (`S038`, `S039`) | `IN BATCHES OF` or `IN CHUNKS OF` on a list, `IN CHUNKS OF` on rows, a size of 0 (`S038`); a known path that is no list file and has no `IN CHUNKS OF` (`S039`); a `{x:slice}` or `{x:chunk}` parameter fed by anything but the variable of a `PER` over rows or a file (`D004`) |
| Handlers | references in the global handler scenario other than `input`, `config`, `run`, or ones marked `?` |
| Tables (`P030`) | a table under a step that takes none |
| Cache (`P032`) | `cache=True` on a line that is not safe |
| Drivers | a driver that is not bound in `skein.toml`; a capability the bound contract does not have |
| Environment | a declared variable that is not set |
| Environment (`P027`) | a secret has a default in `[env]`, after applying the driver's environment-name map |
| Placement | no executor instance offers all of a line's tags; two tags of a line set one setting differently |
| Wait | a `WAIT` step that declares a capability that is neither read-only nor idempotent |
| Start (`K003`) | a `START` step declares a capability that is not read-only |
| Retry | a retry on a step that is not safe, unless the step sets `Retry(unsafe_ok=True)` |
| Routes (`P026`) | a route names an undeclared code or output, uses an operator that does not fit the output type, or a name that is both a `bool` output and a code |
| Dry run (`P028`) | a step that will not execute has outputs but lacks correctly typed `dry_outputs` for every output; this includes every `WAIT` line with outputs |
| Files (`P024`) | a literal file path or a matched symlink leaves the project root |
| Imports (`P025`) | `check --strict` finds a direct import of an I/O module in a step source |

File globs expand in sorted order to project-relative paths. File paths supplied as text, including through `input` or `config`, resolve under the project root; earlier `File` outputs keep run-root paths. Executor tags on `local` and `inline` are accepted, not enforced, and `plan` reports that distinction. A configured `inline` executor is a project problem (`R005`); tests select it through the API.

Placement combines the step's tags, feature and scenario tags, line tags, and `[needs] default`. A step can set `default_needs = False` to omit the project defaults. `[steps.<name>]` can override placement and limits without changing the step's code.
