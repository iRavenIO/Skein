# 04 · Feature language

A feature file is plain text, indented with two spaces. It is not natural language: every line starts with a **keyword**, and the rest of a step line must match one step pattern exactly. `skein list steps` shows the sentences that exist, and an unknown line is reported with the closest patterns.

## Keywords decide the kind

The first word of a line says which kind runs it. Nothing else does.

| Keyword | Kind | The rest of the line |
|---|---|---|
| `When` | start | matched to a `When` step |
| `Then` | task | matched to a `Then` step |
| `Wait` | wait | matched to a `Wait` step |
| `Watch` | watch | matched to a `Watch` step; Background only |
| `And`, `But` | the kind of the line above | matched like that line |
| `Go to:`, `Run`, `Each`, `Return`, `Fail with` | scenario | built-in control; no step |

Each kind owns its keywords ([06](06-kinds.md)). The parser gets the keyword table from the kinds, so the language has no list of its own. A line without a keyword is a syntax error.

## A complete feature

```gherkin
# features/route-new-mr.feature
@needs:network:internal
Feature: Route new merge requests
  Sends each new merge request to the right reviewers.

  Background:
    Watch every step
    Watch the budget before each step
    On fail go to: Report the failure

  Scenario: Main
    When a merge request is opened in {input.repo}
    Then collect the changed files of {input.mr_iid}
      As: collect
      Retry 5 times every 10 s
    And classify the risk of {collect.diff} as low, medium, high
      On high_risk go to: Ask for approval
    Go to: Assign reviewers

  Scenario: Ask for approval
    Wait for approval from {config.owners.lead}
      Timeout 2 h
    Go to: Assign reviewers

  Scenario: Assign reviewers
    Then assign 2 reviewers from {config.gitlab.group}
    And comment {classify.reason} on {input.mr_iid}

  Scenario: Report the failure
    Then notify the channel {config.team.channel} about {run.failure.step}
```

## Fan-out, return values and a capped loop

```gherkin
Feature: Readiness score

  Scenario: Main
    Then list the checks in {config.checks_file}
    Each check in {list_checks.checks} run "Score one check"
      As: scores
    Then sum {scores.results}
      On total < 60 go to: Fix

  Scenario: Score one check
    Then score the check {each.check}
    Return {score.value}

  Scenario: Fix
    Then fix the failing checks
      As: fix_patch
    And judge the fix with the rubric
      """
      Pass if every failing check passes and none was removed.
      """
      On rejected go to: Fix, at most 3 times
```

After the `Each` line, `{scores.results}` is the list of returned values in item order, for example `[8, 5, 9]`.

## Structure

| Element | Where | Meaning |
|---|---|---|
| `Feature:` | first line | The workflow. The indented lines under it are its description. |
| `Background:` | after Feature | `Watch` lines and the global `On fail go to:`. |
| `Scenario: <name>` | any number | A named part. The first is the entry. Names are unique. |
| `@needs:<tag>` | above Feature, Scenario or a line | A tag: what the place that runs these lines must offer ([16](16-placement.md)). |
| `#` | anywhere | A comment. |

### Control lines (the scenario kind)

