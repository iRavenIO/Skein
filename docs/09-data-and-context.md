# 09 · Data and context

## The run context

```python
# model/context.py
@dataclass(frozen=True)
class RunContext:                    # data only, JSON
    run_id: str
    frame: str                       # "root", or "root/4.2": line 4, pass 2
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
| `Then` or `Wait` line | parameters are resolved from the current version; on success its outputs are committed |
| `Go to: S`, or a route | the same frame and context continue in S |
| `Run "S"` | S runs in a new frame on the **same** context; its commits stay |
| `Each x in {list} run "S"` | one frame per item, each on a **branch**: a copy with `each.x` set |
| `Return {ref}` | sets the value of the frame; nothing is committed in the frame |
| gate (`step.before`) | reads a snapshot; adds nothing |
| other watchers | read a snapshot; add nothing |

## Branches

```mermaid
flowchart LR
    C3["root, version 3"] --> B1["root/4.1<br/>each.check = lint"]
    C3 --> B2["root/4.2<br/>each.check = tests"]
    C3 --> B3["root/4.3<br/>each.check = docs"]
    B1 -- "Return 8" --> C4
    B2 -- "Return 5" --> C4
    B3 -- "Return 9" --> C4
    C4["root, version 4<br/>scores.results = 8, 5, 9<br/>scores.failed = 0"]
```

- A branch can read everything the caller had. It never writes into the caller or into another branch.
- The caller gets exactly one commit from the whole `Each` line: `results` (the returned values in item order) and `failed`. Metrics of all passes are added to the totals.
- Nested `Each` works the same way; an inner branch sees the outer `each` items too.
- Two branches never merge in any other way.

## Where a value comes from

```mermaid
flowchart TB
    L["Line: Then comment {classify.reason} on {input.mr_iid}"] --> P["Plan time<br/>keyword Then picks the task kind<br/>match the pattern<br/>record text: reference classify.reason<br/>record mr: reference input.mr_iid"]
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

## The journal

`journal.jsonl` is append-only and flushed to disk after every record. It is written ahead: an intention is journaled before the engine acts on it, and a result before the engine uses it. If a record cannot be written, the engine stops with exit status 4. It is the only thing resume reads (plus the `result.json` of an attempt whose finish was not journaled).

| Record | Written |
|---|---|
| `run.started` | once, with the plan hash and the run inputs |
| `line.started` | frame, line, execution number |
| `attempt.started` | before a job is submitted; with the `job_id`, and the executor's locator once known |
| `attempt.finished` | with the result |
| `hook.finished` | for `on_failure` and `cleanup` jobs |
| `commit` | frame, version, reference name, outputs, metrics, and whether the metrics still count to the totals |
| `jump`, `call`, `return` | every change of the frame stack |
| `wait.checked` | each poll, with the deadline |
| `run.paused`, `run.resumed` | around a wait in exit mode; `run.paused` is the last record of a paused run |
| `run.finished` | status and exit status |

Replaying the journal rebuilds every frame, every context version and every loop counter. `context/<frame>.json` holds the latest snapshot of each frame for people and tools; it is a convenience, not a source.

One engine at a time works on a run: the run folder has a lock file with the engine's process id; a lock whose process is gone is taken over.

Resume refuses to continue when the feature or the resolved steps changed since the run started (the plan hash differs), unless `--force` is given.
