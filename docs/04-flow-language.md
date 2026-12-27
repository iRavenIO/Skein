# 04 · Flow language

A flow file is plain text, indented with two spaces. It reads like a plan of the code: a **keyword** in capitals, free text for the reader, and **marked places** for what the engine reads. The text of a step line must match one step pattern exactly. `skein list steps` shows the sentences that exist, and an unknown line is reported with the closest patterns.

The syntax is specified in [20](20-language.md), and only there. This document explains how the parts work together.

## Keywords are written in capitals

A word in small letters is ordinary text, wherever it stands: [every keyword](20-language.md#keywords-are-written-in-capitals).

## The keyword of a step line decides the kind

`GIVEN`, `WHEN` and `THEN` mean the same to the engine; the writer chooses the one that reads best: [step lines and kinds](20-language.md#step-lines-and-kinds).

## A complete flow

```skein
# flows/route-new-mr.skein
FLOW: Route new merge requests
  REQUIRES the internal network [network:internal]
  Sends each new merge request to the right reviewers.

  BACKGROUND:
    WATCH every step
    WATCH the budget before each step
    ON the run has [failed]
      GO and tell the team [Report the failure]

  SCENARIO: Main
    START a merge request is opened in {input.repo}
    THEN collect the changed files of {input.mr_iid}
      AS [collect]
      RETRY 5 TIMES EVERY 10 s
    AND classify the risk of {collect.diff} as low, medium, high
      ON a change with a [high_risk]
        GO to a person [Ask for approval]
    GO and find reviewers [Assign reviewers]

  SCENARIO: Ask for approval
    WAIT for approval from {config.owners.lead}
      TIMEOUT 2 h
    GO and find reviewers [Assign reviewers]

  SCENARIO: Assign reviewers
    THEN assign 2 reviewers from {config.gitlab.group}
    AND comment {classify.reason} on {input.mr_iid}

  SCENARIO: Report the failure
    THEN notify the channel {config.team.channel} about {run.failure.step}
```

## Fan-out, return values and a capped loop

```skein
FLOW: Readiness score

  SCENARIO: Main
    THEN list the checks in {config.checks_file}
    RUN the score of each check [Score one check]
      AS [scores]
    THEN sum {scores.results}
      ON a low score [total < 60]
        GO and correct it [Fix]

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
      ON the judge has [rejected] it
        GO and correct it [Fix] AT MOST 3 TIMES
```

After `RUN [Score one check]`, `{scores.results}` is the list of returned values in item order, for example `[8, 5, 9]`. `Score one check` is an outline: it runs once per item of the list that its `PER` line reads.

## Structure

A flow has root lines and scenarios, and starts at the first of them: [structure](20-language.md#structure).

## Free text and marked places

A line is a keyword, free text for the reader, and marks for the engine: `{…}` holds a value that is known at run time, `[…]` a name that is known at plan time: [free text and slots](20-language.md#free-text-and-slots).

### Control lines

`RUN` calls a scenario, `GO` jumps to one: [control lines](20-language.md#control-lines).

### Sub-lines

What stands under a line changes only that line: [sub-lines](20-language.md#sub-lines).

### `ON` and its `GO`

A route tests the line it stands under: [`ON` and its `GO`](20-language.md#on-and-its-go).

### Conditions

A condition tests an output or a code of that line: [conditions](20-language.md#conditions).

## Outlines

An outline is a scenario that runs once per item of its source, one pass after another, each on its own branch of the context: [outlines](20-language.md#outlines).

## Data tables

A step can take small tables of text and values: [data tables](20-language.md#data-tables).

## Names and references

A `{…}` in a flow line always **reads** a value. It never defines a parameter; parameters are defined only by step patterns in Python. The forms and the scopes are in [names and references](20-language.md#names-and-references).

Rules:

1. A line that runs again in a loop overwrites its outputs: a reference reads the latest execution. Every execution stays on disk.
2. **A reference is bound as a value, never as flow syntax.** The planner matches the line as written and records each parameter as a `Literal`, `Reference`, `Template` or `Table`. A template combines fixed text and references for a string parameter. At run time references are resolved and passed as arguments. Values are never parsed as flow lines, so no output can change which step runs or how a line is read.
3. References cannot appear where control is decided: scenario names in `GO`, `RUN` and routes are fixed text. The graph of a flow is known completely at plan time.
4. The value of a secret is not reachable: there is no `{env.…}`, and a secret project setting reaches a step only as the name of its variable ([17](17-settings-and-services.md#project-settings)).

The planner treats a `RUN` result as available on every path when every exit is a `RETURN` line, or only on some paths when only some exits are. The call also exposes outputs committed by the called scenario. A `RETURN` of the entry scenario does not commit its value.

## Rules of the language

- Every line starts with a keyword. `AND` and `BUT` repeat the keyword of the line above and cannot be the first line of a block.
- A `START` line, if there is one, is the first root line, or the first line of the first scenario when there are no root lines (`K002`). A flow without one runs whenever it is invoked.
- `WATCH` lines appear only in Background.
- A scenario ends at its last line. If its frame was pushed by `RUN`, control returns to the caller; otherwise the run ends.
- A jump stays in the current frame ([03](03-execution.md#jumps-and-calls)).
- Calls cannot be recursive: a scenario may not reach itself through `RUN`, directly or through other scenarios. Use a capped route to repeat.
- A jump back to a scenario that can lead to this line again must carry `AT MOST N TIMES`. The count is kept per activation of a scenario (every `RUN`, every pass, and the root frame is one activation) and per `GO`, so a second `RUN` of the same scenario counts from zero. Reaching the cap fails the line with reason `loop_cap`, and nothing of that line is committed. The check follows every jump, including a jump from the global handler back into the flow; a cycle that passes through a capped `GO` is bounded and is not reported.
- Passes of an outline run one after another, in item order; with [`IN PARALLEL {n}`](20-language.md#sub-lines-of-per) up to `n` run at the same time, and the outputs keep the item order. By default a failed pass is recorded and the next pass runs; with `STOP ON FAILURE` the first failed pass fails the line. After the last pass the line fails when more passes failed than `ALLOW` allows, or, without it, when every pass failed.
- A scenario used as an outline should end with `RETURN`; without it each entry of `results` is `None`.

## How a line finds its step

1. The keyword gives the kind. `AND`/`BUT` take the kind of the line above.
2. The rest of the line is tried against the patterns of **that kind's steps only**, from the step sources listed in `[use] steps` of `skein.toml`, **in that order**. Local folders usually come first. The first letter is matched without regard to case.
3. The first source with a match wins. Two matches inside one source are a plan problem.
4. Steps from packages that are installed but not listed in `[use]` are never considered.

So installing a package cannot change or break an existing flow, a `WAIT` step can never answer a `THEN` line, and a local step overrides a package step by having the same kind and pattern in a source that is listed earlier. `skein plan --lock` writes `skein.lock` (line to step id and pattern hash); `skein check` reports any line whose step changed since the lock.

The lock is TOML: one table per flow path, keyed by line number, with `step` and `hash` fields. The hash covers the keyword and pattern. Writing one valid flow keeps other flows' entries; `check` also reports an unreadable lock.

## Plan checks

Every one of these is a plan problem: exit status 2, nothing ran.

`skein check` omits missing run input values, so it can check flows before a run has inputs. `skein plan` still reports missing values. Its required-input list also includes the `START` step's extra parameters, which have defaults.

| Check | Example of a problem |
|---|---|
| Syntax | a keyword that is not in capitals (`S069`), a line without a keyword, bad indentation, unterminated doc string, a missing mark (`S070`), a misplaced continuation (`S071`), a condition that does not parse (`S075`), a table row with the wrong cells (`S077`) |
| Placement | `START` anywhere but first; `WATCH` outside Background; `AND` with no line above; a root line after a scenario (`S072`); an outline without its `PER` line at the end (`S076`) |
| Matching | a line matches no pattern of its kind in use, or two in one source |
| Parameters | a literal that does not fit the parameter type; a reference whose type does not fit, including a `{config.…}` value or a given `{input.…}` value (`D009`); a literal that breaks the step's rules (`P031`) |
| Config (`D008`) | a `{config.a.b}` path that is not in `[config]`, unless it ends in `?` |
| Nested paths (`D010`) | `{ref.output.key}` where the output is not a `dict` |
| Names | duplicate name in a scope or a clash with the root scope (`P010`); reserved word used (`P011`); unknown scenario (`K004`) in a jump, call, route or handler, with the closest scenario in the hint; a jump, route or handler to an outline (`K010`); a flow that starts at an outline (`K009`) |
| References | no line produces the name (`D001`); a one-part reference that is neither a loop variable nor a `pick` line (`D011`); a line of another scenario read without its scenario (`D012`) |
| Data flow | a reference whose producer runs on **no** path to this line; or on only **some** paths and the reference is not marked `?` |
| Loop variables | a variable read where it is not visible, or in the global handler (`D006`); a row field in `RETURN` or a `PER` source (`D013`); a field of a `Slice` or a `Chunk` (`D014`) |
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
| Files (`P037`) | an input, a config value or a path outside the project names a file or folder that does not exist, is of the other kind or cannot be read |
| Imports (`P025`) | `check --strict` finds a direct import of an I/O module in a step source |

File globs expand in sorted order. A file path supplied as text, also through `input` or `config`, may be anywhere the user can read; a relative one starts at the project root ([09](09-data-and-context.md#file-values)). Earlier `File` outputs keep run-root paths. Executor tags on `local` and `inline` are accepted, not enforced, and `plan` reports that distinction. A configured `inline` executor is a project problem (`R005`); tests select it through the API.

Placement combines `[needs] default`, the step's tags, and the `REQUIRES` lines of the flow, the scenario and the line. A step can set `default_needs = False` to omit the project defaults. `[steps.<name>]` can override placement and limits without changing the step's code.
