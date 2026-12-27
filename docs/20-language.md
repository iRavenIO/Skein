# 20 · The flow language

This document is the specification of the flow language: every keyword, mark, sub-line, reference and problem code. [04](04-flow-language.md) explains the ideas behind it, with complete examples. Where another document disagrees with this one, this one is right.

## Contents

1. [A complete flow](#a-complete-flow)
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
14. [From 0.5 to 0.6](#from-05-to-06)
15. [From 0.6 to 0.7](#from-06-to-07)

## A complete flow

```skein
FLOW: Support triage
  Reads tickets one by one, sorts them, gathers evidence, answers and judges the answer.

  BACKGROUND:
    ON the run has [failed]
      GO and report it [Report failure]

  GIVEN the documents in {input.docs}
    AS [docs]
  RUN the triage of every ticket [Triage ticket]
    AS [triage]
  THEN {triage.results} are written to output.csv

  SCENARIO OUTLINE: Triage ticket
    WHEN the ticket {ticket.issue} about {ticket.company} is validated
      AS [validation]
      ON the ticket is not [!valid]
        GO and say so [Invalid ticket]
    AND {ticket.issue} is checked for orders to the agent
      ON it is an [injection]
        GO and stop it [Injection]
    RUN the search for evidence [Gather evidence]
      AS [evidence]
    THEN the answer to {ticket.issue}
      is written from {evidence.value}
      AS [answer]
    RETURN {answer.file}

    PER [ticket] IN {input.tickets}

  SCENARIO: Gather evidence
    WHEN the quality of {ticket.issue} is rated
      ON the quality is [level = poor]
        GO to a person [Poor evidence]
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
skein run flows/triage.skein --input tickets=support_tickets.csv --input docs=data
```

## Lines

### Keywords are written in capitals

Every keyword is written in capital letters, its first word and every word that completes it. A word in small letters is ordinary text, wherever it stands.

| Group | Keywords |
|---|---|
| Structure | `FLOW:`, `BACKGROUND:`, `SCENARIO:`, `SCENARIO OUTLINE:` |
| Step lines | `START`, `GIVEN`, `WHEN`, `THEN`, `AND`, `BUT`, `WAIT`, `WATCH` |
| Control lines | `RUN`, `GO`, `RETURN`, `FAIL` |
| Sub-lines of a line | `AS`, `ON`, `RETRY … TIMES EVERY`, `TIMEOUT`, `WITH`, `ONCE`, `REQUIRES`, `OTHERWISE` |
| Under the title of a scenario | `NEEDS`, `ONCE`, `REQUIRES` |
| Under `FLOW:` | `REQUIRES` |
| In `BACKGROUND:` | `SERVE` |
| The outline line and its sub-lines | `PER … IN`, `IN BATCHES OF`, `IN CHUNKS OF`, `SAMPLE`, `STOP ON FAILURE`, `ALLOW … FAILURES` |
| At the end of a scenario | `OTHERWISE`, `IN PARALLEL`, `AFTER` |
| Inside a `GO` line | `AT MOST … TIMES` |

The first word of a line decides what the line is. A line whose first word is a keyword in small or mixed letters (`Then`, `then`, `Scenario:`) is `S069`, and the hint gives the word in capitals.

### Reserved words

The keywords above (`FLOW`, `BACKGROUND`, `SCENARIO`, `OUTLINE`, `START`, `GIVEN`, `WHEN`, `THEN`, `AND`, `BUT`, `WAIT`, `WATCH`, `RUN`, `GO`, `RETURN`, `FAIL`, `AS`, `ON`, `RETRY`, `TIMEOUT`, `WITH`, `PER`, `IN`, `SAMPLE`, `STOP`, `ALLOW`, `AFTER`, `ONCE`, `NEEDS`, `REQUIRES`, `SERVE`, `OTHERWISE`), in any letter case, and the namespaces `input`, `config`, `run`, `last` and `each` are reserved. No scenario name, `AS` name or `PER` variable may be one of them (`P011`).

### Free text and slots

A line is a keyword, then free text, then the places that matter, which are marked:

| Mark | Holds | Known | Example |
|---|---|---|---|
| `{…}` | a **value**: a reference | at run time | `{ticket.issue}` |
| `[…]` | a **name**: a scenario, a line name, a loop variable or a condition | at plan time | `[Escalate ticket]`, `[!valid]` |

The free text of a step line is matched against the step's pattern; the pattern names the type of each value ([05](05-steps.md#parameter-types)), such as `{diff:file}` or `{dataset:folder}`. The free text of `RUN`, `GO`, `ON`, `AS`, `PER`, `RETURN`, `FAIL`, `WITH`, `ONCE`, `REQUIRES` and `SERVE` is for the reader and is not checked: only their marks are read. Whether the text says what the marks do is the reviewer's concern.

| Line | Marks it must have |
|---|---|
| `RUN` | exactly one `[scenario]` |
| `GO` | exactly one `[scenario]` |
| `ON` | exactly one `[condition]` |
| `AS` | exactly one `[name]` |
| `PER` | exactly one `[variable]`, then `IN`, then exactly one `{reference}` |
| `RETURN` | one `{reference}`, or several with a `[name]` after each |
| `FAIL` | exactly one `"reason"` in double quotes |
| `WITH` | one `[binding]`, or several in the words of the step |
| `ONCE` | one `{reference}`, or none |
| `REQUIRES` | one `[tag]`, or several joined by `AND` |
| `NEEDS` | one or more `{name}`, each a word of letters, digits and `_` |
| `SERVE` | exactly one `[name]` |

A line with a missing mark, or more marks than it allows, is `S070`. `[` and `]` inside the free text of a step line are ordinary characters.

### Continuation

A step line may go on over several physical lines. A line indented one level deeper than a step line, that does not start with a keyword, `"""` or `|`, continues the step's sentence. Continuation lines come before the step's first sub-line, doc string or table; a continuation after one of them is `S071`. The parts are joined with one space before the sentence is matched.

```skein
    THEN the answer to {ticket.issue}
      is written from {evidence.value}
      AS [answer]
```

Only step lines continue. A continuation under any other line is `S071`.

### Comments, doc strings and indentation

- `#` starts a comment, on a line of its own.
- What the place that runs a line must offer is said with [`REQUIRES`](#requires-where-a-line-may-run). A tag line, `@needs:<tag>`, is the old form: `S040`, and the hint gives the new line.
- One level is two spaces. A tab is `S001`, an odd number of spaces `S002`, a line deeper than the line above allows `S050`.
- A doc string stands between two lines `"""`; one that is not closed is `S003`.

A doc string may hold references, also to a field of a row:

```skein
  THEN judge {reply.text} by the rubric
    """
    The reply follows the policy of {ticket.company}.
    Answer as {"ok": true, "company": "{ticket.company}"}.
    """
```

`{name}` and `{name.output}`, where the name starts with a letter or `_`, are references and must exist, as in a step line. `{{name}}` is the text `{name}`. Any other brace is text, so JSON needs no escape. A doc string without references is passed as it is written.

## Structure

```skein
FLOW: <name>
  REQUIRES [<tag>]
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
| `FLOW: <name>` | The first line; one per file. |
| Description | The lines under `FLOW:` before the first line that starts with a keyword. |
| `BACKGROUND:` | Optional, before the root lines and the scenarios. It holds `WATCH` lines and at most one global handler: an `ON` whose condition is `[failed]`, with a `GO` under it (`S036` for a second one). |
| **Root lines** | Lines directly under `FLOW:`, after `BACKGROUND:` and before the first scenario. They are the main flow. A root line after a scenario is `S072`. |
| `SCENARIO: <name>` | A named part, run by `RUN`, `GO`, a route or a handler. Names are unique (`S062`) and have letters, digits, spaces, `_` and `-` only (`S073`). |
| `SCENARIO OUTLINE: <name>` | A scenario that runs once per item of a source. It ends with one `PER` line (see [Outlines](#outlines)). |

**The entry.** When the flow has root lines, the run starts at the first root line, and the root lines are stored as a scenario with the name `(root)`, which no flow can write. Scenario names may contain letters, digits, spaces, `_` and `-`; anything else is `S073`. When the flow has no root lines, the run starts at the first `SCENARIO`. A flow whose first scenario is an outline and that has no root lines is `K009`: an outline runs only through `RUN`.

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
- **`START`** is the trigger, with read-only capabilities only (`K003`). It is the first root line, or the first line of the first scenario when there are no root lines (`K002`).
- `AND` or `BUT` as the first line of a block is `S060`. An `AND` or `BUT` under a `RUN`, `GO`, `RETURN` or `FAIL` line is `S060` too: it repeats a step keyword only.

## Control lines

| Line | Meaning |
|---|---|
| `RUN … [S] …` | Call scenario S, then continue. When S is an outline, run it once per item of its source and continue after the last pass. |
| `GO … [S] …` | Jump to S in the same frame. Does not come back. |
| `RETURN … {ref} …` | Last line of a scenario: the value of this call. The caller reads it as `{res.value}`. |
| `RETURN {a} AS [x] AND {b} AS [y]` | Last line of a scenario: the named values of this call. The caller reads `{res.x}` and `{res.y}`. |
| `FAIL … "reason" …` | Fail here. |

`RUN` and `GO` targets are scenario names written as in their `SCENARIO:` line (`K004` when unknown; the hint names the closest). A `GO`, route or handler whose target is an outline is `K010`.

A `GO` that may come back to its own line needs a cap, written inside the `GO` line: `GO back to [Fix] AT MOST 3 TIMES` (`P013` without it). The count is kept per activation of a scenario (every `RUN`, every pass, and the root frame is one activation) and per `GO`. Reaching the cap fails the line with reason `loop_cap`.

`RETURN` is the last line of its scenario (`S061`).

## Sub-lines

| Sub-line | Under | Meaning |
|---|---|---|
| `AS … [name]` | a step line, `RUN` | The name of the line's outputs. |
| `ON … [condition]` with one `GO … [S]` under it | a step line, `RUN` (only `[failed]`), `BACKGROUND` (only `[failed]`) | A route: when the condition holds, go to S. |
| `RETRY <n> TIMES EVERY <d>` | `THEN`-kind lines, `WAIT`, `OTHERWISE` | Override the step's retry. |
| `TIMEOUT <d>` | `THEN`-kind lines, `WAIT`, `OTHERWISE` | Override the step's timeout. For `WAIT`: the total deadline. |
| `WITH … [binding]` | a step line, `OTHERWISE` | Use this binding for this line ([below](#with-which-driver-a-line-uses)). |
| `ONCE … {value}`, `ONCE …` | `THEN`-kind lines | Do it once: for the value, or for the run. |
| `REQUIRES … [tag]` | a step line | What the place that runs the line must offer ([16](16-placement.md)). |
| `OTHERWISE <the sentence of a step>` | `THEN`-kind lines, `WAIT`, `RUN` | What is done instead when the line has failed ([below](#otherwise-what-is-done-instead)). |
| `"""` … `"""` | a step line | A doc string, passed to `text`; it may hold references. |
| `\| … \|` rows | a step line | A data table, passed to `table` ([Data tables](#data-tables)). |

A sub-line under a line it does not belong to is `S034`; given twice, `S031` (`ON` may be given many times).

`NEEDS`, `ONCE` and `REQUIRES` also stand directly under the title of a scenario or an outline, before its first line, in any order. `REQUIRES` also stands directly under `FLOW:`, beside the description. `SERVE … [name]` stands only in `BACKGROUND:` ([below](#serve-what-runs-beside-the-flow)).
`RETRY <n> TIMES EVERY <d>` sets the total number of attempts and a fixed delay; it does not change which reasons the step retries. Durations use `ms`, `s`, `min`, `h` or `d`, or the words `seconds`, `minutes`, `hours` and `days`, for example `500 ms` or `1.5 min` (`S032` otherwise).

### `OTHERWISE`: what is done instead

```skein
    WHEN the model answers the ticket {ticket.text}
      AS [answer]
      RETRY 3 TIMES EVERY 10s
      OTHERWISE the standard answer for {ticket.label} is taken
        TIMEOUT 5 s
      ON the model is not [!sure]
        GO to a person [Escalate]
    THEN the mail {answer.text} is sent to {ticket.email}
```

**The form.** `OTHERWISE`, then the sentence of a step, on one line. It has no condition: a condition is what `ON` is for.

**The place under a line.** After `AS`, `WITH`, `REQUIRES`, `RETRY`, `TIMEOUT`, `ONCE`, a doc string or a table, and before every `ON`. Any other order is `S082`. A line has at most one (`S031` for a second).

**Its own settings** stand one level deeper: `WITH`, `RETRY` and `TIMEOUT`. Any other sub-line there is `S034`, also an `OTHERWISE`. It has the tags of the flow, the scenario, the project and its own step; a `REQUIRES` of the line is for the line.

**The step.** Any step for `GIVEN`, `WHEN` or `THEN` can stand there, and the steps made for it with `@otherwise` ([05](05-steps.md#a-step-for-otherwise)). When a sentence fits both, the `@otherwise` step is taken. Such a step cannot be a line of its own, and a `WAIT` step cannot stand under `OTHERWISE` (`P002`).

**What it reads.** All that the line itself can read, and three facts of the failure: `{failure.step}` (the name of the step), `{failure.reason}` (a reason of [03](03-execution.md), such as `timeout` or `error`) and `{failure.message}`. They are read on this line only. Another fact is `D007`. On this line `{failure.…}` is always the failure, also when a line has the name `failure`.

**Its outputs.** They take the place of the outputs of the line, under the name of the line. So every output of the line that a later line, an `ON`, a `PER` or the handler reads must be an output of this step too, with the same type (`P056`). An output of type `list` may be replaced by one of `list[str]`, and an output of type `any` or `object` by any other. A step without outputs is `P056` as well when an output of the line is read. `{answer.text?}` allows a missing output, not one of another type.

**What follows.** The step runs in the same run, when the line has failed for good. If it passes, the line has passed, and the `ON` lines choose the route from its outputs. If it says that nothing has to be done, the line is skipped and the next line runs. If it fails too, the line has failed with its first failure ([03](03-execution.md#otherwise)).

**The steps of the core.** `OTHERWISE the line is skipped` needs no package: the line counts as skipped, with its failure as the reason. A later line then reads its outputs with `?`: without it, the reader fails because the value is not there. `OTHERWISE the line is done again` is for a line with `ONCE` ([A lost answer](#a-lost-answer)).

**The place in a scenario.** An `OTHERWISE` at the end of a scenario, after `RETURN` and before `PER`, `IN PARALLEL` and `AFTER`, is for the scenario as a whole. Anywhere else among its lines it is `S082`. The root lines take none.

**Under a `RUN` line** it runs when the call has failed, after `ALLOW … FAILURES` was applied. Its outputs take the place of those under the `AS` name of the `RUN` line.

**At the end of a scenario** it runs when a line of the scenario has failed for good:

```skein
  SCENARIO: Answer the ticket
    WHEN the model answers the ticket {ticket.text}
      AS [answer]
    THEN the mail {answer.text} is sent to {ticket.email}
    RETURN {answer.text}
    OTHERWISE the ticket {ticket.id} is given to a person
```

- It runs once for a call, and once for each failed pass of an outline. The lines after the failed one do not run. When the scenario went to another one with `GO`, it holds there too: it belongs to the call.
- Its outputs take the place of what `RETURN` gives, so they must fit a `RETURN` line of the scenario: the same names with the same types after `AS`, or one output of any name for one value without a name (`P056`). A step without outputs returns nothing; it is `P056` when an output of the call is read.
- It can read what was there before the scenario began. An output of a line of the scenario needs a `?`: that line may be the one that failed.
- A call or a pass that it settled counts as passed. `ALLOW … FAILURES` does not count it, and `STOP ON FAILURE` does not stop. The `RUN` line of the outline has one more output, `settled`: how many passes it settled.
- With `ONCE` under the title, a settled call is done, with what the step gave.
- Only `RUN` starts such a scenario; any other way to it is `P044`, because only a call has a value to replace.

**The order** is from the inside out: the `OTHERWISE` of the line, then the `ON [failed]` of the line, then the `OTHERWISE` of its scenario, then the one of the `RUN` line that called the scenario, then the handler of the run. Each runs only when the one before it did not help.

**What a reader sees.** A settled failure is not hidden: [`skein show`](21-run-controls.md#skein-show-run-stop) names the step that ran instead and the first failure, and `skein run` ends with their count ([11](11-config-cli-api.md#settled-failures)).

### `WITH`: which driver a line uses

```skein
    WHEN the answer to {ticket.issue} is written from {passages.file}
      AS [answer]
      WITH the careful model [model_smart]
```

`WITH <free text> [binding]` names a binding of the project, a `[drivers.<name>]` table ([11](11-config-cli-api.md#skeintoml)). The step says which contracts it asks for, and the binding goes to the one driver of the step that asks for the contract of the binding. A driver of the step without a `WITH` line has the binding of its own name.

- A step asks for the contract of the project's binding with the driver's name. When the project has no binding of that name, the driver takes any contract that has the capabilities the step calls.
- When no driver of the step asks for the contract, or more than one does, the line is `P045`, and the hint lists the drivers of the step and their contracts.
- One line may name several bindings. It reads as the step says in its [`using` sentence](05-steps.md#two-drivers-of-one-contract), and each binding goes to the driver at its place: `WITH [model] writes and [model_smart] checks`. Its words are matched as those of a step line. Other words, or a step without a `using` sentence, are `P045`, and the hint shows the sentence.
- A name that the project does not bind is `P015`.
- A step with two drivers of different contracts takes two `WITH` lines. Two lines that give a binding to the same driver are `S037`.
- A `WITH` line holds no value (`S070`). The settings of a binding belong in the configuration; a variant of a binding is a second binding with `extends` ([17](17-settings-and-services.md)).

### `ONCE`: do a thing once, over all runs

```skein
    THEN the message {report.text} is posted to the channel {config.channel}
      AS [posted]
      ONCE for the report {report.id}
```

`ONCE <free text> {value}` under a `GIVEN`, `WHEN` or `THEN` line says: once for this value, in this run and in every later run and rerun of the flow. The job of the line keeps a record in the run store ([09](09-data-and-context.md#once-records)), and looks at it before the step runs:

| The record says | The line |
|---|---|
| nothing | runs. When it succeeds, the record is `done` and has its outputs. When it fails, the record is removed, so a later run tries again; when it fails and [nobody knows whether the thing happened](#a-lost-answer), the record stays. |
| `done` | does not run. It succeeds with code 0 and the recorded outputs, and shows as `once` in `skein show`. |
| `started`, by this same attempt | goes on: a resume decided to run it again ([03](03-execution.md#7-resume)) |
| `started`, by any other job | fails with the reason `interrupted`: it is not known whether the thing happened. An `OTHERWISE` of the line runs then. `skein once forget` removes the record when it may be done again. |

- The key is the name of the project ([11](11-config-cli-api.md#skeintoml)), the name of the flow, the `AS` name of the line, and the value. A line with a value and without `AS` is `P047`. A change of one of the names is a new thing to do.
- The value is any reference that the line may read. A number and the same number as text are one value. A file counts by its content. An empty value fails the line, and so does a secret, because the record would show it.
- Such a line is never read from the [result cache](#the-result-cache). Its own retries stay: a failed attempt removes the record, and the next one starts again.
- `ONCE <free text>` without a value, under a step with a natural key (`once="{to} {subject}"`, [05](05-steps.md#a-natural-key)), takes that key as its value. The line then needs `AS` too.
- Under any other step, `ONCE <free text>` keeps no record. It says that the line is **not safe to repeat**, whatever its drivers say: one attempt, `interrupted` after a crash, and `cache=True` is `P032`.
- A dry run reads and writes no record.
- Under the **title** of a scenario, `ONCE <free text> {value}` covers a whole call, or each pass of an outline. See below.
- A step finds the hash of the key as `ctx.once_key`, and a driver as `self.once_key`, for a service that takes an idempotency key.

**A call or a pass, once.** A schedule that reads what is new sees some items twice. `ONCE` under the title handles each of them once:

```skein
  SCENARIO OUTLINE: Handle all orders
    ONCE for the order {order.id}
    THEN the order {order.id} is handled
      AS [handled]
    RETURN {handled.result}
    PER [order] IN {input.orders}
```

- The key has the name of the scenario in place of the `AS` name. The value is read where the scenario starts: it may be an input of `NEEDS`, the `PER` variable, `{input.…}` or `{config.…}`.
- Done before: no line of the scenario runs. The call gives what it returned then, and the pass counts as passed. `skein show` has a row `ONCE` with the status `once`.
- Started by another run, and not known to have ended: the call fails with `interrupted`. In an outline that is a failed pass, under the rules of **Failed passes** below.
- A call that fails removes its record, so the next run does it again, whatever failed in it. Write `ONCE` with a value also under the line that sends something: that record stays after a [lost answer](#a-lost-answer), and the next call stops at the line. A `GO` out of the scenario is still part of the call.
- The record is written by jobs of the built-in step `RecordOnce`, one at the start and one at the end of the call.
- `ONCE` without a value under a title is `P047`. A scenario with `ONCE` runs only through `RUN`; any other way to it is `P044`. `GO` back to its start from inside is allowed, and is the same call.

#### A lost answer

A connection may break after the text of a message was sent. The record of a line stays `started`, and the line fails with the reason `interrupted`, when all of these hold:

- the line fails;
- its step is not safe to repeat;
- a driver call of the attempt was not `read_only`: when the step only read so far, nothing was changed;
- the last driver call of the step failed with the kind `timeout` or `unavailable` ([08](08-drivers.md#errors));
- the error does not have `sent: false` in its data, which says that nothing went out.

The line has no further attempt then, and later runs stop at it. Look whether the thing happened: `skein once done` says that it did, and `skein once forget` frees the line when it did not. `skein once list --lost` shows what waits for such an answer. After every other failure the record is removed, and the reason is that of the failure.

**With an `OTHERWISE`** a flow can settle a lost answer without a person:

```skein
    THEN the issue {title} is opened in {project}
      AS [issue]
      ONCE for the ticket {ticket.id}
      OTHERWISE the issue with the title {title} is found in {project}
    THEN the customer is told about {issue.url}
```

The step under `OTHERWISE` runs in the same run, with `ctx.failure.unknown` true and the hash of the key as `ctx.once_key`:

| The `OTHERWISE` | The record | A later run |
|---|---|---|
| passes | `done`, with its outputs | does not run the line and gives these outputs |
| skips the line | `done`, without outputs | does not run the line; it counts as skipped |
| fails | stays, as a lost answer | runs only the `OTHERWISE` again, not the line |

A record that only says `started` is not a lost answer: another run may be at work on it. The line fails with `interrupted` then too, and its `OTHERWISE` runs, but `ctx.failure.unknown` is false and the record stays as it is, whatever the step does. So each later run runs the `OTHERWISE` again. The same holds for a job that was killed and could not say so, and for a lost answer that version 0.9 recorded. When the runs are in a folder and the run of that job has passed or failed, the record counts as a lost answer. Else, when the job is gone, find the record with `skein once list`, and use `skein once done` or `skein once forget` with its hash.

After a failure that is not a lost answer the record is removed whatever the `OTHERWISE` does, unless it passed: then the record is `done` with its outputs, because the flow went on with them.

`OTHERWISE the line is done again` is the second step of the core, for a thing that may happen twice. After a lost answer the line fails in this run and its record is removed, so the next run does the line again. It stands only under a line with `ONCE` and a value (`P002`).

### `REQUIRES`: where a line may run

```skein
FLOW: Train the classifier
  REQUIRES the internal network [network:internal]

  SCENARIO: Train
    REQUIRES a graphics card [gpu] AND much memory [size:large]
    THEN train on {input.set}
```

`REQUIRES <free text> [tag]` says what the place that runs the lines must offer; `AND` joins several tags. It stands under `FLOW:`, under the title of a scenario, and under a step line, and each holds for all the lines below it. A line has the tags of all three, of its step and of the project; it goes to the first executor instance that offers them all ([16](16-placement.md)).

- A text that is not a tag is `S004`. A tag that no instance offers is `P022`; tags that no single instance offers together are `P018`.
- `skein plan` prints the tags of each line and where each one comes from.

### `SERVE`: what runs beside the flow

```text
  BACKGROUND:
    SERVE the forecasting model [forecaster]

  THEN forecast the sales of next week
    WITH [forecaster]
```

`SERVE <free text> [name]` in `BACKGROUND` asks for a service that `[services.<name>]` in `skein.toml` describes ([17](17-settings-and-services.md#services-of-a-run)). It starts with the run and stops with it.

- `WITH [name]` takes a service like a driver binding. Its contract is the one that the service serves, and the rules of [`WITH`](#with-which-driver-a-line-uses) hold.
- A name that `skein.toml` does not have is `P053`. A line that uses a service which `BACKGROUND` does not serve is `P054`: a flow always shows what runs beside it.
- The tags of the service and `[needs] default` choose its executor instance, by the rule of every job. The `REQUIRES` of the flow is for its lines.
- `skein plan` lists the services with their instances and tags.
- With `--driver <name>=<use>`, or a driver object of that name in a test, the driver answers in place of the service, which then does not start. A fake (`--driver <name>=fake:FILE`) gets the contract that the service serves ([17](17-settings-and-services.md#a-fake-in-place-of-a-service)).

### `ON` and its `GO`

```skein
    WHEN the ticket {ticket.issue} is validated
      ON the ticket is not [!valid]
        GO and say so [Invalid ticket]
      ON the ticket is [level = poor]
        GO and ask for more [Poor ticket]
```

An `ON` has exactly one `GO` line under it, indented one level deeper (`S074` for none, two, or another line). A `GO` under an `ON` is the route's jump; it may carry a cap. Routes under one line are tried top to bottom; the first that holds wins. A route tests only the line it stands under.

### Conditions

| Condition | Holds when |
|---|---|
| `[failed]` | the line failed: the local handler. Under `BACKGROUND`: the global handler. |
| `[fallback]` | the step returned `Result.fallback(...)`, itself or from `on_failure` ([05](05-steps.md#results-and-codes)). An output or a code of the step named `fallback` keeps its own meaning. |
| `[name]` | `name` is a `bool` output of the step and it is true, or `name` is a code the step declares, by name, and the step returned it |
| `[!name]` | `name` is a `bool` output and it is false |
| `[<n>]` | the step returned code `n` (`0` or a declared code) |
| `[output = value]`, `[output != value]` | the output equals, or does not equal, the value (converted to the output's type) |
| `[output < n]`, `<=`, `>`, `>=` | a number output compared with a number |
| `[output contains value]` | a `str` output contains the text, or a `list` output contains the item |

A value may be written bare (`poor`, `60`, `true`) or in double quotes (`"two words"`). A condition that does not parse is `S075`. A condition that names an undeclared output or code, uses an operator that does not fit the output's type, or where `[name]` is both a `bool` output and a code name, is `P026`.

### Pick

A condition tests the result of the line it stands under. To route on another value, such as a field of a row, take it with the built-in step `pick`:

```skein
  SCENARIO OUTLINE: Ticket
    WHEN pick {ticket.company}
      AS [company]
      ON a ticket about Visa [company = Visa]
        GO by its own rules [Visa policy]
    THEN answer {ticket.issue} for {company}
    PER [ticket] IN {input.tickets}
```

`pick {value}` takes one reference to any value and gives it back as the output `value`. The worker reads it, so it may be a field of a row or a whole row (`{row.value.company}`). It is safe, has no drivers and is cached. The name of a `pick` line stands for its value: `{company}` is `{company.value}`, and `[company = Visa]` under that line is `[value = Visa]`. No other line has this short form. A step of the project or of a package with the same pattern goes first.

## Names and references

### Scopes

Every line belongs to the scenario it is written in. **Line names are local to their scenario.** The lines of the root scope (the root lines, or the first scenario when there are none) are visible everywhere.

- A line's name is its `AS` name. Without `AS`, a step line is named after its step (`step.name`), and a `RUN` line after its target scenario in snake_case.
- Names are unique within a scenario (`P010`). A name in another scenario may not equal a name of the root scope (`P010`, the hint names both lines). Two other scenarios may use the same name.
- A `RUN` line may have the snake_case name of its own target; no other line may have the snake_case name of a scenario (`P010`).

### Reading a value

| Form | Reads |
|---|---|
| `{name.output}` | an output of the line `name` in this scenario, else in the root scope |
| `{scenario.name.output}` | an output of the line `name` of another scenario; `scenario` is that scenario's name in snake_case (`Triage ticket` is `triage_ticket`) |
| `{item}`, `{item.field}` | an input of a scenario with [`NEEDS`](#needs-the-inputs-of-a-scenario) |
| `{x}`, `{x.field}` | the `PER` variable `x` and a field of it ([Outlines](#outlines)) |
| `{input.x}` | a run input ([11](11-config-cli-api.md)); `P012` when it was not given |
| `{config.a.b}` | a value of `[config]` ([17](17-settings-and-services.md#project-settings)); `D008` when there is none |
| `{run.id}` | the id of the run |
| `{run.failure.step}`, `{run.failure.reason}`, `{run.failure.message}` | the failure, in the global handler; any other fact is `D007` |
| `{last.started}`, `{last.finished}`, `{last.run}` | the newest run of this flow that passed ([09](09-data-and-context.md#the-last-run)); any other fact is `D007` |
| `{ref.output.key}` | a key of an output that is a `dict` (`D010` for any other type) |
| `{ref.output?}` | the same as without `?`, but `None` when it was not produced |
| `text {ref.output} text` | a **template**: a text parameter, a cell or a doc string with references in it. Each is filled in as text, and `None` as an empty text |

**The `?` form.** A line that is read on a path where it did not run has no value. The planner knows the paths: a reference to a value that no path to this line produces is `D001`; one that only some paths produce is `D002`, unless it ends with `?`. `{config.a?}` allows a missing key in the same way. In the global handler every reference to an output needs `?` (`D005`), since a failed line commits nothing.

`{a.b…}` is resolved in this order: (1) a line named `a` in this scenario, (2) a line named `a` in the root scope, (3) a `PER` variable named `a` visible here, (4) a scenario whose snake_case name is `a`, then `b` is a line of that scenario. A reference that fits none is `D001`. A reference to a line of another scenario written without its scenario (`{answer.file}` read in scenario B while `answer` is a line of scenario A) is `D012`, and the hint gives `{a.answer.file}`.

Because (1) and (2) come before (4), a `RUN` line that keeps the default name of its target (`RUN [Triage ticket]` is `triage_ticket`) hides that scenario's lines from qualified reads in the same scopes: `{triage_ticket.validation.problems}` then reads an output `validation` of the `RUN` line (`D003`). Name such a `RUN` line with `AS`.

`{each.x}` is no longer written; it is `D006` with the hint `{x}`.

The data-flow checks (`D001`, `D002`, `D003`, `D004`, `D010`) apply to every form. A reference that is not closed is `S010`, an empty one `S011`, one with a bad name `S012`.

### `NEEDS`: the inputs of a scenario

A scenario may say what it takes, in one line under its title:

```skein
FLOW: Answer a ticket

  WHEN the ticket {input.id} is read
    AS [ticket]
    ON it did [failed]
      GO to a person [Escalate] with "an unknown ticket" because {run.failure.message}
  RUN and find the owner [Find owner] of {ticket.body}
    AS [owner]
  GO to a person [Escalate] with {ticket.body} because "nobody owns it"

  SCENARIO: Find owner
    NEEDS {item}
    THEN the owner of {item} is looked up
      AS [found]
    RETURN {found.name}

  SCENARIO: Escalate
    NEEDS {item} because {reason}
    THEN the issue {item} is opened with the note {reason}
```

| Form | The call |
|---|---|
| `NEEDS {item}` | one input. The call has one value after its `[scenario]`; its other words are free. |
| `NEEDS {item} because {reason}` | several inputs. From the first value on, the call reads as this sentence. The words before the first value are free. |

- A value is a `{reference}` or a text in double quotes. A text in quotes is passed as it is written: `{x}` in it is text.
- `RUN`, `GO`, the `GO` of a route and the `GO` of the global handler give values in the same way. The values are read where the call stands: the `GO` of a route may read the line it stands under, unless the condition is `[failed]`; the global handler reads an output only with `?`.
- Too few or too many values, or other words, are `P046`, and the hint prints the `NEEDS` line. A value for a scenario without `NEEDS`, or a value before the `[scenario]`, is `S070`.
- **The scenario reads only its inputs**, its own lines, the variable of its own `PER`, `{input.…}`, `{config.…}` and `{run.…}`. Anything else is `D015`. So its `NEEDS` line is complete: whoever reads the scenario knows what it takes, and it can run elsewhere.
- An outline may have `NEEDS`. Its `RUN` gives the values once, and each pass sees them. The source of its `PER` may be an input too: `PER [ticket] IN {tickets}`.
- A row of a file is given whole, `{row}`; a field of it, `{row.name}`, is `D013`.
- The name of an input is not a reserved word (`P011`), nor the name of a line or of the `PER` variable of the scenario (`P010`).
- A run cannot start in a scenario with `NEEDS` (`P046`).

A scenario without `NEEDS` reads as the scopes above say.

### Context keys

The run context stores a line's outputs under its **key**: its name for a line of the root scope, `<scenario>.<name>` for any other line (`gather_evidence.passages`). The planner turns every reference into a reference to a key, so the engine looks up keys only. `BoundLine.key` holds it; `ref_name` is the written name, and names step folders and events. `Run.outputs(key)` in `skein.testing` takes the key.

## Outlines

```skein
  SCENARIO OUTLINE: Triage ticket
    WHEN the ticket {ticket.issue} about {ticket.company} is validated
    RETURN {answer.file}

    PER [ticket] IN {input.tickets}
      SAMPLE 20
```

### The `PER` line

- It is the last line of an outline, after the body; the body may end with `RETURN`. An outline without a `PER` line, with two, or a `PER` line in a plain scenario or among the body lines, is `S076`.
- `PER [x] IN {ref}`: `x` is the loop variable; `{ref}` is the source, read when a `RUN` line runs the outline, in the frame of that `RUN` line. The data-flow checks of `{ref}` are made at every `RUN` line that runs the outline.
- `RUN [Outline]` runs one pass per item, in order, each in its own frame on a branch of the caller's context ([03](03-execution.md)).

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
| `IN PARALLEL {<n>}` | up to `n` passes run at the same time | one pass after another |
| `SAMPLE <n>` | run only `n` items, chosen as `sorted(random.Random(0).sample(range(count), min(n, count)))`, so the same items every time | all items |
| `STOP ON FAILURE` | a failed pass fails the `RUN` line and no later pass runs | a failed pass is recorded and the next pass runs |
| `ALLOW {<n>} FAILURES`, `ALLOW {<n>%} FAILURES` | when more than `n` passes failed, or more than `n` percent of the passes, rounded down, the `RUN` line fails after the last pass | the `RUN` line fails only when every pass failed |

**Failed passes.** After the last pass, the `RUN` line fails with reason `too_many_failures` when more passes failed than `ALLOW` allows. Without `ALLOW` it fails with reason `all_passes_failed` when at least one pass ran and every pass failed. An `ON … [failed]` route under the `RUN` line applies to both, `rejected.jsonl` is written first, and the message names it. `ALLOW` and `STOP ON FAILURE` under one `PER` are `P036`; a value that is not a whole number or 0 to 100 percent is `S038`. A run that passes although a pass failed has exit status 5, "passed with problems" ([11](11-config-cli-api.md#exit-statuses)).

```skein
  SCENARIO OUTLINE: Ticket
    THEN answer {ticket.issue}
    PER [ticket] IN {input.tickets}
      ALLOW {5%} FAILURES
```

**Passes at the same time.** With `IN PARALLEL {4}` up to four passes run at the same time, each as a [branch](03-execution.md#branches) of the run. The outputs of the `RUN` line keep the order of the items. The whole run never has more jobs at the same time than `[skein] max_parallel` ([11](11-config-cli-api.md#skeintoml)); the smaller limit wins. With `STOP ON FAILURE` no new pass starts after the first failed pass; the passes that run finish, and then the line fails. `ALLOW` counts all passes after the last one ended. A value that is not a whole number of 1 or more, in braces, is `S081`.

```skein
  SCENARIO OUTLINE: Plan one campaign
    THEN plan {campaign}
    PER [campaign] IN {input.campaigns}
      IN PARALLEL {4}
```

`skein run --sample <n>` (and `run_flow(..., sample=n)`) applies `SAMPLE <n>` to every `PER` line that has no `SAMPLE` of its own. The plan records the sample, so a sampled and an unsampled run of the same flow have different plan hashes.

### Parallel scenarios

```skein
FLOW: Report

  RUN the index of the documents [Index docs]
    AS [docs]
  RUN the cleaning of the data [Clean data]
    AS [data]
  RUN the report on both [Write report]
    AS [report]
  RETURN {report.file}

  SCENARIO: Index docs
    GIVEN the documents in {input.docs} are indexed
      AS [index]
    RETURN {index.file}

    IN PARALLEL

  SCENARIO: Clean data
    WHEN the dataset {input.data} is cleaned
      AS [clean]
    RETURN {clean.file}

    IN PARALLEL

  SCENARIO: Write report
    THEN the report from {docs.value} and {data.value} is written
      AS [out]
    RETURN {out.file}

    AFTER [Index docs] AND [Clean data]
```

Two marks stand at the end of a scenario, after its last line and beside `PER`. Each stands at most once; anywhere else it is `S080`.

| Mark | A `RUN` of the scenario |
|---|---|
| `IN PARALLEL` | starts it, and the lines below the `RUN` go on at once |
| `AFTER [<scenario>] AND [<scenario>] …` | first waits until the runs of these parallel scenarios have ended |

**Outputs.** The outputs of a parallel scenario can be read only in a scenario that names it in `AFTER`, and in the scenarios which that one runs. Reading them anywhere else is `P040`: the run may not have ended there. The lines inside a parallel scenario are visible to no other scenario, as with a pass of an outline.

**What `AFTER` names.** A parallel scenario that a line before the `RUN` started, in the same scenario (`P041`). When it was started more than once, write the `AS` name of the `RUN` line you mean (`P042`). In a loop, the last run counts. Scenarios that wait for each other are `P043`. A root line takes no `AFTER`: put the line that needs a parallel result in a scenario.

**Failure.** When a scenario that `AFTER` names has failed, the waiting `RUN` line fails with reason `after_failed`, after all the named runs have ended. Its `ON [failed]` route applies. A failure that no `AFTER` saw fails the scenario that started the run, when that scenario has no line left. The `RUN` line of a parallel scenario takes no `ON` route (`P044`).

**The end of a scenario.** A scenario ends when its last line and everything it started have ended, also when it fails. So the run never ends, and the handler never starts, while a parallel scenario runs.

Only `RUN` starts a scenario with one of these marks; a `GO`, a route, the handler or the start of the run that goes to one is `P044`. `GO` back to the start of the scenario you are in is allowed. A `SCENARIO OUTLINE` can have the marks too: `IN PARALLEL {4}` under its `PER` line is about its passes, `IN PARALLEL` beside `PER` is about the outline as a whole. `[skein] max_parallel` limits the jobs of all of them together.

### Named return values

```skein
  SCENARIO: Main
    RUN the analysis [Analyse]
      AS [result]
    THEN publish {result.report}

  SCENARIO: Analyse
    THEN write the report
      AS [report]
    THEN list the flags
      AS [flags]
    RETURN {report.file} AS [report] AND {flags.file} AS [flags]
```

- A `RETURN` line gives one value without a name, read as `{result.value}`, or any number of values that all have a name of letters, digits and `_`. One value with a name is allowed. A line where only some values have a name is `S070`; a name twice is `S079`.
- The planner knows the names. A name that no `RETURN` of the call gives is `D003`; a name that only some of them give is `D002`, unless it is read as `{result.flags?}`.
- A reserved word is `P011`. So are `results`, `failed`, `rejected` and `rows` in an outline, because its `RUN` line has these outputs.
- The values that the first scenario returns are in `run.json` as `returned`. The run summary and `skein show` print them, one line per name.

### Outputs of a `RUN` line that runs an outline

| Output | Type | Value |
|---|---|---|
| `results` | `list` | the `RETURN` value of each pass in item order, a dict of its values when they have names; `None` for a failed pass or a pass without `RETURN` |
| `<name>` | `list` | for `RETURN {a} AS [<name>]`: that value of each pass in item order; `None` for a failed pass |
| `failed` | `int` | the number of failed passes |
| `rejected` | `File \| None` | `rejected.jsonl`: one record per failed pass, `{"pass", "item", "reason", "message", "step"}`, written by a job ([below](#the-engine-writes-no-data)); `None` when no pass failed, so it is read as `{triage.rejected?}` |
| `rows` | `Rows` | only when the run indexed the source |

The cap on `results` ([19, rule 7](19-large-sources.md#the-rules)) applies. The run log gets one record `pass.finished` per pass: `line`, `pass`, `item`, `status` (`passed` or `failed`) and `path` (the scenarios the pass went through).

A plain `RUN` (not an outline) still has the single output `value`.

### The engine writes no data

The engine sends jobs and decides what runs next. It reads and writes only its own records: the journal, `run.json`, the context snapshots and the run log. **Every file a flow can read is made by a job**, which runs on an executor like any step, wherever that executor is. So the engine is never the place where data passes through, and never the one machine whose disk or memory a large run fills.

For an outline this means:

| Work | Done by |
|---|---|
| indexing a list file | the job of `skein.builtin.rows:IndexRows` ([Indexing](#indexing)) |
| reading one row for `{x.field}` | the worker of the step that reads it |
| writing `rejected.jsonl` | one job of `skein.builtin.rows:WriteRejected` (pattern `write the rejected passes {records:json}`, output `file: File`), sent when the last pass ends and at least one pass failed. Its parameter is the list of records the engine kept for the failed passes (small: no data, only the numbers and messages of the failures). |

`WriteRejected` is safe, is retried like a safe step, and cannot be matched by a flow line. When it fails, the `RUN` line fails with its failure.

### Loop variables

| Source | `{x}` | `{x.field}` |
|---|---|---|
| a list | the element | a key of the element, when it is a dict |
| rows, 1 per pass | the row, as a dict | the column `field` of the row |
| rows, more than 1 per pass | the `Slice` | `D014` |
| bytes | the `Chunk` | `D014` |

- `x` is visible in the outline and in every scenario a pass reaches through `RUN`, `GO`, routes and local handlers, never in the global handler (`D006`).
- A reference of one part (`{x}`) is allowed only for a loop variable and for a `pick` line, whose value it is (`D011` for any other).
- **Rows are read by the worker, never by the engine.** For rows, `{x}` and `{x.field}` may fill a step parameter or a table cell, whole or as a part of a longer text such as `{ticket.subject} / {ticket.issue}`. For a whole value the engine passes `{"$row": <Slice>, "field": <name or null>}`; for a text it passes `{"$template": <text with numbered places>, "parts": {…}}`, where a part is a value or a `$row`. The worker reads the row with `skein.rows.read`, fills the text and passes it to the step; a null becomes an empty text. The result cache uses the filled text. `{x.field}` of rows in `RETURN`, in a `PER` source or in a condition is `D013`.
- A column that the header of the file does not have fails the index job, naming the column and the line that reads it, before any pass runs.

### Indexing

When the source of an outline is a list file, the `RUN` line first runs one job of the built-in step `skein.builtin.rows:IndexRows` (pattern `index the rows of {data:file} with the fields {fields:list}`). The job:

1. reads the file once with `skein.rows.index` (a CSV, TSV, JSONL or text file is streamed, so its memory does not grow with its size) and writes a copy of it (all but text files as JSONL) and the offsets file into its workdir;
2. checks that every column read as `{x.field}` anywhere in the flow is in the header (CSV and TSV) or in the first record (JSONL, JSON, YAML); text rows have no fields;
3. returns `rows: Rows`, committed under the `RUN` line's key before the first pass.

The job is a normal job: it has a step folder, an attempt, a `step.started` and a `step.finished` record, and it is retried like a safe step. The built-in step cannot be matched by a flow line. `skein.rows` uses only the standard library and PyYAML: `index(path, out_dir, format="") -> dict` (the fields of `Rows`) and `read(rows, start, stop) -> list`. A CSV or TSV record that spans two lines fails indexing, naming its line ([19, rule 6](19-large-sources.md#the-rules)).

Resume rebuilds the source of an indexed outline from the `rows` output the line committed and the first `call` record of the line.

## Data tables

```skein
    WHEN the agent answers {ticket.issue}
      | field  | values             |
      | status | replied, escalated |
      | source | {passages.file}    |
```

- The first row is the header. Every row has as many cells as the header (`S077`). Cells are split on `|`; `\|` is a `|` inside a cell; cells are trimmed.
- The step receives `table: list[dict[str, Any]]`, one dict per row after the header, keyed by the header.
- A cell is text, unless it holds references: a cell that is exactly one reference is that value; a cell with text and references is a template (text). A cell with a row field is read by the worker, as for parameters.
- A step takes a table when its main method has a parameter named `table`; a table under a step that does not is `P030`. A line with both a doc string and a table is `S078`.
- `BoundLine.params["table"]` is a `Table(header, rows)`, in `model/binding.py`, where each cell is a `Literal`, a `Reference` or a `Template`.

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

- `rules` maps a parameter to a rule string. An `outputs` value is a type or a rule string. A rule string is rules separated by `|`.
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

- A line that uses a step with `cache=True` which is not safe is `P032`.
- **Key**: the SHA-256 of the canonical JSON of these parts:
  - the step hash, and the files of the project that the step imports;
  - the job's parameters, where every file-like value is replaced by a hash of its content: a `File` by the SHA-256 of its bytes; a `Rows` by its `sha256`, `count`, `format` and `header`; a `Slice` by those and `start` and `stop`; a `Chunk` by the SHA-256 of its bytes; a `$row` by the row's JSON;
  - for each driver, its binding name, `use` and non-secret settings (not its `options`: give what changes an answer as a setting);
  - the value of each non-secret environment variable the step reads (`env`, an unset one as null).

  Secrets are never part of the key.
- **Store**: `<runs>/.cache/<key[:2]>/<key>/` holds `result.json`, `key.json` and `files/`, written by the worker after a successful attempt (code 0, not a dry run). Writing is atomic: a temporary folder, then a rename.
- **Hit**: the worker finds the key before running the step, copies the files into the job's workdir, rewrites `File` outputs to them, and returns the stored result with `cached: true`. The step does not run, no driver is built, and the result has no metrics. `result.json` of the attempt and the run log's `step.finished` record carry `cached: true`.
- It is computed by the worker, which may read data; the engine passes `options["cache"]`.
- **On or off**: `[skein] cache = true` by default; `skein run --no-cache` turns it off for one run; `run_flow(..., cache=False)` is the default in tests. `skein cache clear` removes `<runs>/.cache/`.
- **Elsewhere**: the cache serves places that keep a disk. It is beside the run folders of the machine, and never in a remote store. A worker with access `sync` starts with an empty one, so its steps always run.
- A cached result is not a replay: a resumed run may hit the cache again.

## Problem codes

A problem is found before anything runs, and the exit status is 2. A warning is printed and changes no exit status. The first letter says where a problem comes from. `S033` and `P024` were used before 0.4.0 and are free.

### `S`: the text of the flow

| Code | Problem |
|---|---|
| `S001` | a tab in the indentation |
| `S002` | an odd number of spaces |
| `S003` | a doc string that is not closed |
| `S004` | a text that is not a tag, after `@` or in the `[…]` of `REQUIRES` |
| `S010` | a reference without its closing `}` |
| `S011` | an empty reference `{}` |
| `S012` | a reference with a bad name |
| `S020` | a control line that cannot be read |
| `S030` | a line that is no sub-line of the line above |
| `S031` | a sub-line given twice |
| `S032` | a text that is not a duration |
| `S034` | a sub-line under a line it does not belong to |
| `S035` | two doc strings under one line |
| `S036` | a second global handler |
| `S037` | two `WITH` lines that give a binding to one driver of the step |
| `S038` | a wrong number, size or percentage under `PER`, or a sub-line that the source does not take |
| `S039` | a path in `PER` that is no list file, without `IN CHUNKS OF` |
| `S040` | a tag line such as `@needs:gpu`, the old form of `REQUIRES` |
| `S050` | a line that is indented deeper than the line above allows |
| `S060` | `AND` or `BUT` without a step line above it |
| `S061` | `RETURN` that is not the last line of a scenario |
| `S062` | two scenarios with one name |
| `S063` | a file that does not start with `FLOW: <name>` |
| `S064` | a second `BACKGROUND:` |
| `S065` | `BACKGROUND:` after the root lines or a scenario |
| `S066` | a line that does not start with a keyword |
| `S067` | a second `FLOW:`, or a line outside it |
| `S068` | a `FLOW:` or a scenario without a name |
| `S069` | a keyword that is not in capitals |
| `S070` | a missing mark, or too many, on `RUN`, `GO`, `ON`, `AS`, `PER`, `RETURN`, `FAIL`, `WITH`, `ONCE`, `REQUIRES`, `NEEDS` or `SERVE` |
| `S071` | a continuation line after a sub-line, or under a line that is not a step line |
| `S072` | a root line after a scenario |
| `S073` | a scenario name with other characters than letters, digits, spaces, `_` and `-` |
| `S074` | an `ON` without exactly one `GO` under it, or a `GO` sub-line not under an `ON` |
| `S075` | a condition that does not parse |
| `S076` | an outline without one `PER` line at its end, or a `PER` line in the wrong place |
| `S077` | a table row that does not end with `\|`, or with a different number of cells than the header |
| `S078` | a doc string and a table under one line |
| `S079` | a name twice on one `RETURN` line |
| `S080` | `IN PARALLEL` or `AFTER` twice, or not at the end of a scenario; a value after that `IN PARALLEL` |
| `S081` | `IN PARALLEL` under `PER` without a whole number of 1 or more in braces |
| `S082` | an `OTHERWISE` in the wrong place, or without a sentence |

### `K`: where a line may stand

| Code | Problem |
|---|---|
| `K001` | a line in `BACKGROUND:` that is not a `WATCH` line or the global handler |
| `K002` | a `START` line that is not the first line |
| `K003` | a `START` step with a capability that is not read-only |
| `K004` | a scenario that does not exist |
| `K005` | a `WAIT` step with a capability that is not safe to repeat |
| `K006` | a `WATCH` line outside `BACKGROUND:` |
| `K007` | a `WATCH` step without known events |
| `K008` | a blocking `WATCH` step that observes another event than `step.before` |
| `K009` | a flow that would start at an outline |
| `K010` | a `GO`, a route or a handler whose target is an outline |

### `D`: values and references

| Code | Problem |
|---|---|
| `D001` | a reference to a value that nothing on the way to this line produces |
| `D002` | a value that only some paths produce, read without `?` |
| `D003` | an output that the line does not have |
| `D004` | an output whose type the parameter does not take |
| `D005` | a reference without `?` to an output in the global handler |
| `D006` | a loop variable that is not visible here |
| `D007` | a fact that `run` does not have |
| `D008` | a key that `[config]` does not have |
| `D009` | an input or a config value whose type the parameter does not take |
| `D010` | a key of an output that is not a `dict` |
| `D011` | a one-part reference that is neither a loop variable nor a `pick` line |
| `D012` | a line of another scenario read without the scenario's name |
| `D013` | a field of a row in `RETURN`, a `PER` source or a condition: only the worker of a step reads rows |
| `D014` | a field of a `Slice` or a `Chunk` |
| `D015` | a reference in a scenario with `NEEDS` to something that is not an input or a line of it |

### `P`: the plan

| Code | Problem |
|---|---|
| `P001` | a line that matches two steps of one source, unless one sentence is the other with more fixed words: then the longer one is meant ([05](05-steps.md#two-sentences-that-fit)) |
| `P002` | a line that no step matches |
| `P003` | a line that does not fit the pattern of its step |
| `P004` | a literal that is not of the type of its parameter |
| `P005` | a flow file that cannot be read, or that does not end in `.skein` ([11](11-config-cli-api.md#flow-files)) |
| `P010` | a name that is taken |
| `P011` | a reserved word used as a name |
| `P012` | an input that was not given |
| `P013` | a `GO` back without `AT MOST <n> TIMES` |
| `P014` | a scenario that can call itself |
| `P015` | a driver that is not bound in `skein.toml` |
| `P016` | a capability that the contract of the driver does not have |
| `P017` | an environment variable that is not set |
| `P018` | no executor offers the tags of the line |
| `P019` | two tags that set one thing differently |
| `P020` | a retry of a step that is not safe to repeat |
| `P021` | a step without a description |
| `P022` | a tag of a `REQUIRES` line that no executor instance offers |
| `P023` | a line that resolves to another step than `skein.lock` holds, or a lock that cannot be read or written |
| `P025` | a step that imports an I/O module directly (`check --strict`) |
| `P026` | a route that names an unknown code or output, or compares in a way its type does not allow |
| `P027` | a secret with a default in `[env]` |
| `P028` | a dry run over a step without values for its outputs |
| `P029` | `skein step` with a reference other than `input` or `config` |
| `P030` | a table under a step that takes none |
| `P031` | a literal that breaks the step's rules |
| `P032` | `cache=True` on a line that is not safe |
| `P033` | a stop that names no line ([21](21-run-controls.md)) |
| `P034` | a stop at a line that the engine does not execute |
| `P035` | `rerun --from` after a line that changed |
| `P036` | `ALLOW … FAILURES` and `STOP ON FAILURE` under one `PER` |
| `P037` | an input, a config value, or a path outside the project that names a file or folder that does not exist or cannot be read; also on remote storage |
| `P038` | a URI whose scheme no installed package knows ([19](19-large-sources.md#remote-storage-s3)) |
| `P039` | the driver a line is bound to refuses a schema its step declares ([05](05-steps.md#schemas)) |
| `P040` | an output of a parallel scenario read in a scenario without `AFTER` for it |
| `P041` | `AFTER` names a scenario that is not parallel, or that no line before the `RUN` starts |
| `P042` | `AFTER` names a scenario that was started more than once: use the `AS` name |
| `P043` | scenarios that wait for each other |
| `P044` | a scenario with `IN PARALLEL`, `AFTER`, `ONCE` or an `OTHERWISE` at its end reached without `RUN`, or an `ON` route under the `RUN` of a parallel scenario |
| `P045` | a `WITH` line whose binding fits no driver of the step, or more than one; one with several bindings that does not read as the `using` sentence of the step |
| `P046` | a call that does not give what the scenario `NEEDS`, or a run that starts in such a scenario |
| `P047` | a line with `ONCE` and a value, but without `AS`; `ONCE` without a value under a title |
| `P048` | a secret of a line that is not defined where its executor runs the jobs ([16](16-placement.md#secrets-of-an-instance)) |
| `P049` | an executor that cannot say which secrets it has |
| `P050` | an executor whose workers share no folder with the engine, and a run store that is a folder |
| `P051` | `--on <instance>` that cannot work: an unknown instance, one without `store = "sync"`, a run store that is a folder, a flow outside the project, or an image with another version of the project |
| `P052` | a line that fits steps of two or more packages, when its `WITH` lines do not say which one is meant ([05](05-steps.md#the-same-sentence-in-two-packages)) |
| `P053` | `SERVE` names a service that `skein.toml` does not have |
| `P054` | a line uses a service that `BACKGROUND` does not serve |
| `P055` | a service whose driver contract cannot be told |
| `P056` | the step under `OTHERWISE` does not give an output of its line that is read, or gives it with another type |

### `R`: the project, its packages and its runs

| Code | Problem |
|---|---|
| `R001` | a step folder or a run that does not exist |
| `R002` | a step file or package that cannot be imported, or a run that another engine holds |
| `R003` | a package without steps, or a run that cannot go on from here |
| `R004` | a step that is declared wrongly |
| `R005` | the project configures something that cannot be: the `inline` executor, an executor whose type refuses its options, or a driver binding that cannot be loaded or whose `Config` cannot be built |
| `R006` | a run that cannot resume: its journal or `run.json` is unusable |
| `R007` | a broken `skein.drivers` or `skein.executors` entry point |
| `R008` | a step or driver package declares no `SKEIN_INTERFACE`, or another number than the core's ([18](18-interface-and-packages.md#how-a-package-declares-it)) |
| `R009` | a warning: a step file imports another step file ([05](05-steps.md#helper-modules)) |
| `R010` | a warning: a step calls `structured` of a driver and declares no `schemas` ([05](05-steps.md#schemas)) |
| `R011` | a `START` line that no installed trigger writer accepts ([18](18-interface-and-packages.md#trigger-packages)) |
| `R012` | a trigger writer that cannot be loaded, fails, or gives a file it may not give |

### `C`: configuration and settings ([17](17-settings-and-services.md))

| Code | Problem |
|---|---|
| `C001` | `skein.toml` cannot be read |
| `C002` | a wrong or unknown entry in `skein.toml` |
| `C003` | a setting that is required and has no value |
| `C004` | a secret written in a file |
| `C005` | a setting whose value has a wrong type or fails its check |
| `C006` | a setting that the schema does not have |
| `C007` | a settings file or `config/schema.py` that cannot be used |
| `C008` | a secret project setting read by a line that is not a step line |
| `C009` | a run store that cannot be opened ([16](16-placement.md#3-the-run-store)) |

### `L`: the rules of `skein lint`

They are explained in [18](18-interface-and-packages.md#skein-lint-checking-a-package): the package `L001`, `L002`, `L003`, `L004`, `L005`; its steps `L010`, `L011`, `L012`, `L013`, `L014`, `L015`, `L016`; its drivers `L020`, `L021`, `L022`, `L023`, `L024`, `L025`, `L026`, `L027`, `L028`.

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

`scripts/migrate_features.py` does these changes on `.feature` files and on feature text inside Python test files. Then `skein migrate flow` and `skein migrate extension` bring the project to the forms of today ([11](11-config-cli-api.md#flow-files)).

## From 0.5 to 0.6

| 0.5 | 0.6 |
|---|---|
| `FEATURE: <name>` | `FLOW: <name>` |
| the folder `features/`, `[skein] features` | the folder `flows/`, `[skein] flows` |

`skein migrate flow` does these changes ([11](11-config-cli-api.md#flow-files)). A file with the old keyword is `S063`.

## From 0.6 to 0.7

| 0.6 | 0.7 |
|---|---|
| `WITH model = model_fast` | `WITH the fast model [model_fast]` |
| two `WITH` lines for two drivers of one contract | `WITH [model_smart] writes and [model_fast] checks`, and a `using` sentence on the step ([05](05-steps.md#two-drivers-of-one-contract)) |
| `@needs:gpu` above a line, a scenario or `FLOW:` | `REQUIRES a graphics card [gpu]` under it |
| a scenario reads the lines of the scenarios that call it | still works; `NEEDS {item} because {reason}` names what it reads, and each `RUN` or `GO` gives it |
| a thing is done again by each run | still so; `ONCE for the ticket {ticket.id}` does it once |
| `ONCE`, `NEEDS`, `REQUIRES` and `SERVE` as names | reserved words (`P011`) |

`skein migrate with` and `skein migrate requires` do the first and the third change ([11](11-config-cli-api.md#flow-files)). The old forms are `S070` and `S040`. The plan of a migrated flow is another one, so a run that was paused before needs `skein resume --force`.
