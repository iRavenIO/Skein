# 02 · Architecture

Skein is one Python package, `src/skein`. Steps and drivers for real systems live in separate packages and are found through entry points.

## What goes in, what comes out

```mermaid
flowchart LR
    subgraph IN["Inputs"]
        F["flows/*.skein"]
        C["skein.toml, .env"]
        LS["steps/, drivers/ in the project"]
        PK["installed step and driver packages"]
        RI["run inputs: --input, mapped CI variables"]
    end
    subgraph CORE["src/skein"]
        LANG["language"]
        REG["registry"]
        PLAN["planner"]
        ENG["engine"]
        KIND["kinds"]
        EXE["executors"]
        WRK["worker"]
    end
    subgraph OUT["Callers and results"]
        CLI["CLI"]
        API["Python API"]
        RUNS[".runs/RUN-ID/"]
    end
    F --> LANG --> PLAN
    C --> PLAN
    LS --> REG
    PK --> REG
    REG --> PLAN
    RI --> PLAN
    PLAN --> ENG --> KIND --> EXE --> WRK
    ENG --> RUNS
    WRK --> RUNS
    CLI --> API --> PLAN
    API --> ENG
```

## Modules

| Module | Owns | Must not |
|---|---|---|
| `model/` | Data classes: `Feature` (a flow), `Scenario`, `Per`, `Line`, `Route`, `Condition`, `StepDef`, `DriverDef`, `Plan`, `BoundLine`, `Result`, `Outcome`, `WaitState`, `StepJob`, `Event`, `Problem`. Bindings (`Reference`, `Literal`, `Template`, `Table`) live in `binding.py` and are re-exported by `plan.py`. Protocols: `Kind`, `Executor`, `Runtime`. | do I/O; import anything else from skein |
| `look/` | The look of what a command writes: colour, the word of a state, tables, failures in three lines, the view of a run ([11](11-config-cli-api.md#the-look-of-the-output)). The only place with an escape code. | read or write a run |
| `language/` | Text to model: lexer, parser, syntax errors with line numbers. The keyword table is passed in. | know about steps or kinds |
| `env/` | Load `skein.toml`; resolve environment (shell > `--env` file > `[env]`); resolve the settings of drivers and services (YAML file, environment, default; [17](17-settings-and-services.md)); the secret set; masking. | read flows |
| `storage/` | The run store interface and the directory store; the run-folder layout, the journal, context snapshots, the lock, logs, the run log (`runlog.py`). | decide anything |
| `sdk/` | What authors import: `Start`, `Given`, `When`, `Then`, `Wait`, `Watch`, their decorators, the validation rules in `rules.py`, `Retry` and `File` in `step.py`; `Result` in `result.py`; `Driver` and `capability` in `driver.py`; `fake()` in `fakes.py`. Shared helpers: `loading.py`, `contract.py`, `patterns.py`, `routes.py`. | contain real steps or drivers |
| `registry/` | Find and load step, driver, kind and executor definitions; precedence; the catalog; compare a package's `SKEIN_INTERFACE` with the core's (`R008`); load a package from its folder for lint and docs. | run a step; import `kinds` or `executors` statically |
| `kinds/` | `base.py`, one file per kind, the shared attempt loop. | know executor details; import `engine` |
| `executors/` | `base.py`, `local.py`, `inline.py`. Later: `docker.py`, `temporal.py`, `argo.py`, `airflow.py`. | contain flow logic |
| `planner/` | Model + registry to `Plan`: match, bind, data-flow, loops, drivers, env, tags. | run a step |
| `engine/` | `controller.py`, `frames.py`, `decide.py`, `events.py`, `runtime.py`, `resume.py`, `each.py` (the sources of a `PER` line). | run step code; read or write data (every file a flow reads is made by a job); import `planner` |
| `worker/` | Run one step job anywhere; `StepLog` and `step.jsonl`; read the row of a `$row` value; check validation rules; the result cache (`cache.py`). | import `engine` or `planner` |
| `rows/` | Read list files: `index` (one read: a copy and an offsets file) and `read` (rows by seeking). Above `sdk/`. | import `worker`, `engine` or `registry` |
| `builtin/` | The steps the core runs as jobs: `IndexRows`, `WriteRejected` and `RecordOnce` ([20](20-language.md)), and `ArchiveProject` ([16](16-placement.md#project-code)). Beside `worker/`. | be matched by a flow line |
| `services/` | The settings of the core services: `LogSettings` ([17](17-settings-and-services.md)). Beside `worker/`. | import `worker` or `engine` |
| `testing/` | `run_flow`, `plan_flow`, `driver_for_test`, the contract suite, the pytest plugin; re-exports `fake()`. | contain fakes of specific systems |
| `lint/` | `skein lint`: the rules `L001` to `L028` for step and driver packages ([18](18-interface-and-packages.md)). | be imported by anything but `cli/` |
| `wiki/` | `skein docs`: the wiki pages of a package. | be imported by anything but `cli/` |
| `api/` | `Skein`: `run`, `step`, `plan`, `check`, `resume`, `catalog`; the class is put together from `project.py`, `planning.py`, `running.py` and `resuming.py`; `results.py` holds what it answers, `controls.py` the run controls (`rerun`, `show`). | parse arguments |
| `cli/` | Parse arguments, call the API, map run status to exit status; `controls.py` holds the `--pause` prompt and the commands `resume`, `rerun`, `show`. | contain logic |

`model/serialize.py` supplies `to_json` and `from_json`. It stores durations as seconds and datetimes as ISO text. A `type` key distinguishes values declared as a union of two or more data classes, such as control lines or bindings.

## The import rule

Static imports point down only. Modules on the same layer do not import each other.

```mermaid
flowchart TB
    L10["10 · cli/"]
    L9["9 · lint/, wiki/"]
    L8["8 · testing/"]
    L7["7 · api/"]
    L6["6 · planner/, engine/"]
    L5["5 · registry/"]
    L4["4 · kinds/, executors/"]
    L3["3 · worker/, services/, builtin/"]
    L25["2½ · rows/"]
    L2["2 · sdk/"]
    L1["1 · language/, env/, storage/"]
    L05["½ · look/"]
    L0["0 · model/"]
    L10 --> L9 --> L8 --> L7 --> L6 --> L5 --> L4 --> L3 --> L25 --> L2 --> L1 --> L05 --> L0
```

Four places look like they break the rule and do not:

1. **The planner calls `Kind.check`, and the engine calls `Kind.execute`.** Both receive kind objects from the registry and see them only through the `Kind` protocol in `model/`. Neither imports `kinds/`.
2. **The registry loads kinds and executors.** It loads them by entry point (`skein.kinds`, `skein.executors`), the same way it loads steps. The core registers its own five kinds and three executors through those groups in its own `pyproject.toml`. There is no static import.
3. **The parser needs the keywords, and each keyword belongs to a kind.** `Registry.keyword_table()` collects `Kind.keywords`; the planner passes it to `language.parser.parse(text, keywords, path)`.
4. **A kind needs to run a step job.** It gets a `Runtime` object (protocol in `model/`, implemented in `engine/runtime.py`) with `definition`, `begin_line`, `build_job`, `run_job`, `commit`, `emit`, `resolve` and `pause`. Waits use `now`, `wait_checked` and `resumed_wait`; hooks use `log`. The kind never imports an executor or the engine. `Kind.execute` receives a `BoundLine`; `Kind.check` receives the parsed `Line`.

`worker/` sits low because it is a second entry point: it imports `rows`, `sdk`, `env`, `storage`, `model` and loads the step by its id. It never imports the planner, the engine, the kinds or the registry, so a worker image stays small. The `inline` executor imports the worker to call it in-process; the `local` executor starts it as a subprocess.

The rule is enforced in CI with an import-linter contract. A second contract keeps the data out of the engine: `engine/`, `kinds/`, `planner/` and `api/` never import `skein.rows` directly; only the worker and the built-in steps read rows. A function lives in the lowest layer that has all the data it needs. Tests mirror the tree: `tests/unit/<module>/`.

## Who talks to whom at run time

```mermaid
sequenceDiagram
    participant CLI
    participant API
    participant Planner
    participant Engine
    participant Kind
    participant Executor
    participant Worker
    participant Storage

    CLI->>API: run(flow, inputs)
    API->>Planner: plan(flow, registry, inputs, env)
    Planner-->>API: Plan, or problems
    API->>Engine: run(plan)
    Engine->>Storage: journal run.started
    loop every line
        Engine->>Kind: execute(line, frame, runtime)
        Kind->>Engine: runtime.run_job(job)
        Engine->>Storage: journal attempt.started
        Engine->>Executor: submit(job), wait(handle)
        Executor->>Worker: python -m skein.worker JOB-ID --project DIR --store URL --job PATH
        Worker-->>Executor: result.json
        Executor-->>Engine: Result
        Engine->>Storage: journal attempt.finished
        Kind-->>Engine: Outcome
        Engine->>Storage: commit context, journal
    end
    Engine-->>API: run status
    API-->>CLI: Run
```

## One rule that shapes everything

In V1 **the Skein engine always drives the run**. An executor only runs step jobs. Later phases may hand the driving to Temporal, Argo or Airflow, but only by compiling the same `Plan`; the flow language and the step contract do not change.
