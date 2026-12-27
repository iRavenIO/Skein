# 01 · Concepts

Every other document uses these terms with exactly these meanings.

## Authoring

| Term | Meaning |
|---|---|
| **Flow** | A `.skein` file: one workflow. |
| **Scenario** | A named part of a flow. The root lines, or without them the first scenario, are the entry; the others run only when a jump, a call or a route reaches them. |
| **Root lines** | The lines directly under `FLOW:`, before the first scenario: the main flow. They are stored as a scenario named `(root)`. |
| **Outline** | A `SCENARIO OUTLINE`: a scenario that runs once per item of a source, named by its last line, `PER [x] IN {source}`. `RUN` runs it. |
| **Scope** | The scenario a line is written in. Line names are local to their scope; the lines of the root scope (the root lines, or the first scenario) are visible everywhere. |
| **Keyword** | The first word of a line, written in capitals: `START`, `GIVEN`, `WHEN`, `THEN`, `WAIT`, `WATCH`, or a control word. It decides the kind that runs the line. `AND` and `BUT` repeat the keyword above. |
| **Line** | One line of a scenario. It is either a **step line** (keyword plus a sentence matched to a step definition) or a **control line** (`GO`, `RUN`, `RETURN`, `FAIL`). |
| **Sub-line** | An indented line under a line that changes how that one line behaves: `AS`, `RETRY`, `TIMEOUT`, `WITH`, `ONCE`, `REQUIRES`, `ON` (a route, with its `GO`), a doc string or a data table. |
| **Background** | The block that applies to the whole run: watcher lines and the global failure handler. |
| **Reference** | `{…}` inside a line: a value read from the run context. See [04](04-flow-language.md#names-and-references). |
| **Mark** | The part of a line that the engine reads: `{…}` holds a value, `[…]` a name (a scenario, a line name, a loop variable, a condition). The rest of a control line is free text for the reader. |
| **Line name** | The name a line's outputs are read under. By default the step's name, or the target scenario in snake_case for `RUN`; `AS` changes it. Unique within a scope. |
| **Key** | Where the context holds a line's outputs: the line name in the root scope, `<scenario>.<name>` elsewhere. `Run.outputs(key)` takes it. |
| **Loop variable** | The `x` of `PER [x] IN …`: the item of a pass, read as `{x}` or `{x.field}`. |

## Definitions

| Term | Meaning |
|---|---|
| **Step definition** | Python code with a pattern, a description, drivers, env, typed outputs, codes, retry, timeout and hooks. Written as a function under the keyword's decorator (`@then`), or as a class that inherits from the keyword's base class (`Then`) when it has several methods. |
| **Base class** | `Start`, `Then` (with `Given` and `When`, which are `Then`), `Wait`, `Watch` in the SDK: what a step of that keyword may define. Each has a decorator of the same name in lower case. |
| **Pattern** | The sentence after the keyword that a step answers to, with typed parameters such as `{n:int}`. Patterns exist only in Python; a flow line never defines a parameter. |
| **Kind** | When and how a line runs: start, task, wait, watch, scenario. Each owns its keywords. Built into the core. |
| **Driver contract** | A class that lists capabilities (name, signature, flags) and does no I/O. |
| **Driver implementation** | A subclass of a contract that does the I/O. A fake is an implementation too. |
| **Capability** | One method of a driver, flagged `read_only` and `idempotent`. |
| **Safe step** | A step whose declared capabilities are all read-only or idempotent. A step with no drivers is safe. Never set by hand. |
| **Tag** | A word that states what a line needs: `container`, `gpu`, `network:internal`. The only infrastructure vocabulary in steps and flows. |
| **Executor type** | Code that runs a job somewhere. In the core: `local` (a subprocess) and `inline` (in-process, for tests). |
| **Executor instance** | A named, configured use of a type in `skein.toml`, with the tags it offers. A line goes to the first instance that offers all of its tags. `inline` is selected through the API for tests, not configured in `skein.toml`. |
| **Run store** | The one place that holds a run's folder. Jobs exchange data only through it. A folder, or the store of an installed package. |
| **Step job** | Everything an executor needs to run one phase of one step, as JSON. |
| **Worker** | The program that runs one step job: `job.json` in, `result.json` out. |

## Running

| Term | Meaning |
|---|---|
| **Plan** | The resolved form of a flow: step lines bound to steps, control lines retained, references checked against their producers. The API also returns problems; only a plan with no problems can run. |
| **Plan problem** | Anything the planner rejects. Exit status 2; nothing ran. |
| **Engine** | The run loop. It runs no step code. |
| **Run** | One execution of one flow, kept in `.runs/<run-id>/`. |
| **Frame** | One activation of a scenario: the scenario, the position in it, and a context. `RUN` pushes a frame; a jump stays in the current frame. |
| **Jump** | `GO` or a route. Control moves to another scenario in the same frame and does not come back to the line. |
| **Call** | `RUN [S]`. Control enters S in a new frame and returns to the next line when S ends. Over an outline, one frame per item (a **pass**). |
| **Route** | An `ON … [condition]` sub-line with its `GO`: a conditional jump after a step. |
| **Result** | What a step returns: a code, outputs, metrics. |
| **Step code** | The outcome of a step: `0` ok, `1` failed, `2`–`99` outcomes the step declares by name. |
| **Exit status** | What the `skein` process returns: `0` passed or skipped, `1` failed, `2` invalid, `3` paused, `4` internal error, `5` passed with failed passes. |
| **Run status** | `passed`, `failed`, `skipped`, `paused`; `invalid` when refused. An unfinished run's folder records `running`. |
| **Run context** | The run's data: inputs, config, every committed output, metric totals. Ordinary steps receive data through parameters; watchers receive a read-only run view. |
| **Commit** | The engine adding one step's outputs to the context, producing the next version. |
| **Journal** | `journal.jsonl`: the append-only record of a run and the only source for resume. |
| **Watcher** | A `WATCH` line under Background, run on lifecycle events. A **gate** is a blocking watcher on `step.before`. |
| **Handler** | The scenario a failure goes to: a local `ON [failed]` under a line, or the global one in Background. |

## Two words that are easy to confuse

**Step code** and **exit status** are different numbers on different levels. A step returning code `2` means "the outcome this step calls `high_risk`". The process exiting with status `2` means "the plan is invalid". The documents never use one word for both.
