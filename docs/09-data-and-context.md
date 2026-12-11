# 09 · Data and context

## The run context

```python
# model/context.py
@dataclass(frozen=True)
class RunContext:                    # data only, JSON
    run_id: str
    frame: str                       # "root", or "root/4.2": plan line position 4, pass 2
    version: int                     # +1 with every commit in this frame
    inputs: dict                     # --input values and mapped CI variables
    config: dict                     # [config] from skein.toml
    outputs: dict[str, dict]         # reference name -> its latest outputs
    metrics: dict[str, float]        # totals of what steps reported
    path: list[str]                  # scenarios visited so far
    each: dict                       # loop items visible in this frame
    failure: dict | None             # step, reason, message of the handled failure
```

Rules:

1. The engine builds version 1 of the root context when the run starts.
2. **A step never sees or changes the context.** It gets its parameters and returns a `Result`. The engine commits: `context(n+1) = context(n) + that line's outputs and metrics`.
3. Nothing is committed for a failed line.
4. Outputs are keyed by **reference name**, which is unique per feature, so two lines can never overwrite each other. A line that runs again in a loop replaces its own entry.
5. Files stay on disk; the context holds their paths.
6. Secrets are never in the context. The worker masks secret values in outputs before the engine sees them ([10](10-security.md)).
7. Watchers get a frozen snapshot of the version current when they start. What they return is logged and never committed.

## What each line does to the context

| Line | Context |
|---|---|
| `GIVEN`, `WHEN`, `THEN` or `WAIT` line | parameters are resolved from the current version; on success its outputs are committed under the line's **key** |
| `GO to [S]`, or a route | the same frame and context continue in S |
| `RUN [S]` | S runs in a new frame with the caller's frame id and context; its context is handed back when it ends |
| `RUN [S]`, S an outline | one frame per item, each on a **branch**: a copy with the loop variable (`each.x` in the context) set |
| `RETURN {ref}` | sets the value of the frame; nothing is committed in the frame |
| gate (`step.before`) | reads a snapshot; adds nothing |
| other watchers | read a snapshot; add nothing |

A `RUN` line produces `value` when the called scenario returns a value. The planner treats it as available on every path if every exit is a `RETURN`, or on some paths if only some are. A `RETURN` in the entry scenario ends the run without committing the root frame's value.

