# 03 · Execution

One run, from the command to the exit status. This document is the single source for run-time behaviour; the pseudocode at the end and the charts here say the same thing.

## 1. Before anything runs

```mermaid
flowchart LR
    A(["skein run x.feature --input k=v"]) --> B["Resolve env<br/>shell, then --env file, then skein.toml"]
    B --> C["Parse the feature"]
    C --> D["Load definitions<br/>steps in use, bound drivers"]
    D --> E["Plan<br/>match, bind, check"]
    C -. "syntax error" .-> X(["exit 2, nothing ran"])
    E -. "plan problem" .-> X
    E --> G["Create .runs/RUN-ID/<br/>write plan.json"]
    G --> H(["Run loop"])
```

All problems are reported together, each with file, line and a suggestion. The plan checks are listed in [04](04-feature-language.md#plan-checks).

## 2. The run loop

The engine keeps a **stack of frames**. A frame is one activation of a scenario with its own position and context.

```mermaid
flowchart TB
    S0{"When line present?"} -- no --> RS["run.started"]
    S0 -- yes --> S1["Run the When step"]
    S1 --> S2{"Matched?"}
    S2 -- no --> SK(["skipped, exit 0"])
    S2 -- yes --> RS
    RS --> N{"Top frame has a next line?"}
    N -- yes --> EX["Execute the line<br/>section 3"]
    EX --> DEC["Decide what is next<br/>section 4"]
    DEC --> N
    N -- no --> POP["End the frame<br/>keep its Return value"]
    POP --> ST{"Stack empty?"}
    ST -- no --> N
    ST -- yes --> FIN["Wait for async watchers<br/>write run.json"]
    FIN --> EXIT(["passed: exit 0 · failed: exit 1"])
```

### Jumps and calls

| Line | Effect on the stack | Context |
|---|---|---|
| `Go to: S`, or a route | The current frame continues at the first line of S. No frame is added. | unchanged |
| `Run "S"` | Push a frame for S. When S ends, pop and continue after the `Run` line. | shared with the caller: outputs stay |
| `Each x in {list} run "S"` | For each item in order, push a frame, run it to its end, pop. Passes run one after another. | each pass gets a branch: a copy with `{each.x}` set |
| `Return {ref}` | Ends the frame and sets its value. | — |
| `Fail with "reason"` | Fails the line. No retries, no hooks. | — |

**A jump never leaves the current call.** If a scenario reached through `Run` jumps to another scenario, the frame is still the same frame; when that scenario ends, control returns to the caller. This holds for every pass of an `Each` line.

When the entry frame ends, the run ends.

## 3. Executing one step line

This is the task kind (`Then`). The wait kind uses the same chart with `begin` and `check` jobs in place of `run`.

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

## 4. Deciding what is next

Exactly one module decides: `engine/decide.py`. It gets the line and its outcome and returns one action.

```mermaid
flowchart TB
    O{"Line outcome"} -- "ok" --> RT{"A route matches?<br/>top to bottom, first wins"}
    RT -- no --> NX["Next line"]
    RT -- yes --> BK{"Route jumps back<br/>and its cap is used up?"}
    BK -- no --> JP["Jump"]
    BK -- yes --> FL["Line failed, reason loop_cap"]
    O -- "failed" --> FL2["Failure"]
    FL --> FL2
    FL2 --> LH{"On fail go to under this line,<br/>or under a Run or Each line that called it?"}
    LH -- yes --> REC["Jump to it<br/>the run is not marked failed"]
    LH -- no --> INH{"Already inside the global handler?"}
    INH -- yes --> END(["End the run: failed"])
    INH -- no --> GH{"Background has On fail go to?"}
    GH -- no --> END
    GH -- yes --> HAND["Mark the run failed<br/>drop all frames<br/>run the handler scenario"]
    HAND --> END2(["then end the run: failed"])
```

The two handlers mean different things:

| Handler | Where | Meaning | Run status afterwards |
|---|---|---|---|
| **Local** | `On fail go to: S` under a line | Recovery. The author chose what happens when this line fails. | not affected; the run can still pass |
| **Global** | `On fail go to: S` in Background | Reporting. The run has failed; S runs once as the last thing. | always `failed` |

A failure in a called scenario that has no local handler on the failing line ends that frame and becomes the failure of the calling `Run` or `Each` line, which may have its own `On fail go to:`. This repeats outward, frame by frame; the global handler is asked last. Inside a pass of `Each` with `Keep going`, an unhandled failure ends only that pass.

A failure inside the global handler ends the run at once, so the handler cannot loop. A failure inside a local recovery scenario follows the same chart again. To fail the run on purpose from a recovery scenario, use `Fail with "reason"`.

The failing line is available to the handler as `{run.failure.step}`, `{run.failure.reason}` and `{run.failure.message}`. Reasons: `failed`, `error`, `timeout`, `crashed`, `vetoed`, `loop_cap`, `interrupted`, `fail_line`.

## 5. Run status

```mermaid
stateDiagram-v2
    [*] --> planning
    planning --> invalid: plan problem
    planning --> running: plan ok
    running --> skipped: When step did not match
    running --> paused: a Wait step is not done, mode exit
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
| failed | 1 |
| invalid | 2 |
| paused | 3 |
| the engine itself crashed | 4 |

## 6. Waiting

A `Wait` step has `begin()` (optional, runs once) and `check()` (polled).

- `Timeout` on a `Wait` line is the **total deadline**, not a per-attempt limit. The default in the `Wait` base class is 1 h.
- `poll` is the interval between checks (default 30 s). Each check is its own short job with `check_timeout` (default 60 s).
- A `Wait` step may declare only capabilities that are read-only or idempotent. The planner enforces it, so `begin` and `check` are always safe to repeat.
- Deadline passed: the line fails with reason `timeout`.

How the engine waits depends on `--wait`:

| Mode | Behaviour | Use |
|---|---|---|
| `block` (default) | The process stays, shows what it waits for and a countdown, polls. | laptop, short waits |
| `exit` | After a check that is not done, the engine writes the journal and exits with status 3. | CI |

V1 has no server, so nothing calls `resume` by itself. In CI a scheduled job runs `skein resume --paused`, which checks every paused run once: done, then continue; not done, then exit 3 again; deadline passed, then follow the failure path. The run store must survive between jobs (`[store] url` on a cache or a shared volume). Durable waits without this come with the server in phase 4.

## 7. Resume

`skein resume <run-id>` continues any run that is `paused` or was interrupted. The engine takes the run's lock (a second engine on the same run is refused), rebuilds the frame stack and the context from the journal and looks at the last record:

| Last record | Action |
|---|---|
| a commit, or `run.paused` | continue with the next line or the next check |
| `attempt.started` with no `attempt.finished` | in this order: (1) if `result.json` of that attempt exists, use it; (2) if the executor finds the job still running, wait for it; (3) if the step is **safe**, run the attempt again; (4) otherwise the line fails with reason `interrupted` and follows the failure path |
| a hook job that did not finish | the hook runs again |

So safe steps run at least once, steps that are not safe at most once, and a step is declared `interrupted` only when the engine cannot know whether it ran. `--rerun-interrupted` overrides case (4) when the operator knows the effect did not happen. Every other way a run can break is in [15](15-failure-modes.md).

## 8. Dry run

`skein run --dry-run` answers "which path would this take, and what would it touch?"

- Steps whose declared capabilities are all read-only (or that declare none) run normally.
- Every other step is not executed. Its result is code `0` with the step's declared `dry_outputs`.
- A step that has outputs but no `dry_outputs` cannot be dry-run. The planner reports all such steps and exits 2 before anything runs.
- `Wait` lines are treated as done at once.
- The run is recorded with `dry_run: true`, and the summary lists every skipped capability call.

## 9. The controller

```python
# engine/controller.py
def run(plan, state, rt):                    # state: new, or rebuilt by resume
    if state.is_new:
        if plan.start and not start_matches(plan.start, state, rt):
            return finish(state, "skipped")
        rt.emit("run.started")
        state.stack = [Frame(plan.entry, ctx=state.root)]

    while state.stack:
        frame = state.stack[-1]
        line = frame.next_line()
        if line is None:                     # the scenario ended
            frames.end(state)                # Return value to the caller, pop
            continue

        outcome = guarded(rt.kind(line).execute, line, frame, rt)   # retries and hooks inside; an exception becomes a failed line
        if outcome.paused:
            return finish(state, "paused")

        action = decide.next(line, outcome, frame, state)  # section 4, the only place
        frames.apply(action, state)          # next | jump | call | handler | end

    rt.wait_async_watchers()
    return finish(state, "failed" if state.failed else "passed")
```

`guarded` is the controller's own safety net: a kind must not raise, and if one does, the line fails with reason `error` instead of the engine dying. `kind.execute` covers section 3 and commits on success. `decide.next` covers section 4. Nothing else in the engine reads routes or handlers.