| Line | Meaning |
|---|---|
| `Go to: <S>` | Jump. Does not come back. |
| `Run "<S>"` | Call S, then continue. |
| `Each <x> in {ref} run "<S>"` | Call S once per item, in order. The source is a list, a `Rows` value (passes of `In batches of <n>` rows) or a `File` (passes of `In chunks of <size>` bytes); see [19](19-large-sources.md#each). |
| `Return {ref}` | Last line of a scenario: the value of this call. |
| `Fail with "<reason>"` | Fail here. |

### Sub-lines

| Sub-line | Under | Meaning |
|---|---|---|
| `As: <name>` | a step, `Run` or `Each` line | The reference name of this line. |
| `Retry N times every <d>` | a `Then` or `Wait` line | Override the step's retry. |
| `Timeout <d>` | a `Then` or `Wait` line | Override the step's timeout. For `Wait`: the total deadline. |
| `With <driver> = <binding>` | a step line | Use another configured binding of a driver for this line. |
| `On <code> go to: <S>` | a `Then` or `Wait` line | Jump when the step returns that code, by name (`high_risk`) or number. |
| `On <output> <op> <value> go to: <S>` | a `Then` or `Wait` line | Jump on one of this step's own outputs. Operators: `is`, `is not`, `<`, `<=`, `>`, `>=`, `contains`. |
| `On fail go to: <S>` | a `Then`, `Wait`, `Run` or `Each` line | Local handler: recover from this line's failure. |
| `, at most N times` | end of a route | The cap of a jump that goes back. |
| `Keep going` | an `Each` line | Run every pass even if one fails. |
| `In batches of <n>` | an `Each` line | Over `Rows`: pass `n` rows at a time, as a `Slice` ([19](19-large-sources.md#each)). Required there; `n ≥ 1`. |
| `In chunks of <size>` | an `Each` line | Over a `File`: pass `size` bytes at a time, as a `Chunk`. Units `B`, `KB`, `MB`, `GB` (powers of 1024). Required there. |
| `""" … """` | a step line | A doc string, passed to the step's `text` parameter. |

In Background, `On fail go to: <S>` is the global handler.

Durations use `ms`, `s`, `min`, `h` or `d`, for example `500 ms` or `1.5 min`. Configuration also accepts `m`, but feature lines do not. Tabs and odd indentation are syntax problems (`S001`, `S002`); those lines are left out of the lexer output. `Keep going` under anything but `Each` is `S033`. Any other sub-line under a keyword the table above does not allow (for example `Retry` under `Run`, `Timeout` under `Go to:`) is `S034`.

`Retry N times every <d>` sets the total attempt limit and a fixed delay. It does not change which reasons the step retries.

Named routes match through the step's `codes` mapping. `is` and `is not` convert the route's literal to the declared output type. The planner and engine share these rules in `sdk/routes.py`.

## References

A `{…}` in a feature line always **reads** a value. It never defines a parameter; parameters are defined only by step patterns in Python.

| Form | Reads | Known at plan time |
|---|---|---|
| `{input.<name>}` | a run input | name yes, value yes |
| `{config.<path>}` | a value from `[config]` in `skein.toml` | yes |
| `{<ref>.<output>}` | an output of the line with that reference name | name and type |
| `{<ref>.value}` | the returned value of a `Run` line | name; type unchecked |
| `{<ref>.results}`, `{<ref>.failed}` | the outcome of an `Each` line | name and type |
| `{each.<x>}` | the loop item inside a pass of `Each` | name |
| `{run.id}`, `{run.failure.*}` | facts about the run | yes |
| `{<ref>.<output>?}` | the same, but `None` when it was not produced | — |

Rules:

1. `input`, `config`, `each` and `run` are reserved. No step, scenario or `As:` name may use them.
2. Reference names are unique within a feature. Using one step on two lines needs `As:` on at least one of them. Scenario names use snake_case in this namespace. `Run` and `Each` default to their target scenario's snake_case name; that use is allowed, but a second call needs another name.
3. A line that runs again in a loop overwrites its outputs: a reference reads the latest execution. Every execution stays on disk.
4. **A reference is bound as a value, never as feature syntax.** The planner matches the line as written and records each parameter as a `Literal`, `Reference` or `Template`. A template combines fixed text and references for a string parameter. At run time references are resolved and passed as arguments. Values are never parsed as feature lines, so no output can change which step runs or how a line is read.
5. References cannot appear where control is decided: scenario names in `Go to`, `Run`, `Each` and routes are fixed text. The graph of a feature is known completely at plan time.
6. Secrets are not reachable: there is no `{env.…}`.

A reference needs at least two parts, such as `{input.repo}` or `{classify.reason}`; `{input}` and `{classify}` are invalid. The planner treats a `Run` result as available on every path when every exit is a `Return` line, or only on some paths when only some exits are. The call also exposes outputs committed by the called scenario. An entry-scenario `Return` does not commit its value.

## Rules of the language

- Every line starts with a keyword. `And` and `But` repeat the keyword of the line above and cannot be the first line of a scenario.
- A `When` line, if there is one, is the first line of the first scenario. A feature without one runs whenever it is invoked.
- `Watch` lines appear only in Background.
- A scenario ends at its last line. If its frame was pushed by `Run` or `Each`, control returns to the caller; otherwise the run ends.
- A jump stays in the current frame ([03](03-execution.md#jumps-and-calls)).
- Calls cannot be recursive: a scenario may not reach itself through `Run` or `Each`, directly or through other scenarios. Use a capped route to repeat.
- Routes under one line are tried top to bottom; the first match wins. A route tests only the step it stands under.
- A jump back to a scenario that can lead to this line again must carry `, at most N times`. The count is kept per activation of a scenario (every `Run`, every `Each` pass, and the root frame is one activation) and per route, so a second `Run` of the same scenario counts from zero. Reaching the cap fails the line with reason `loop_cap`, and nothing of that line is committed. The check follows every jump, including a jump from the global handler back into the feature; a cycle that passes through a capped route is bounded and is not reported.
- `Each` over a `Rows` value needs `In batches of <n>` and passes a `Slice` as `{each.<x>}`; over a `File` it needs `In chunks of <size>` and passes a `Chunk`; over a list neither sub-line is allowed. A missing sub-line is `S039`; one that does not fit the source, or a size of 0, is `S038`. Where the source's type is known only at run time (an input, a config value, a `Run` value), the line checks it when it starts and fails with `error`. The `results` of every `Each` are capped at `max_output_bytes`.
- `Each`: passes run one after another, in item order. By default the first failed pass fails the line. With `Keep going`, every pass runs; the line ends with code 0, failed passes give a `None` entry in `results`, and `{ref.failed}` is their count.
- A scenario used with `Each` should end with `Return`; without it each entry of `results` is `None`.

## How a line finds its step

1. The keyword gives the kind. `And`/`But` take the kind of the line above.
2. The rest of the line is tried against the patterns of **that kind's steps only**, from the step sources listed in `[use] steps` of `skein.toml`, **in that order**. Local folders usually come first. The first letter is matched without regard to case.
3. The first source with a match wins. Two matches inside one source are a plan problem.
4. Steps from packages that are installed but not listed in `[use]` are never considered.

So installing a package cannot change or break an existing feature, a `Wait` step can never answer a `Then` line, and a local step overrides a package step simply by having the same keyword and pattern in a source that is listed earlier. `skein plan --lock` writes `skein.lock` (line to step id and pattern hash); `skein check` reports any line whose step changed since the lock.

The lock is TOML: one table per feature path, keyed by line number, with `step` and `hash` fields. The hash covers the keyword and pattern. Writing one valid feature keeps other features' entries; `check` also reports an unreadable lock.

## Plan checks

Every one of these is a plan problem: exit status 2, nothing ran.

`skein check` omits missing run input values, so it can check features before a run has inputs. `skein plan` still reports missing values. Its required-input list also includes the `When` step's extra parameters, which have defaults.

| Check | Example of a problem |
|---|---|
| Syntax | a line without a keyword, bad indentation, unterminated doc string |
| Placement | `When` anywhere but first; `Watch` outside Background; `And` with no line above |
| Matching | a line matches no pattern of its kind in use, or two in one source |
| Parameters | a literal that does not fit the parameter type; a reference whose type does not fit, including a `{config.…}` value or a given `{input.…}` value (`D009`) |
| Config (`D008`) | a `{config.a.b}` path that is not in `[config]`, unless it ends in `?` |
| Nested paths (`D010`) | `{ref.output.key}` where the output is not a `dict` |
| Names | duplicate reference name; reserved word used; unknown scenario (`K004`) in a jump, call, route, `On fail go to:` or the Background handler; the hint names the closest scenario |
| Data flow | a reference whose producer runs on **no** path to this line; or on only **some** paths and the reference is not marked `?` |
| Inputs | a referenced `{input.x}` that was not given |
| Loops | a jump back without a cap |
| Calls | a scenario that can reach itself through `Run` or `Each` |
| Each sources (`S038`, `S039`) | `In batches of` or `In chunks of` on a list, or the wrong one of the two, or a size of 0 (`S038`); a `Rows` source without `In batches of`, a `File` source without `In chunks of` (`S039`); a `{x:slice}` or `{x:chunk}` parameter fed by anything but the variable of an `Each` over `Rows` or a `File` (`D004`) |
| Handlers | references in the global handler scenario other than `input`, `config`, `run`, or ones marked `?` |
| Drivers | a driver that is not bound in `skein.toml`; a capability the bound contract does not have |
| Environment | a declared variable that is not set |
| Environment (`P027`) | a secret has a default in `[env]`, after applying the driver's environment-name map |
| Placement | no executor instance offers all of a line's tags; two tags of a line set one setting differently |
| Wait | a `Wait` step that declares a capability that is neither read-only nor idempotent |
| Start (`K003`) | a `When` step declares a capability that is not read-only |
| Retry | a retry on a step that is not safe, unless the step sets `Retry(unsafe_ok=True)` |
| Routes (`P026`) | a route names an undeclared code or output, uses an operator that does not fit the output type, or stands under a control line |
| Dry run (`P028`) | a step that will not execute has outputs but lacks correctly typed `dry_outputs` for every output; this includes every `Wait` line with outputs |
| Files (`P024`) | a literal file path or a matched symlink leaves the project root |
| Imports (`P025`) | `check --strict` finds a direct import of an I/O module in a step source |

File globs expand in sorted order to project-relative paths. File paths supplied as text, including through `input` or `config`, resolve under the project root; earlier `File` outputs keep run-root paths. Executor tags on `local` and `inline` are accepted, not enforced, and `plan` reports that distinction. A configured `inline` executor is a project problem (`R005`); tests select it through the API.

Placement combines the step's tags, feature and scenario tags, line tags, and `[needs] default`. A step can set `default_needs = False` to omit the project defaults. `[steps.<name>]` can override placement and limits without changing the step's code.
