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
4. Outputs are keyed by **reference name**, which is unique per flow, so two lines can never overwrite each other. A line that runs again in a loop replaces its own entry.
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

A `RUN` line produces `value` when the called scenario returns a value, and one output per name when its values have names. The planner treats it as available on every path if every exit is a `RETURN`, or on some paths if only some are. A `RETURN` in the entry scenario ends the run without committing the root frame's value.

**Keys.** The context stores a line's outputs under its key: the line's name for a line of the root scope (the root lines, or the first scenario), `<scenario>.<name>` (the scenario in snake_case) for any other line, for example `gather_evidence.passages`. The planner turns every reference into a reference to a key, so the engine looks up keys only; `ref_name` stays the written name and names step folders and events. `Run.outputs(key)` and the `reference` field of a journal `commit` record take the key. See [04](04-flow-language.md#names-and-references).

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

Each branch starts at version 1. Passes run one after another, in item order, unless the outline has `IN PARALLEL {n}` ([03](03-execution.md#branches)). A failed pass is recorded and the next pass runs, and `results` has `None` for it; with `STOP ON FAILURE` the first failed pass fails the line. A failed pass's message includes its 1-based pass number and 0-based item index. The commit of the `RUN` line carries `count=False`, because the run totals already counted its passes' committed metrics.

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

## File values

A file is stored as its path and the root the path belongs to, so that a run folder and a project can move:

| Value | The file is |
|---|---|
| `{"$file": "data/a.csv", "root": "project"}` | under the project root |
| `{"$file": "steps/0001-x/files/a.csv", "root": "run"}` | in the run folder: the output of a step |
| `{"$file": "/data/a.csv", "root": "abs"}` | anywhere else, by its absolute path |
| `{"$file": "inputs/<sha256>", "root": "store", "name": "a.csv"}` | in the root of the run store, beside the runs: an input that a worker elsewhere reads ([16](16-placement.md#input-files)). Only a job has it |
| `{"$file": "s3://bucket/a.csv", "root": "uri", "fingerprint": "…"}` | on remote storage ([19](19-large-sources.md#remote-storage-s3)) |

The value of a folder has the key `$folder` instead of `$file`. `source` of a `Rows` or `Chunk` value has the same three roots. A path given as text (in a flow, an input or a config value) may be absolute or relative to the project root. Skein only reads a file outside the project and the run; it never writes there. A path that is known before the run and names no readable file or folder is `P037`: nothing runs. The planner does not check a path inside the project that the flow writes itself, because an earlier line may make that file.

## Results of an earlier run

A run input may name what an earlier run returned:

```console
skein run flows/campaigns.skein --input data=dataset/
skein run flows/plan.skein --input campaigns=run://last/campaigns/index --input flags=run://last/campaigns/flags
```

The form is `run://<run>/<flow>/<name>`:

| Part | Value |
|---|---|
| `<run>` | a run id, or `last`: the newest run of that flow that passed (exit status 0 or 5) and was not a dry run |
| `<flow>` | the name of the flow file without its suffix, or its path in the flows folder when two files have the same name |
| `<name>` | a name of the first scenario's `RETURN`; `result` for one value without a name |

- Only returned values can be read: they are what a flow promises. The outputs of its lines are not reachable.
- A file or folder arrives as a path, so it is a `File` or `Folder` for the step that takes it. Anything else arrives as the value.
- It is resolved once, before the run. A wrong run, flow or name is `P037`, and the message lists the names the run has. `run.json` keeps the real run id under `inputs_resolved`, and `resume` and `rerun` read that run, never a newer one.
- The result cache follows the content: a new run that returned the same file keeps the cached results.
- A run reads the files where they are. Deleting the earlier run's folder makes them missing.

## The last run

A flow that runs again and again reads what is new since its last run:

```skein
FLOW: Watch the merge requests
  START every 5 minutes
  GIVEN the merge requests merged since {last.started}
```

| Reference | Value |
|---|---|
| `{last.started}` | when the newest run of this flow that passed started, ISO 8601 in UTC |
| `{last.finished}` | when it ended |
| `{last.run}` | its id |

- A run that passed has exit status 0 or 5. A dry run does not count.
- On the first run, `{last.started}` and `{last.finished}` are the start of this run minus the interval of its `START every {interval}` line, or minus 24 hours without one. `{last.run}` is empty.
- The values are read once, when the run starts, and are in its `run.started` record. A resume, and a rerun of this run, see the same values.
- Take `{last.started}` for a window: something that happened while the last run worked is then not lost, but it can be seen twice. [`ONCE`](20-language.md#once-do-a-thing-once-over-all-runs) keeps its effect from happening twice.
- `last` is a reserved word (`P011`). Any other fact is `D007`.

## Once records

A line with [`ONCE`](20-language.md#once-do-a-thing-once-over-all-runs) and a value has a record at `once/<hash>.json` in the root of the run store, beside the run folders. The hash is the SHA-256 of the key, written as a JSON list without spaces.

```json
{"key": ["shop", "Daily report", "posted", "2026-12-23"],
 "state": "done", "run": "20261223-070000-1a2b", "attempt": 1,
 "outputs": {"id": "m-17"}, "at": "2026-12-23T07:00:04+00:00",
 "job": "20261223-070000-1a2b/4/run/1"}
```

- The worker of the line writes it, never the engine. `started` is written before the step runs, in one operation that only one of several jobs can win; `done` replaces it.
- Files of the outputs are copied to `once/<hash>.files/` (in a remote store into a folder of the writer below it), and from there into the folder of each line that uses the record. So a record works after the run that made it was removed.
- The record of a [call of a scenario](20-language.md#once-do-a-thing-once-over-all-runs) has what the call returned as its `outputs`: `{"value": …}`, or the named values and then also `"named": true`. Jobs of the built-in step `RecordOnce` write it.
- `job` tells two passes of one run apart, which have the same `run` and `attempt`.
- A record belongs to the job that started it, and only that job changes it. Another job may change it when it says `lost`, which an `OTHERWISE` does, and only the version it has read. A job that finishes wins over a person who said meanwhile that it was done: its `done` with outputs takes the place of the `done` with `"skipped": true` of `skein once done`. A job that fails leaves a `done` with `"skipped": true` in place. In a remote store it also leaves a `started` with a `writer` that is not `lost`: another copy of the job has succeeded and uploads. A record that is `done` with outputs, or one of another run, is not written over (a `rerun` of a scenario may write over its `done`).
- In a folder a change is made behind a lock. A job that copied files writes nothing when the record changed during the copy, unless a person only said that it was done.
- In a remote store a change is made behind a claim, the object `once/<hash>.claims/<version>.<n>`, which is removed again. A claim is held for a few small requests only. One that is older than ten minutes is of a job that is gone: the next writer takes over, and removes the old claims of that version. The job of the record waits for a claim that another has, at most ten seconds. `skein once done` does not wait and reports nothing done. `skein once forget` waits, then removes the record in any case, and looks up to five times whether a job has written it again. A job that hangs for more than ten seconds while it holds the claim can still write after that. Such a record can name files that are gone: the next run then says that the outputs are gone, and names `skein once forget`.
- A job that has files in its outputs writes `started` with a `writer`, a name for this one upload, then uploads without a claim, then claims and reads again. It writes `done` only over that `started`, or over what a person made of it with `skein once done`. So of two copies of one job, for example a retry while the first attempt still uploads, only the later one writes. Who does not write deletes the files it uploaded itself.
- Each writer has its own folder below `once/<hash>.files/`; records of 0.9 and 0.10 have their files directly there and are read as before. A line that uses a record fetches only the files that the record names. The other files are removed by the next job that writes `done`, and by `skein once forget`. The files of a killed upload stay in the store until `skein once forget`: `skein once done` deletes none of them, except when the record is `lost`: then it deletes them.
- A store that is not `conditional` ignores the condition that a claim needs. There all of this holds only for writers that come one after the other.
- When the runs are in a folder, a record that says `started` also counts as lost when its run is over: the last record of its journal is `run.finished`, so no job of it works any more. A run that was stopped by Ctrl-C is not over, because `skein resume` can go on with it. In a remote store only the mark `lost` counts.
- When the record cannot be written after the step succeeded, the line succeeds, its log says so, and the record stays `started`: a later run stops there and does not repeat the work unseen.
- When the line fails, its record is removed. It stays `started` when the outcome is not known: the step is not safe, a call of the attempt was not `read_only`, and its last driver call failed with the kind `timeout` or `unavailable` and without `sent: false` in the data of the error. The line then fails with the reason `interrupted` ([20](20-language.md#a-lost-answer)). The record then says `"lost": true`. The record of a call of a scenario is always removed when the call fails.
- A record that stays because the answer was lost has also `"lost": true`. A job that was killed could not write that, and version 0.9 did not write it, so such a record says only `started`.
- After an [`OTHERWISE`](20-language.md#a-lost-answer) that settled the line, a job of `RecordOnce` writes `done` with the outputs of the step. A line that was skipped has no outputs and `"skipped": true`: a later run gives a skipped line.
- A record that cannot be read fails the line.
- With a remote store ([16](16-placement.md#3-the-run-store)) the records are only there, under the same names. A worker reads and writes them in the store with either access, so that all machines share them. The condition of the first write decides which of several jobs starts.

## Inputs stay unchanged

A run is only worth keeping when its inputs are still what it read. So the engine compares them when the run ends, whether it passed, failed or paused:

- An input here is each file, folder or URI that a line reads from `{input.…}` or `{config.…}`, and each path outside the project that the flow names. A path inside the project that the flow itself names may be written by a step.
- Files are compared by content; a file whose size and time are the same is not read again. A new time alone is no change. A URI is compared by the fingerprint its source plugin gives ([19](19-large-sources.md)).
- The start is kept in `inputs.json` in the run folder. `resume` compares with that start, not with its own.
- `[skein] input_changed` ([11](11-config-cli-api.md#skeintoml)) says what a change does. With `"fail"` the run ends as `failed`, reason `input_changed`, exit status 1, even if every line passed and also when it would have paused. With `"warn"` the run keeps its status and prints a warning. A run that failed for another reason keeps that reason and gets the warning.
- The message names each changed, added or removed file, and the first job that ended after the change. That job is a hint, not a proof. `run.json` lists them as `inputs_changed`.
- An input that cannot be read at the end gives a warning. A dry run compares nothing.

This finds a change; it does not prevent one ([10](10-security.md)).

## The journal

`journal.jsonl` is append-only and flushed to disk after every record. It is written ahead: an intention is journaled before the engine acts on it, and a result before the engine uses it. If a record cannot be written, the engine stops with exit status 4. The journal is the source for replay; resume also reads an unfinished attempt's `result.json` when present, `run.json` for `dry_run`, and the current project configuration.

Every record has `seq`, `ts`, `type` and `branch`: the branch of the run it belongs to ([03](03-execution.md#branches)), `root` for the main one. Skein 0.4.0 and older did not write `branch`; every record of such a run belongs to `root`. `job.json` and the records of `calls.jsonl` name the branch too.

Reading ignores an unterminated final record. Appending removes that partial tail before writing the next complete record. A corrupt complete record raises `JournalError`.

| Record | Written |
|---|---|
| `run.started` | once, with the plan hash and the run inputs; `last` when the flow reads `{last.…}` |
| `line.started` | frame, line, execution number; `failure` when a gate said no to a line with an `OTHERWISE` |
| `attempt.started` | before a job is submitted; with the `job_id`, and the executor's locator once known |
| `attempt.finished` | with the result; `cancelled` is true when Ctrl-C ended the attempt |
| `hook.finished` | for `on_failure` and `cleanup` jobs: job id, phase, `ok` (code 0), result; each hook also has `attempt.started` |
| `otherwise.started` | the step under `OTHERWISE` starts: `frame`, `line`, `execution` (of the line), `number` (the execution of the step), `level` (whose `OTHERWISE` it is: `line`, `run line` or `scenario`), `otherwise` (the line number of the `OTHERWISE`), `step`, `failure` (of the line) |
| `otherwise.finished` | it has ended, after the commit: the same fields, `status` (`passed`, `skipped`, `failed`), `reason` of a skip, `why` (its own failure), and at the level `scenario` its `metrics`. `number` is null when a gate said no |
| `commit` | `frame`, `version`, `reference`, `outputs`, `metrics`, `count` (false when totals already counted these metrics) |
| `jump`, `call`, `return` | frame changes; `jump` also carries loop counters and handler failure; a failed `return` carries its failure; one that the `OTHERWISE` of the scenario gave has `settled: true`; `jump` and `call` carry what a call gives to a scenario with `NEEDS` (`given`; once per `RUN` line of an outline); the first `call` of an outline's `RUN` line carries its source (`source`, `count`, and `batch`, or `chunk`, `size`, `mtime_ns`, `snapshot`, `path`, `root`, and `sample` when sampled), each `call` of a pass its `item` (the pass) and `at` (the index in the source); a failed `return` of a pass carries its `rejected` record |
| `branch.started`, `branch.finished` | a parallel scenario starts on a branch (`frame`, `line`, `scenario`, `caller`: the branch that started it), and ends (`status`, `outputs`, `metrics`, `failure`) |
| `join` | the outputs of the scenarios that `AFTER` names are given to `frame`: `line`, `outputs` by reference name, `reported` (the failed branches) |
| `watcher.failed` | a watcher whose job could not be built or submitted: `watcher`, `event`, `reason`, `message` |
| `service.started` | before the job of a service is submitted, and again with the locator: `service`, `job_id`, `job`, `executor`, `port`, `restarts` ([17](17-settings-and-services.md#services-of-a-run)) |
| `service.ended` | that job ended or was stopped: `service`, `job_id`, `why` |
| `wait.checked` | when a `WAIT` line starts (before `begin`), after `begin`, and after every check: `execution` and `state` (`deadline`, `checks`, `failures`, `next_check`, `begun`) |
| `run.paused`, `run.resumed` | around a wait in exit mode; `run.paused` is the last record of a paused run |
| `run.finished` | status, exit status, failure (or null), the run's metrics, its path and the skip reason; absent for paused or interrupted runs. It is written before the final `run.json`; if the engine stops between the two, `skein resume` completes `run.json` from this record |

Replaying the journal rebuilds every frame, every context version and every loop counter. `context/<frame>.json` holds the latest snapshot of each frame, with `/` in the frame id replaced by `.` (for example `context/root.4.2.json`). It is a convenience, not a source. The controller writes `context/root.json` at the end of every run that is not paused.

The controller writes `run.json` with status `running` after `run.started`. A paused run ends with `run.paused`, after async watchers finish, and has `waiting` in `run.json` (`line`, `step`, `text`, `deadline`, `next_check`). Watcher jobs are not replayed as unfinished work. A dry-run line that does not execute writes only `attempt.finished`, with `skipped: "dry-run"` and capability names, not `attempt.started`.

One engine at a time works on a run: the run folder has `lock` with the engine's process id. The POSIX advisory lock (`flock`) alone decides: if it can be taken, the lock is taken over whatever the file holds (empty, garbage, or the id of a process that is not an engine), and the file is rewritten with the new process id. If it cannot be taken, the file's process id is only used in the message when it is a valid number.

Resume refuses to continue when the flow or the resolved steps changed since the run started (the plan hash differs), unless `--force` is given.

Resume gets inputs from `run.started` and reads config again from `skein.toml`. It continues an undecided line with the same execution number and no new `line.started`. Finished jobs return their journaled results; events and retry delays are not repeated, and an existing commit is not written again. A journaled `return` lets resume decide its caller's line. An unfinished unsafe attempt gets code 1, reason `interrupted`, not retryable, then runs failure hooks. An interrupted `START` can resume only if it committed; otherwise start a new run. Unknown, finished or locked runs return status `invalid`, exit status 2.

### The journal in a remote store

With a store that is no folder ([16](16-placement.md#3-the-run-store)), `journal.jsonl` stays in the local folder and its records also go to the store, in segments: `<run id>/journal/00000001.jsonl`, `00000002.jsonl` and so on, without gaps. A segment holds the records since the one before, as they are in `journal.jsonl`, and is written once. All segments in their order are the journal.

The rule of writing ahead holds for the store too. The engine puts the waiting records before it starts or cancels a job, before it writes a context snapshot or `run.json`, before it sleeps, when the run ends, and at the end of each turn of its loop. So the records of many lines that need no job go in one request.

A segment is put on the condition that there is none with its number. If there is one, another engine went on with the run: this engine stops with exit status 4, says so, and writes no more to the store. A store that cannot be reached stops the engine with exit status 4 too, and `skein resume` first puts the records that are only local. If the store has records that the local folder does not have, `skein resume` refuses with `R006`.

One engine at a time works on a run there as well. Beside the file `lock` of the local folder, the engine holds the object `<run id>/engine.lock`: `{"engine": "<id>", "renewed": "<UTC time>"}`, with a new id for each start of an engine. It renews the object every 10 seconds; no wait of the engine is longer than 5 seconds, so it is never late. When the engine ends it removes the object.

| What a second engine finds | What it does |
|---|---|
| a lock renewed less than 60 seconds ago | refuses: `R002`, with the id of the other engine and the age of the lock |
| an older lock, or an object that is no lock | takes it over: deletes it and puts its own, on the condition that there is none. When another engine was faster, `R002` |

An engine that finds the lock of another one when it renews its own, for example after its machine slept, stops as after a refused segment. The clocks of the machines must agree to within a few seconds. A store whose `put` has no conditions cannot give this guarantee: the engine reads its lock back after one second, and `skein run` prints a warning.
