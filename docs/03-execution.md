# 03 · Execution

One run, from the command to the exit status. This document is the single source for run-time behaviour; the pseudocode at the end and the charts here say the same thing.

## 1. Before anything runs

```mermaid
flowchart LR
    A(["skein run x.skein --input k=v"]) --> B["Resolve env<br/>shell, then --env file, then skein.toml"]
    B --> C["Parse the flow"]
    C --> D["Load definitions<br/>steps in use, bound drivers"]
    D --> E["Plan<br/>match, bind, check"]
    C -. "syntax error" .-> X(["exit 2, nothing ran"])
    E -. "plan problem" .-> X
    E --> G["Create .runs/RUN-ID/<br/>write plan.json"]
    G --> H(["Run loop"])
```

Problems are collected before execution. The CLI prints their locations and hints when available. The plan checks are listed in [04](04-flow-language.md#plan-checks). `--input k=v` supplies text; `--input k=@file` supplies the file's text. Running a folder needs `--all`; the command returns the highest exit status of its runs.

## 2. The run loop

The engine keeps a **stack of frames**. A frame is one activation of a scenario with its own position and context. The journal's `run.started` record comes before the `START` job, so a skipped run still has a journal. The watcher event of that name comes only after a match. `run.json` initially records `running` with no exit status; `skein runs --status running` lists runs the engine has not finished.

```mermaid
flowchart TB
    S0{"START line present?"} -- no --> RS["run.started"]
    S0 -- yes --> S1["Run the START step"]
    S1 --> S2{"Matched?"}
    S1 -- "job failed" --> SF(["failed, exit 1; no handler"])
    S2 -- no --> SK(["skipped, exit 0"])
    S2 -- yes --> RS
    RS --> N{"Top frame has a next line?"}
    N -- yes --> EX["Execute the line<br/>section 3"]
    EX --> STOP{"A stop matches?<br/>(--to, --pause)"}
    STOP -- yes --> PAUSE(["paused, exit 3<br/>run.paused with stop"])
    STOP -- no --> DEC["Decide what is next<br/>section 4"]
    DEC --> N
    N -- no --> POP["End the frame<br/>keep its RETURN value"]
    POP --> ST{"Stack empty?"}
    ST -- no --> CD["Decide the finished RUN line"] --> N
    ST -- yes --> FIN["Emit run.finished to watchers<br/>wait for async watchers<br/>write run.json"]
    FIN --> EXIT(["passed: exit 0 · failed: exit 1"])
```

### Branches

A run is one or more **branches**. A branch has its own frame stack, and its own place in the line it is in. The main branch is `root`; a flow that asks for nothing parallel has only that one.

The engine is one process with one thread. It goes on with a branch until that branch waits: for a job, for the delay before a retry, for the next check of a `WAIT` line. Then it takes the next branch that can go on. When none can, it waits for the first job that finishes (`Executor.wait_any`, [07](07-executors.md#the-interface)), writes its record, and goes on with the branch of that job. So only jobs run at the same time, and only the engine writes the journal.

| State of a branch | It |
|---|---|
| `ready` | has a line to go on with, or to decide on |
| `running` | waits for its job |
| `waiting` | waits for a free slot, a time, or other branches; or for a resume, when the run pauses or stops |
| `done`, `failed` | has ended |

A gate (a blocking `WATCH` step), the `START` line and the job that writes the rejected passes run from start to end: no new line starts meanwhile.

Every record of the journal names its branch in the field `branch`.

**Passes.** Each pass of an outline with `IN PARALLEL {n}` is a branch, for `n` above 1. Its id is the line of the `RUN` and the number of the pass: `2:3`. Inside another branch the id of that one comes first (`2:3/8:1`), and when the line makes branches again, in a loop or in a later pass, it gets a number (`2#2:1`). The branch of the `RUN` line waits until all its passes ended, then the line has its outputs. The first `call` record of a branch names the branch that started it, in `caller`. Passes without `IN PARALLEL` stay on the branch of their caller, one after another.

**Parallel scenarios.** The `RUN` line of a scenario that ends with `IN PARALLEL` ([20](20-language.md#parallel-scenarios)) runs on a branch of its own, whose id is the line (`2`, `2:3/8`, `2#2`). The branch works on a copy of the context; the branch of the caller goes on with its next line. The first record of the branch is `branch.started`, the last `branch.finished`, with its status, outputs, metrics and failure. A `RUN` whose scenario ends with `AFTER` waits before the line starts. When the named branches have ended, the record `join` gives their outputs to its context.

A frame ends only when the branches it started have ended, also when it fails: they finish, and then the failure goes to the caller or the handler.

A run has at most `max_parallel` jobs at the same time, and an executor at most its own `max_jobs`. A line whose job finds no free slot waits for one.

### Stops

A run control ([21](21-run-controls.md)) can pause the run after a line has run: `--to <stop>` the first time its line runs, `--pause` after every line (inside an outline, only during the first pass of each `RUN` line). A line has run when its outcome is committed and the engine is about to decide what comes next. The controller asks before every decision, also after `START` and when a called frame returns to its `RUN` line (a `RUN` line that only starts its call has not run). On a match the engine waits for async watchers, appends `run.paused` with `stop` (line, key, `by`), writes `run.json` with `stopped` and exits 3. The decision is left to resume (section 7). Every `run.json` records the session's `controls`: `{"to": <line or null>, "pause": <bool>}`.

### Jumps and calls

| Line | Effect on the stack | Context |
|---|---|---|
| `GO to [S]`, or a route | The current frame continues at the first line of S. No frame is added. A `GO` with `AT MOST N TIMES` counts per activation of the frame. | unchanged |
| `RUN [S]` | Push a frame for S. When S ends, pop and decide the `RUN` line. | starts with the caller's frame id and context; hands its updated context back on success |
| `RUN [S]` where S is an outline | Resolve the `PER` source in the caller's frame; for a list file, one job of `IndexRows` first. For each item in order, push a frame, run it to its end, pop. Passes run one after another, or with `IN PARALLEL {n}` on [branches](#branches). | each pass gets a branch: a copy with the loop variable `{x}` set |
| `RETURN {ref}` | Ends the frame and sets its value, or its named values. | nothing |
| `FAIL "reason"` | Fails the line. No retries, no hooks. | nothing |

An outline may iterate over a list, over the rows of an indexed list file (`Rows`, `IN BATCHES OF <n>`, one row by default) or over the bytes of any file (`IN CHUNKS OF <size>`). **The engine writes no data and reads none**: it computes each pass's `Slice` or `Chunk` from a count or a size. It clones a file source into the run store where that is free. It records the source in the line's first `call` record so resume rebuilds it. Indexing a list file and writing `rejected.jsonl` are jobs of the built-in steps `IndexRows` and `WriteRejected`; each has an execution number of its own. A failed pass is recorded (`{"pass", "item", "reason", "message", "step"}`, journaled with the pass's `return` record) and the next pass runs, unless the outline says `STOP ON FAILURE`. When the last pass ends and a pass failed, one `WriteRejected` job writes the records, and a failure of that job fails the `RUN` line. `SAMPLE <n>` (or `skein run --sample`) runs a fixed subset: the first `call` record carries `sample`, and the `item` of a pass is its index in the whole source. The `results` of every outline are capped at `max_output_bytes`. The run log has a `pass.finished` record per pass. See [19](19-large-sources.md).

**A jump never leaves the current call.** If a scenario reached through `RUN` jumps to another scenario, the frame is still the same frame; when that scenario ends, control returns to the caller. This holds for every pass of an outline.

When the entry frame ends, the run ends.

A `RUN` line stores the value of a `RETURN` as `{ref.value}`, a null value included, and named values as `{ref.<name>}`; a scenario with no `RETURN` stores nothing. An entry-frame `RETURN` ends the run without committing that value; `run.json` keeps it as `returned`. Each pass starts at context version 1; only its returned value and metric growth are merged into the caller. A failed pass reports its pass number and zero-based item index. Outputs are committed under the line's key (`<scenario>.<name>` outside the root scope).

A `START` line runs one job with no retries or hooks. A `Result.skip` ends the run as skipped; its explanation is in `Run.reason`, `run.json` and the summary. Any nonzero code fails the run before handlers or watchers start.

## 3. Executing one step line

This is the task kind (`GIVEN`, `WHEN`, `THEN`). The wait kind shares gates, hooks and commits; its polling rules are in section 6.

```mermaid
flowchart TB
    A["step.before: gates run, in Background order"] --> B{"All allow?"}
    B -- no --> V["Line failed, reason vetoed<br/>the step did not run"]
    B -- yes --> C["Attempt n: run job on the executor"]
    C --> D{"Result?"}
    D -- "code 0 or a declared code" --> OK["cleanup job, if the step defines cleanup"]
    OK --> CM["Commit outputs to the context"]
    CM --> AF["step.after: async watchers start"]
    D -- "error, timeout or crash" --> R{"Attempts left and this reason is retried?"}
    D -- "code 1 returned by the step" --> R
    R -- yes --> W["step.retrying<br/>wait delay, grown by backoff"] --> C
    R -- no --> F1["on_failure job, if defined"]
    F1 --> F2["cleanup job, if defined"]
    F2 --> F3["step.failed, then step.after"]
```

Rules:

- **Hooks are jobs.** `run`, `on_failure`, `cleanup` (and `begin`, `check` for `Wait` steps) each run as their own step job. A hook therefore still runs after a timeout killed the `run` job. Hooks share no memory with `run`; they get the same parameters and, for `on_failure`, the error as data. A hook job is only submitted if the step defines that hook.
- **Hooks cannot change the result.** A hook that fails is logged and nothing else.
- **`cleanup` runs once per line execution**, after the last attempt, on success and on failure.
- **Retry applies to errors, timeouts and worker crashes.** A step that returns code `1` on purpose is not retried unless its `retry_on` includes `failed`. An error that says it is not retryable (a `DriverError(retryable=False)`, a wrong output type, an oversized output) is never retried. Declared codes `2`–`99` are outcomes, never retried.
- **A vetoed step never ran**, so it has no hooks.
- Nothing is committed for a failed line.

A veto writes no `line.started`, `step.failed` or `step.after`, unless the line has an `OTHERWISE`: then `line.started` has the failure, and `step.after` follows. A veto is a failure like any other for an `OTHERWISE`, also for the one of the scenario or of the `RUN` line: the run can pass although a gate said no. The end of the run and the list `settled` name it with the reason `vetoed`. A step under `OTHERWISE` that must not take a veto looks at `ctx.failure.reason`. A `Retry` sub-line sets the attempt limit and a fixed delay (backoff 1); retry reasons still come from the step's policy. Hooks write `hook.finished` rather than `attempt.finished`, and their metrics are not committed.

### `OTHERWISE`

A line with an [`OTHERWISE`](20-language.md#otherwise-what-is-done-instead) that has failed for good, after its attempts and its hooks, has not ended yet. The step under `OTHERWISE` runs in the same run, at once:

| The step | The line |
|---|---|
| gives code 0 | passed; the outputs of the step are committed under the name of the line |
| gives `Skip("why")` | skipped: it commits no outputs and takes no route, and the next line runs |
| fails, or gives another code | failed, with its own first failure; then `ON [failed]` and the handler as without an `OTHERWISE`. The log has the failure of the step as a warning |

- **When.** After every failure of the line: a returned code 1, an error, a timeout, a wait whose deadline passed, a gate that said no, a parameter that could not be made ready, a `GO` whose cap is used up, `interrupted`. A `fallback` of the line's own `on_failure` comes first; then nothing has failed.
- **Its own execution.** The step has an execution number and a folder of its own, `steps/<NNNN>-<step>/`, and its own attempts, hooks and settings. Its result does not go through the result cache.
- **Events.** `step.before`, `step.retrying`, `step.failed` and `step.after` are emitted for the step as for any other; a watcher with `only` for a task keyword sees them. The line has one `step.after`, after the step, with how the line ended. A gate that says no to the step means that it did not help.
- **Journal.** `otherwise.started` when the step starts, `otherwise.finished` when it has ended, after the commit. Both have the first failure of the line.
- **Resume.** A run that stopped after the line had failed goes on with the step; the line does not run again. The table of [section 7](#7-resume) holds for the attempts of the step.
- **Dry run.** The step is skipped or run as any step ([section 8](#8-dry-run)).

A call has two more places for an `OTHERWISE`. The order goes from the inside out, and each runs only when the one before it did not help:

1. the `OTHERWISE` of the line that failed;
2. the `ON [failed]` of that line;
3. the `OTHERWISE` at the end of its scenario. It runs once for a call, and once for each failed pass of an outline. When it passes, the call returns what the step gave, and the pass counts as passed;
4. the `OTHERWISE` under the `RUN` line, after `ALLOW … FAILURES` was applied to an outline. When it passes, the `RUN` line has passed with the outputs of the step;
5. the `ON [failed]` of the `RUN` line, and then the same from 3 for the scenario of that line;
6. the handler of the run.

In parallel branches each branch settles its own failures, before the branch counts as failed.

With `ONCE`, a job writes what became of the record after the step ([20](20-language.md#a-lost-answer)): after a lost answer a later run runs only the `OTHERWISE` again, or nothing.

Watchers get a frozen frame context in `steps/<NNNN>-<watcher>/run_view.json`, with metrics set to the run totals. Each watcher job has its own execution number but no `line.started`, so `Run.executions` lists only lines. The `only` filter applies to `step.*` events, not run or scenario events. Watcher results, including metrics, stay in the journal and logs and do not change the context.

## 4. Deciding what is next

Exactly one module decides: `engine/decide.py`. It gets the line and its outcome and returns one action.

```mermaid
flowchart TB
    O{"Line outcome"} -- "ok" --> RT{"A route matches?<br/>top to bottom, first wins"}
    RT -- no --> NX["Next line"]
    RT -- yes --> BK{"Route jumps back<br/>and its cap is used up?"}
    BK -- no --> JP["Jump"]
    BK -- yes --> FL["Line failed, reason loop_cap<br/>nothing of the line is committed"]
    O -- "failed" --> FL2["Failure"]
    FL --> FL2
    FL2 --> LH{"ON [failed] under this line,<br/>or under a RUN line that called it?"}
    LH -- yes --> REC["Jump to it<br/>the run is not marked failed"]
    LH -- no --> INH{"Already inside the global handler?"}
    INH -- yes --> END(["End the run: failed"])
    INH -- no --> GH{"Background has ON [failed]?"}
    GH -- no --> END
    GH -- yes --> HAND["Mark the run failed<br/>drop all frames<br/>run the handler scenario"]
    HAND --> END2(["then end the run: failed"])
```

A line with an [`OTHERWISE`](#otherwise) comes to this chart when its step has ended: as `ok` when the step passed or skipped the line, else as `failed`. A line whose route is used up runs its `OTHERWISE` first too.

The two handlers mean different things:

| Handler | Where | Meaning | Run status afterwards |
|---|---|---|---|
| **Local** | `ON [failed]` with `GO to [S]` under a line | Recovery. The author chose what happens when this line fails. | not affected; the run can still pass |
| **Global** | `ON [failed]` with `GO to [S]` in Background | Reporting. The run has failed; S runs once as the last thing. | always `failed` |

A failure in a called scenario that has no local handler on the failing line ends that frame and becomes the failure of the calling `RUN` line, which may have its own `ON [failed]`. This repeats outward, frame by frame; the global handler is asked last. Inside a pass of `Each` with `Keep going`, an unhandled failure ends only that pass.

An unhandled failure inside the global handler ends the run instead of starting the global handler again. Local handlers and called frames are checked first, even inside the global handler. A failure inside a local recovery scenario follows the same chart again. To fail the run on purpose from a recovery scenario, use `Fail with "reason"`.

The failing line is available to the handler as `{run.failure.step}`, `{run.failure.reason}` and `{run.failure.message}`. `step` keeps the first failing line's reference name (or its text when unnamed) as the failure moves outward. The handler's `jump` record carries this failure for resume. If the global handler fails, the run still reports the original failure and logs the handler's failure. Reasons: `failed`, `error`, `timeout`, `crashed`, `vetoed`, `loop_cap`, `too_many_failures`, `all_passes_failed`, `after_failed`, `interrupted`, `service_not_ready`, `service_failed`, `fail_line`.

## 5. Run status

```mermaid
stateDiagram-v2
    [*] --> planning
    planning --> invalid: plan problem
    planning --> running: plan ok
    running --> skipped: START step did not match
    running --> paused: a WAIT step is not done, mode exit
    running --> paused: a stop matched (--to, --pause)
    paused --> running: skein resume
    running --> passed: entry frame ended, not marked failed
    running --> failed: unhandled failure, or global handler ran
    invalid --> [*]
    skipped --> [*]
    passed --> [*]
    failed --> [*]
```

| Run status | Exit status |
|---|---|
| passed, skipped | 0 |
| passed, with one or more failed passes of an outline | 5 |
| failed | 1 |
| invalid | 2 |
| paused | 3 |
| failed because the engine itself crashed | 4 |

Ctrl-C cancels the active job, journals its interrupted result and exits 1 with reason `interrupted`. It writes no `run.finished`, so the run can resume. Other engine exceptions, including journal write failures, exit 4 and write a traceback to `skein.log` and `run.json` when possible.

## 6. Waiting

A `WAIT` step has `begin()` (optional, runs once) and `check()` (polled).

- `TIMEOUT` on a `WAIT` line is the **total deadline**, not a per-attempt limit. It starts when the line starts, so the time `begin` takes counts, and it is journaled before `begin` runs; resume uses the journaled deadline. The default in the `Wait` base class is 1 h.
- `poll` is the interval between checks (default 30 s). Each check is its own short job with `check_timeout` (default 60 s).
- A `WAIT` step may declare only capabilities that are read-only or idempotent. The planner enforces it, so `begin` and `check` are always safe to repeat.
- A check still pending at or after the deadline fails the line with reason `timeout`.

`begin` uses the retry policy and `check_timeout`. If it fails after its attempts, hooks run and no check runs. Jobs live in `steps/<NNNN>-<ref>/begin-<n>/` and `check-<n>/`; a check's `ctx.attempt` is its poll number.

A pending check commits nothing and resets the consecutive-failure count. Errors, timeouts and crashes are retried at the next poll; three in a row fail the line, and a failure the step marks not retryable (a `DriverError` with `retryable=False`) fails it at once. A returned result, including code 1, finishes the line like a task. The next poll is at the earlier of now plus `poll` and the deadline; a check still pending at or after the deadline fails with reason `timeout`. `wait.checked` records the `WaitState` (deadline, checks, failures, next check, whether `begin` has finished) when the line starts, after `begin`, and after every check, the one that completes the line included.

How the engine waits depends on `--wait`:

| Mode | Behaviour | Use |
|---|---|---|
| `block` (default) | The process stays, shows what it waits for and a countdown, polls. | laptop, short waits |
| `exit` | After a check that is not done, the engine writes the journal and exits with status 3. | CI |

V1 has no server, so nothing calls `resume` by itself. In CI a scheduled job runs `skein resume --paused`, which checks every paused run once: done, then continue; still pending at or after the deadline, then follow the failure path; otherwise exit 3 again. The run store must survive between jobs (`[store] url` on a cache or a shared volume). Durable waits without this come with the server in phase 4.

Resume uses exit mode unless `--wait block` is given; `[skein] wait` applies only to `run`. Before pausing, the engine waits for async watchers. Its last record is `run.paused`; it emits no `run.finished`. `run.json` includes `waiting`: line, step, text, deadline and next check. A run paused by a stop has `stopped` (line, key, `by`) instead of `waiting`, and its `run.paused` has `stop` instead of `waiting`; `skein runs --status paused` and `skein resume --paused` treat it like any paused run.

## 7. Resume

`skein resume <run-id>` continues a run that is `paused` or was interrupted. Unknown, finished or locked runs are refused as `invalid`, exit 2. A run stopped in its `START` line can resume only if that line committed; otherwise start a new run. The engine takes the run's lock, rebuilds the frame stack and the context from the journal and looks at the last record:

| Last record | Action |
|---|---|
| a commit, or `run.paused` | finish deciding the committed line, or continue with the next check |
| `attempt.started` with no `attempt.finished`, or with one that Ctrl-C wrote (`cancelled: true`) | in this order: (1) if `result.json` of that attempt exists and Ctrl-C did not cancel it, use it; (2) if the executor finds the job still running, wait for it; (3) if the step is **safe**, run the attempt again; (4) otherwise the line fails with reason `interrupted` and follows the failure path |
| a hook job that did not finish | use its saved result or wait for its running job; otherwise run the hook again |
| an unfinished watcher job | do not resume it; a gate runs again when its line starts again |

**Another computer.** A run whose files are in a remote store and not here is brought here first; the table is the same ([16](16-placement.md#resume-on-another-machine)).

**Another path.** The project can be at another path than the run started in, such as the checkout of the next job of a CI ([16](16-placement.md#resume-on-another-machine)). `skein part` resumes a run one part at a time ([21](21-run-controls.md#a-run-in-parts-skein-part)).

**`ONCE`.** A line with `ONCE` and a value left a record that says `started`. The same attempt goes on with it, so the table above decides: a safe line runs again, any other one is `interrupted`, and `--rerun-interrupted` runs it. The record stays `started` after an `interrupted`, so other runs stop there too, until `skein once forget` ([20](20-language.md#once-do-a-thing-once-over-all-runs)).

A line can also be `interrupted` without a crash. Nobody knows whether the thing happened when a line with a record fails and all of this holds. Its step is not safe. A call of the attempt was not `read_only`. The last driver call failed with the kind `timeout` or `unavailable`, without `sent: false` in the data of the error. The worker leaves the record `started` and gives the reason `interrupted`; there is no further attempt, and the failure path is the usual one.

**Branches.** Every [branch](#branches) goes on from its own last record, by the table above. A pass that ended is not touched: its value and its failure come from its `return` record, and the outputs of the `RUN` line are put in the order of the passes, not of the records. A run of 0.4.0 or older has one branch.

A run that stopped after a line (section 2) resumes like a run that stopped after a commit: resume finishes deciding the stopped line and does not stop on it again. The old stop is not applied again; `skein resume <run-id> --to <stop>` or `--pause` sets a new one for the rest of the run. A line that already ran in the run does not stop `--to` again. With several branches, a line of another branch that ended after the stop was not looked at yet, so it can still stop the resumed run.

`skein rerun <run> --from <stop>` makes a **new run** that reuses an old run up to the first time the stop line started ([21](21-run-controls.md#skein-rerun-run---from-stop)). It replans the flow as it is now with the old run's inputs. It checks that every line started before the cut has the same line number and `line_hash` in the new plan (`P035` otherwise). It copies the journal records before the cut (job ids and the plan hash of `run.started` rewritten for the new run), the context snapshots and the step folders they refer to. It appends `run.resumed` and continues exactly as resume does. The old run is not changed.

So safe steps run at least once, steps that are not safe at most once, and a step is declared `interrupted` only when the engine cannot know whether it ran. `--rerun-interrupted` overrides case (4) when the operator knows the effect did not happen. Every other way a run can break is in [15](15-failure-modes.md).

Resume reads inputs from `run.started` and configuration again from `skein.toml`. It replans and refuses a changed plan hash unless `--force` is given. It refuses in the same way (`R003`), at the same path too, when a step no longer takes or gives what it did. For this, `run.started` has an entry under `steps` for each step that the flow uses. It holds the step's sentence with the types of its values, and the names and types of its outputs. A changed body, timeout or description is allowed, so a person can correct a step and resume. A run of 0.9 or 0.10 has no such record and goes on without this check. A started line keeps its execution number: journaled job results and commits are reused, without repeating their events or retry delays. A `return` record lets the engine finish deciding the caller's line. Rerun attempts use `<folder>-r<n>` with the same job id and attempt number. V1 waits for a live job instead of killing it to rerun it. An unknown attempt of a step that is not safe gets code 1, reason `interrupted`, not retryable; hooks still run.

## 8. Dry run

`skein run --dry-run` answers "which path would this take, and what would it touch?"

- Steps other than `WAIT` whose declared capabilities are all read-only (or that declare none) run normally.
- Every other step is not executed. Its result is code `0` with the step's declared `dry_outputs`. A `File("name")` or a `Rows(...)` there stands for the file or the rows the step would have made: the run commits a reference to `steps/<NNNN>-<name>/files/name` and does not create the file, so a read-only step that reads it fails in a dry run.
- A step that will not execute and has outputs needs `dry_outputs` for every output with its declared type. The planner reports `P028` for each such line with missing or wrong values and exits 2 before anything runs.
- `WAIT` lines are treated as done at once.
- The run is recorded with `dry_run: true`, and the summary lists every skipped capability call.

A skipped line writes one `attempt.finished` with `skipped: "dry-run"` and capability names, but no `attempt.started` or hooks. Only read-only watchers run. Resume reads `dry_run` from `run.json` and keeps the run dry.

## 9. The controller

```python
# engine/controller.py
def run(plan, state, rt):
    if state.is_new:
        state.is_new = False
        rt.journal.append("run.started", plan_hash=plan.hash, inputs=state.root.inputs)
        write_run_json(rt, state, "running", None)
        root = frames.enter(plan, plan.entry, state.root, "root")
        if plan.start is not None:
            outcome = guarded(rt.kind(plan.start).execute, plan.start, root, rt)
            state.root = root.ctx
            if outcome.is_failed:
                state.failed, state.failure = True, outcome.failure
                return finish(state, "failed", rt)
            if outcome.result is not None and outcome.result.skipped:
                state.skip_reason = outcome.result.message
                return finish(state, "skipped", rt)
            root.index = 1
        rt.emit("run.started", at=root)
        state.stack = [root]
        rt.emit("scenario.started", scenario=plan.entry, frame="root", at=root)

        if plan.start is not None and stops((plan.start, outcome, root), state, rt):
            return stopped(state, rt)

    decision = state.decision  # set by resume for a line it must finish deciding
    state.decision = None
    while decision is not None:
        if stops(decision, state, rt):
            return stopped(state, rt)
        decision = frames.apply(decide.next(*decision, state, rt), state, rt)

    while state.stack:
        frame = state.stack[-1]
        line = frame.next_line()
        if line is None:
            decision = frames.end(state, rt)
        else:
            outcome = guarded(rt.kind(line).execute, line, frame, rt)
            rt.end_replay()
            if outcome.is_paused:
                rt.wait_async_watchers()
                return finish(state, "paused", rt)
            decision = line, outcome, frame
        while decision is not None:
            if stops(decision, state, rt):  # a run control (docs/21)
                return stopped(state, rt)
            action = decide.next(*decision, state, rt)
            decision = frames.apply(action, state, rt)

    status = "failed" if state.failed else "passed"
    rt.emit("run.finished", status=status, at=RootView(state.root))
    rt.wait_async_watchers()
    return finish(state, status, rt)
```

This pseudocode omits path bookkeeping and failure-message defaults. `guarded` is the controller's own safety net: a kind must not raise, and if one does, the line fails with reason `error` instead of the engine dying. Journal write failures escape this guard and stop the engine. `kind.execute` covers section 3 and commits on success. `decide.next` covers section 4. Nothing else in the engine reads routes or handlers. `stops` (in `engine/controls.py`) is the check of section 2; `stopped` waits for async watchers and finishes as `paused`, leaving the decision to resume. `finish` writes `context/root.json` for every run that is not paused; `run.json` has status and failure data, not outputs.
