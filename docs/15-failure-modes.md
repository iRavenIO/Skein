# 15 · Failure modes

What happens when each part breaks. The goal is not "the engine never dies"; it is: **a problem in a workflow fails a line, never the engine, and when the engine does die nothing is lost.**

## The four walls

```mermaid
flowchart TB
    W["A problem in a workflow"] --> A{"Visible in the feature,<br/>the steps or the config?"}
    A -- yes --> A1(["Plan problem: exit 2, nothing ran"])
    A -- no --> B{"Inside step or driver code?"}
    B -- yes --> B1["It happens in the worker, another process.<br/>The engine gets a Result: error, timeout or crashed."]
    B1 --> F["The line fails<br/>retry, hooks, handlers"]
    B -- no --> C{"Inside a kind?"}
    C -- yes --> C1["The controller catches it<br/>and turns it into a failed line, reason error"]
    C1 --> F
    C -- no --> D["Inside the engine itself"]
    D --> D1(["Exit 4. The journal is intact.<br/>skein resume continues."])
```

1. **The planner** rejects what can be known before running, including recursion: a scenario that can call itself through `RUN`, directly or through others, is a plan problem.
2. **The process boundary.** Step and driver code never runs in the engine's process (except with the `inline` executor, which is for tests).
3. **The controller's guard.** `Kind.execute` must not raise, and the controller does not rely on it: any exception from a kind becomes a failed line with reason `error` and the traceback in `skein.log`.
4. **The journal.** Write-ahead: the engine journals an intention before acting on it and a result before using it.

## What if …

### Steps and drivers

| What breaks | What the engine sees | What happens |
|---|---|---|
| The step raises | reason `error` | retried if the step is safe; then hooks, then handlers |
| A driver raises `DriverError` and the step does not catch it | reason `error` | the same |
| A driver raises `DriverError(..., retryable=False)` (a 404, a rejected request) | reason `error`, not retryable | no retry, even on a safe step; hooks, handlers |
| The step catches the driver error and returns `Result.fail` or a declared code | code 1, or the code | no retry by default; routes can act on a declared code |
| The step hangs | reason `timeout` after its timeout; the job is killed | retried if safe; `cleanup` still runs, as its own job |
| The worker process is killed (out of memory, `kill -9`) | reason `crashed` | retried if safe |
| A driver cannot be built (bad options) | reason `error` | not retryable |
| The step returns outputs of the wrong type, or an undeclared code | reason `error` | not retryable |
| The step's outputs are larger than `max_output_bytes` (default 1 MiB as JSON) | reason `error`, with the hint to return a `File` | not retryable |
| The worker has a different version of the step than the planner saw | reason `error`: "step contract differs" | not retryable; nothing of the step ran |

### Hooks and watchers

| What breaks | What happens |
|---|---|
| `on_failure` or `cleanup` fails, hangs or is killed | Logged and journaled. The line's result does not change. Hook timeout 60 s. |
| A **gate** says no | The line fails with reason `vetoed`. No hooks. |
| A gate fails, hangs or is killed | It is retried like any safe step. If it still has no answer: **the line is vetoed** (fail closed), with the gate's error in the message. |
| An **async watcher** fails, hangs, is killed, or its job cannot be built or submitted | Logged to `skein.log` and journaled as `watcher.failed` when it could not run. The run and the line that raised the event are not affected. A gate that cannot be built or submitted gives no answer: the line is vetoed. |
| An async watcher is still running at the end | The engine waits up to the watcher's timeout (default 60 s), then kills it and logs that. |

### The engine and its surroundings

| What breaks | What happens |
|---|---|
| A bug in a kind | Wall 3: the line fails with reason `error`. |
| A bug in the engine | Caught at the API boundary: exit 4, traceback in `skein.log`. Resume continues from the journal. |
| The engine is killed (`kill -9`, the machine restarts) | Nothing is written after the last journal record. `skein resume <run-id>` continues; see the order below. |
| `Ctrl-C` or `SIGTERM` | The engine cancels the running job, journals the interruption, exits 1. Resumable. |
| The journal cannot be written (disk full, permissions) | The engine stops at once with exit 4. It never runs a job it could not journal first. |
| Two engines on one run (a second `resume` while the first is alive) | Each run folder has a lock file with the engine's process id. The second engine refuses with exit 2. `skein resume` takes the lock before it reads `run.json` and the journal. A lock that nobody holds is taken over, whatever the file contains. |
| The engine dies while a job is running | The job may still be running, or may have finished. Resume looks before it decides; see below. |
| The feature or a step changed between pause and resume | The plan hash differs: resume refuses without `--force`. A run started on 0.2.0 cannot be resumed on 0.2.1: its plan hash no longer matches. |
| A pass of an outline fails | It is recorded (`pass`, `item`, `reason`, `message`, `step`) and the next pass runs, unless the outline says `STOP ON FAILURE`. When the last pass ends, one `WriteRejected` job writes `rejected.jsonl`; if that job fails, the `RUN` line fails with its failure. |
| A column the feature reads is not in the list file | The `IndexRows` job fails the `RUN` line before any pass, naming the column and the line that reads it. A CSV or TSV record over two lines fails the same way, naming its line. |
| A step's output breaks its rules | The line fails with reason `error`; nothing is committed; a safe step is retried. A parameter that breaks its rules fails with reason `failed`, before the step runs. |
| The engine dies while `skein rerun` copies the old run | The new run folder is incomplete and has no `run.json` yet: `skein runs`, `skein show last` and `skein rerun last` ignore it. The old run is not changed (it is only read, under its lock). A second `rerun` makes another new run. |
| The engine dies at a stop (`--to`, `--pause`) after `run.json` says `stopped` but before `run.paused` is journaled | The journal ends with the stopped line's commit, as for an interrupted run: `skein resume` finishes deciding that line and goes on. |
| A folder of the result cache is broken (not JSON, files missing, a half-written entry) | The entry is a miss: the step runs and the entry is written again. A cache that cannot be written never fails a line. Two jobs that write one key at once keep the first. `skein cache clear` removes the cache. |

## What resume does with an unfinished attempt

```mermaid
flowchart TB
    P["Journal ends with attempt.started<br/>and no attempt.finished"] --> R{"result.json exists<br/>for that attempt?"}
    R -- yes --> U["Use it: the job finished,<br/>only the journal record is missing"]
    R -- no --> X{"Executor finds the job<br/>still running?"}
    X -- yes --> Wt["Wait for it and use its result"]
    X -- no --> S{"Step is safe?"}
    S -- yes --> Re["Run the attempt again"]
    S -- no --> I["The line fails, reason interrupted<br/>failure path"]
```

This order means a step that is not safe is declared `interrupted` only when the engine truly cannot know whether it ran. `--rerun-interrupted` lets the operator decide to run it again.

## Not covered in V1

| Gap | Why it is acceptable now |
|---|---|
| The `inline` executor runs step code in the engine's process. | Tests only; it cannot be selected from `skein.toml` or the command line. |
| A step that fills the disk or the machine's memory. | No sandbox until the Docker executor. |
| Windows. | Process groups and signals are written for Linux and macOS. |
| Runs folders shared by several machines at once. | The lock file assumes one machine. The server in phase 4 replaces it. |
