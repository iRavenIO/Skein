# 01 · Concepts

Every other document uses these terms with exactly these meanings.

## Authoring

| Term | Meaning |
|---|---|
| **Feature** | A `.feature` file: one workflow. |
| **Scenario** | A named part of a feature. The first scenario is the entry; the others run only when a jump or a call reaches them. |
| **Keyword** | The first word of a line: `When`, `Then`, `Wait`, `Watch`, or a control word. It decides the kind that runs the line. `And` and `But` repeat the keyword above. |
| **Line** | One line of a scenario. It is either a **step line** (keyword plus a sentence matched to a step definition) or a **control line** (`Go to`, `Run`, `Each`, `Return`, `Fail with`). |
| **Sub-line** | An indented line under a line that changes how that one line behaves: `As:`, `Retry`, `Timeout`, `With`, `On … go to:`, `Keep going`, a doc string. |
| **Background** | The block that applies to the whole run: watcher lines and the global failure handler. |
| **Reference** | `{…}` inside a line: a value read from the run context. See [04](04-feature-language.md#references). |
| **Reference name** | The name a line's outputs are read under. By default the step's name, or the target scenario in snake_case for `Run` and `Each`; `As:` changes it. Unique within a feature. |

## Definitions

| Term | Meaning |
|---|---|
| **Step definition** | Python code with a pattern, a description, drivers, env, typed outputs, codes, retry, timeout and hooks. Written as a function under the keyword's decorator (`@then`), or as a class that inherits from the keyword's base class (`Then`) when it has several methods. |
| **Base class** | `When`, `Then`, `Wait`, `Watch` in the SDK: what a step of that keyword may define. Each has a decorator of the same name in lower case. |
| **Pattern** | The sentence after the keyword that a step answers to, with typed parameters such as `{n:int}`. Patterns exist only in Python; a feature line never defines a parameter. |
| **Kind** | When and how a line runs: start, task, wait, watch, scenario. Each owns its keywords. Built into the core. |
| **Driver contract** | A class that lists capabilities (name, signature, flags) and does no I/O. |
| **Driver implementation** | A subclass of a contract that does the I/O. A fake is an implementation too. |
| **Capability** | One method of a driver, flagged `read_only` and `idempotent`. |
| **Safe step** | A step whose declared capabilities are all read-only or idempotent. A step with no drivers is safe. Never set by hand. |
| **Tag** | A word that states what a line needs: `container`, `gpu`, `network:internal`. The only infrastructure vocabulary in steps and features. |
| **Executor type** | Code that runs a job somewhere. V1: `local` (a subprocess) and `inline` (in-process, for tests). |
| **Executor instance** | A named, configured use of a type in `skein.toml`, with the tags it offers. A line goes to the first instance that offers all of its tags. `inline` is selected through the API for tests, not configured in `skein.toml`. |
| **Run store** | The one place that holds a run's folder. Jobs exchange data only through it. V1: a directory. |
| **Step job** | Everything an executor needs to run one phase of one step, as JSON. |
| **Worker** | The program that runs one step job: `job.json` in, `result.json` out. |

## Running

| Term | Meaning |
|---|---|
| **Plan** | The resolved form of a feature: step lines bound to steps, control lines retained, references checked against their producers. The API also returns problems; only a plan with no problems can run. |
| **Plan problem** | Anything the planner rejects. Exit status 2; nothing ran. |
| **Engine** | The run loop. It runs no step code. |
| **Run** | One execution of one feature, kept in `.runs/<run-id>/`. |
| **Frame** | One activation of a scenario: the scenario, the position in it, and a context. `Run` pushes a frame; a jump stays in the current frame. |
| **Jump** | `Go to:` or a route. Control moves to another scenario in the same frame and does not come back to the line. |
| **Call** | `Run "S"`. Control enters S in a new frame and returns to the next line when S ends. |
| **Route** | An `On … go to:` sub-line: a conditional jump after a step. |
| **Result** | What a step returns: a code, outputs, metrics. |
| **Step code** | The outcome of a step: `0` ok, `1` failed, `2`–`99` outcomes the step declares by name. |
| **Exit status** | What the `skein` process returns: `0` passed or skipped, `1` failed, `2` invalid, `3` paused, `4` internal error. |
| **Run status** | `passed`, `failed`, `skipped`, `paused`; `invalid` when refused. An unfinished run's folder records `running`. |
| **Run context** | The run's data: inputs, config, every committed output, metric totals. Ordinary steps receive data through parameters; watchers receive a read-only run view. |
| **Commit** | The engine adding one step's outputs to the context, producing the next version. |
| **Journal** | `journal.jsonl`: the append-only record of a run and the only source for resume. |
| **Watcher** | A `Watch` line under Background, run on lifecycle events. A **gate** is a blocking watcher on `step.before`. |
| **Handler** | The scenario a failure goes to: a local `On fail go to:` under a line, or the global one in Background. |

## Two words that are easy to confuse

**Step code** and **exit status** are different numbers on different levels. A step returning code `2` means "the outcome this step calls `high_risk`". The process exiting with status `2` means "the plan is invalid". The documents never use one word for both.
