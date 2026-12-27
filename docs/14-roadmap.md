# 14 · Roadmap

## Phases

```mermaid
flowchart LR
    P1["Phase 1<br/>Local proof of concept"] --> P2["Phase 2<br/>Real drivers"]
    P2 --> P3["Phase 3<br/>Docker executor"]
    P3 --> P4["Phase 4<br/>Server and Temporal"]
    P4 --> P5["Phase 5<br/>Argo and Airflow"]
```

| Phase | Delivers | Done when | Status |
|---|---|---|---|
| **1 · Local proof of concept** | The core, the five kinds, the `local` and `inline` executors, the journal and resume, `skein.testing`, the CLI and the Python API, the sample package on fakes. | Every row of the [test matrix](12-testing.md#the-test-matrix) passes. | Done (version 0.1.0) |
| **2 · Real drivers** | `git`, GitLab and model driver packages (contract, implementation, fixtures). A first step package for review and evaluation. Memory and traces as drivers. The GitLab CI/CD component. | The route-new-merge-requests flow runs on a real repository in CI. | In work: driver and step packages are in their own repositories |
| **3 · Docker executor** | The `docker` executor type: one container per job, settings from tags, a bind-mounted store. Closes the "step code can open sockets" gap. | The smoke tests pass on the Docker executor. | Done, in [skein-platform](https://github.com/iRavenIO/skein-platform) |
| **4 · Server and Temporal** | An object store with `sync` access and project snapshots; run inputs from events; waits that survive without a scheduled resume; the `temporal` executor type. | A wait of several days survives a restart of every component. | In part: the store and the snapshots since version 0.8.0; no server and no Temporal |
| **5 · Argo and Airflow** | Their executor types; compiling a `Plan`, or the part placed on one instance, to a native workflow. | The same flow runs unchanged on each. | Not started |

Phase 1 is done: every row of the test matrix has a passing test (`tests/test_matrix_complete.py` checks that each row has one).

Nothing in a later phase changes the flow language or the step contract.

## Phase 2, first part: version 0.2.0

Status: done, in core 0.2.0 (settings and services).

| Repository | Delivers | Plan |
|---|---|---|
| `skein` (this one) | First version 0.1.2: `Each` over large sources ([19](19-large-sources.md)). Then version 0.2.0: driver settings, core services (config, log, metrics), the run log, `skein config`, interface 0 ([17](17-settings-and-services.md), [18](18-interface-and-packages.md)). |
| [`skein-drivers`](https://github.com/iRavenIO/skein-drivers) | `skein-drivers-files` (CSV, TSV, JSON, JSONL, YAML, text; streamed reading, atomic writing) and `skein-drivers-model` (the `Model` contract, OpenAI, then Anthropic). | its `docs/` |
| [`skein-steps`](https://github.com/iRavenIO/skein-steps) | `skein-steps-data` and `skein-steps-ai`, and an example project that triages a CSV of tickets with a model. | its `docs/` |

S3 (an `S3Files` driver and the `sync` run store) is done.

Order: the core first, then the drivers, then the steps. The git, GitLab, memory and trace drivers of phase 2 come after.

## Version 0.4.0: no workaround twice

Status: done in the core. Every limit that two real projects met is fixed at its cause: jobs that cost the same in a long run, inputs anywhere, a cache that follows content and code, `pick`, named `RETURN`, `ALLOW`, driver calls and tokens in `skein show`, declared schemas, typed project settings, and the `.skein` extension.

## Version 0.5.0: parallel scenarios

Status: done in the core. Passes of an outline (`IN PARALLEL {n}`) and whole scenarios (`IN PARALLEL`, `AFTER`) run at the same time, with limits per run and per driver binding, and resume, the run controls and `skein show` know the branches ([20](20-language.md#parallel-scenarios), [03](03-execution.md#branches)).

## Version 0.6.0: a flow is called a flow

Status: done in the core. A `.skein` file starts with `FLOW:` and lives in `flows/`; `skein migrate flow` changes an older project.

## Version 0.7.0: once, needs, requires

Status: done in the core. `ONCE` does a thing once over all runs, `NEEDS` gives a scenario inputs, `WITH [binding]` and `REQUIRES [tag]` replace the older forms ([20](20-language.md#from-06-to-07)).

## Version 0.8.0: stores and executors elsewhere

Status: done in the core. A run can live in a remote store, with its journal and the lock of its engine; a worker needs nothing but that store; the project travels as an archive; each executor is asked for its secrets; contract suites test the packages ([16](16-placement.md#7-what-is-built)). The packages for S3 and Docker are in the platform repository; Kubernetes is postponed. Version 0.8.1 answers requests of the driver and step packages. Version 0.8.2 copies local inputs into the store, runs the engine as a job (`skein run --on`), resumes a run on another computer and shows the runs of all computers.

## Version 0.9.0: services, triggers, tracers, interface 1

Status: done in the core. A flow can ask for a service that runs beside it (`SERVE`, [17](17-settings-and-services.md#services-of-a-run)), say when it wants to start ([06](06-kinds.md#schedules)) and read the times of its last good run ([09](09-data-and-context.md#the-last-run)). A tracer gets the spans of every run ([17](17-settings-and-services.md#tracing)). Packages can bring trigger writers and tracers, and declare interface 1 ([18](18-interface-and-packages.md)). Versions 0.9.1 and 0.9.2 answer requests of the driver, platform and tools packages.

## Version 0.10.0: what is done instead

Status: done in the core. A line says what is done instead when it fails, with [`OTHERWISE`](20-language.md#otherwise-what-is-done-instead). It works under `GIVEN`, `WHEN`, `THEN`, `WAIT` and `RUN` lines and at the end of a scenario. With `ONCE` it can settle a [lost answer](20-language.md#a-lost-answer) without a person.

## Version 0.11.0: a run in parts

Status: in 0.11.0. A CI can run one flow in several jobs, one for each line of its root, with [`skein part`](21-run-controls.md#a-run-in-parts-skein-part). Writing the CI files (`skein ci init --level 2`) is in skein-tools from 0.7.0 on.

## Next

| Item | What |
|---|---|
| `rerun --from` inside a branch | today such a rerun starts from the `RUN` line |
| Parallel groups of lines | single lines at the same time, without a scenario for each |

## Build order of phase 1

Each milestone ends with something that runs.

```mermaid
flowchart TB
    M1["M1 · Model and language<br/>parse a flow, print the model"] --> M2["M2 · SDK, registry, planner<br/>skein plan and skein check work"]
    M2 --> M3["M3 · Worker and inline executor<br/>task kind, commits, run_flow"]
    M3 --> M4["M4 · Engine control flow<br/>routes, Go to, Run, Each, Return, loop caps"]
    M4 --> M5["M5 · Failure<br/>retries, hook jobs, local and global handlers"]
    M5 --> M6["M6 · Local executor and CLI<br/>subprocess, env isolation, masking, run folder"]
    M6 --> M7["M7 · When, Watch, Wait<br/>gates, metrics, block and exit modes"]
    M7 --> M8["M8 · Journal replay and resume<br/>dry run, catalog, lock file"]
```

| Milestone | Modules | Matrix rows it turns green |
|---|---|---|
| M1 | `model`, `language` | unit tests only |
| M2 | `sdk`, `env/config`, `kinds` (checks), `registry`, `planner`, plan and check in the CLI | 30–40, 48–50, 58 |
| M3 | `storage` (layout, journal), `worker`, `executors/inline`, `kinds/task`, `engine/controller`, `testing` | 11, 23, 43, 52 |
| M4 | `kinds/scenario`, `engine/frames`, `engine/decide` | 2–10 |
| M5 | `kinds/attempts`, failure half of `decide` | 13–15, 18–20, 22, 51, 57 |
| M6 | `executors/local`, `env` (resolve, masking), `storage/logs`, `cli` run | 16, 17, 41, 42, 44, 45, 59 |
| M7 | `kinds/start`, `kinds/watch`, `kinds/wait`, `engine/events`, pause | 1, 12, 21, 24–26, 53, 54 |
| M8 | `storage/journal` replay, `engine/resume`, dry run, `registry/catalog`, `planner/lock` | 27–29, 46, 47, 55, 56 |

After M4 the readiness-score flow already runs end to end on fakes; after M6 it runs from the real command line.

## Deliberately out of phase 1

- Running the passes of `Each` in parallel.
- Any real driver.
- A server, a queue, webhooks.
- Sandboxing step code.
- New kinds or executors from packages.
- Windows.