**Keys.** The context stores a line's outputs under its key: the line's name for a line of the root scope (the root lines, or the first scenario), `<scenario>.<name>` (the scenario in snake_case) for any other line, for example `gather_evidence.passages`. The planner turns every reference into a reference to a key, so the engine looks up keys only; `ref_name` stays the written name and names step folders and events. `Run.outputs(key)` and the `reference` field of a journal `commit` record take the key. See [04](04-feature-language.md#names-and-references).

## Branches

```mermaid
flowchart LR
    C3["root, version 3"] --> B1["root/4.1<br/>check = lint"]
    C3 --> B2["root/4.2<br/>check = tests"]
    C3 --> B3["root/4.3<br/>check = docs"]
    B1 -- "RETURN 8" --> C4
    B2 -- "RETURN 5" --> C4
    B3 -- "RETURN 9" --> C4
    C4["root, version 4<br/>scores.results = 8, 5, 9<br/>scores.failed = 0"]
```

- A branch can read everything the caller had. It never writes into the caller or into another branch.
- The caller gets exactly one commit from the whole `RUN` line of an outline: `results` (the returned values in item order), `failed`, `rejected` (a `File` written by a job when a pass failed, else `None`) and, when the run indexed a list file, `rows`. Metrics of all passes are added to the totals.
- Nested outlines work the same way; an inner branch sees the outer loop variables too.
- Two branches never merge in any other way.

Over a `Rows` value or a `File` ([19](19-large-sources.md)), the loop variable holds a `Slice` or a `Chunk` and the engine keeps only the source, not a list of items. `Rows`, `Slice` and `Chunk` are stored in the context as JSON objects with a `"$type"` key; a path in them is kept as `source` with `root` (`run` or `project`) beside it, as a `File` is `{"$file": path, "root": …}`, and `{ref.rows.count}` reads a field. `results` is capped at `max_output_bytes`.

Each branch starts at version 1. V1 runs passes one after another, in item order. A failed pass is recorded and the next pass runs, and `results` has `None` for it; with `STOP ON FAILURE` the first failed pass fails the line. A failed pass's message includes its 1-based pass number and 0-based item index. The commit of the `RUN` line carries `count=False`, because the run totals already counted its passes' committed metrics.

## Where a value comes from

```mermaid
flowchart TB
    L["Line: THEN comment {classify.reason} on {input.mr_iid}"] --> P["Plan time<br/>keyword THEN picks the task kind<br/>match the pattern<br/>record text: reference classify.reason<br/>record mr: reference input.mr_iid"]
    P --> Q["Data-flow check<br/>classify runs on every path to this line"]
    Q --> R["Run time<br/>resolve both references in the frame's context"]
    R --> T["Convert to the parameter types<br/>text: str, mr: int"]
    T --> J["StepJob.params"]
```

The data-flow check uses the scenario graph, which is fixed at plan time:

| Producer runs on | Result |
|---|---|
| every path to the line | accepted |
| some paths | plan problem, unless the reference ends in `?` |
| no path | plan problem |

In a global handler, optional references skip the path check but still check the output name. A loop variable is visible in the outline and in every scenario a pass reaches, never in the global handler (`D006`). `run` references may read `id`, `failure.step`, `failure.reason` and `failure.message`. The failing step remains the line that failed first as failure moves outward through `RUN`.

## The journal

`journal.jsonl` is append-only and flushed to disk after every record. It is written ahead: an intention is journaled before the engine acts on it, and a result before the engine uses it. If a record cannot be written, the engine stops with exit status 4. The journal is the source for replay; resume also reads an unfinished attempt's `result.json` when present, `run.json` for `dry_run`, and the current project configuration.

Reading ignores an unterminated final record. Appending removes that partial tail before writing the next complete record. A corrupt complete record raises `JournalError`.

| Record | Written |
|---|---|
| `run.started` | once, with the plan hash and the run inputs |
| `line.started` | frame, line, execution number |
| `attempt.started` | before a job is submitted; with the `job_id`, and the executor's locator once known |
| `attempt.finished` | with the result |
| `hook.finished` | for `on_failure` and `cleanup` jobs: job id, phase, `ok` (code 0), result; each hook also has `attempt.started` |
| `commit` | `frame`, `version`, `reference`, `outputs`, `metrics`, `count` (false when totals already counted these metrics) |
| `jump`, `call`, `return` | frame changes; `jump` also carries loop counters and handler failure; a failed `return` carries its failure; the first `call` of an outline's `RUN` line carries its source (`source`, `count`, and `batch`, or `chunk`, `size`, `mtime_ns`, `snapshot`, `path`, `root`, and `sample` when sampled), each `call` of a pass its `item` (the pass) and `at` (the index in the source); a failed `return` of a pass carries its `rejected` record |
| `watcher.failed` | a watcher whose job could not be built or submitted: `watcher`, `event`, `reason`, `message` |
| `wait.checked` | when a `WAIT` line starts (before `begin`), after `begin`, and after every check: `execution` and `state` (`deadline`, `checks`, `failures`, `next_check`, `begun`) |
| `run.paused`, `run.resumed` | around a wait in exit mode; `run.paused` is the last record of a paused run |
| `run.finished` | status, exit status, failure (or null), the run's metrics, its path and the skip reason; absent for paused or interrupted runs. It is written before the final `run.json`; if the engine stops between the two, `skein resume` completes `run.json` from this record |

Replaying the journal rebuilds every frame, every context version and every loop counter. `context/<frame>.json` holds the latest snapshot of each frame, with `/` in the frame id replaced by `.` (for example `context/root.4.2.json`). It is a convenience, not a source. The controller writes `context/root.json` at the end of every run that is not paused.

The controller writes `run.json` with status `running` after `run.started`. A paused run ends with `run.paused`, after async watchers finish, and has `waiting` in `run.json` (`line`, `step`, `text`, `deadline`, `next_check`). Watcher jobs are not replayed as unfinished work. A dry-run line that does not execute writes only `attempt.finished`, with `skipped: "dry-run"` and capability names, not `attempt.started`.

One engine at a time works on a run: the run folder has `lock` with the engine's process id. The POSIX advisory lock (`flock`) alone decides: if it can be taken, the lock is taken over whatever the file holds (empty, garbage, or the id of a process that is not an engine), and the file is rewritten with the new process id. If it cannot be taken, the file's process id is only used in the message when it is a valid number.

Resume refuses to continue when the feature or the resolved steps changed since the run started (the plan hash differs), unless `--force` is given.

Resume gets inputs from `run.started` and reads config again from `skein.toml`. It continues an undecided line with the same execution number and no new `line.started`. Finished jobs return their journaled results; events and retry delays are not repeated, and an existing commit is not written again. A journaled `return` lets resume decide its caller's line. An unfinished unsafe attempt gets code 1, reason `interrupted`, not retryable, then runs failure hooks. An interrupted `START` can resume only if it committed; otherwise start a new run. Unknown, finished or locked runs return status `invalid`, exit status 2.
