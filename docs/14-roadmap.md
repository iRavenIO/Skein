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
| **2 · Real drivers** | `git`, GitLab and model driver packages (contract, implementation, fixtures). A first step package for review and evaluation. Memory and traces as drivers. The GitLab CI/CD component. | The route-new-merge-requests feature runs on a real repository in CI. | Not started |
| **3 · Docker executor** | The `docker` executor type: one container per job, settings from tags, a bind-mounted store. Closes the "step code can open sockets" gap. | The smoke tests pass on the Docker executor. | Not started |
| **4 · Server and Temporal** | An object store with `sync` access and project snapshots; run inputs from events; waits that survive without a scheduled resume; the `temporal` executor type. | A wait of several days survives a restart of every component. | Not started |
| **5 · Argo and Airflow** | Their executor types; compiling a `Plan`, or the part placed on one instance, to a native workflow. | The same feature runs unchanged on each. | Not started |

Phase 1 is done: every row of the test matrix has a passing test (`tests/test_matrix_complete.py` checks that each row has one).

Nothing in a later phase changes the feature language or the step contract.

## Phase 2, first part: version 0.2.0

Status: In progress: core 0.2.0 (settings and services), drivers and steps in their own repositories.

| Repository | Delivers | Plan |
|---|---|---|
| `skein` (this one) | First version 0.1.2: `Each` over large sources ([19](19-large-sources.md), [tasks/11-v0.1.2.md](../tasks/11-v0.1.2.md)). Then version 0.2.0: driver settings, core services (config, log, metrics), the run log, `skein config`, interface 0 ([17](17-settings-and-services.md), [18](18-interface-and-packages.md), [tasks/12-v0.2.0.md](../tasks/12-v0.2.0.md)). |
| [`skein-drivers`](https://github.com/iRavenIO/skein-drivers) | `skein-drivers-files` (CSV, TSV, JSON, JSONL, YAML, text; streamed reading, atomic writing) and `skein-drivers-model` (the `Model` contract, OpenAI, then Anthropic). | its `tasks/` |
| [`skein-steps`](https://github.com/iRavenIO/skein-steps) | `skein-steps-data` and `skein-steps-ai`, and an example project that triages a CSV of tickets with a model. | its `tasks/` |

S3 (an `S3Files` driver and the `sync` run store) comes after these.

Order: the core first, then the drivers, then the steps. The git, GitLab, memory and trace drivers of phase 2 come after.

## Build order of phase 1

Each milestone ends with something that runs.

```mermaid
flowchart TB
    M1["M1 · Model and language<br/>parse a feature, print the model"] --> M2["M2 · SDK, registry, planner<br/>skein plan and skein check work"]
    M2 --> M3["M3 · Worker and inline executor<br/>task kind, commits, run_feature"]
    M3 --> M4["M4 · Engine control flow<br/>routes, Go to, Run, Each, Return, loop caps"]
    M4 --> M5["M5 · Failure<br/>retries, hook jobs, local and global handlers"]
    M5 --> M6["M6 · Local executor and CLI<br/>subprocess, env isolation, masking, run folder"]
    M6 --> M7["M7 · When, Watch, Wait<br/>gates, metrics, block and exit modes"]
    M7 --> M8["M8 · Journal replay and resume<br/>dry run, catalog, lock file"]
```

| Milestone | Modules | Matrix rows it turns green |
|---|---|---|
| M1 | `model`, `language` | — (unit tests) |
| M2 | `sdk`, `env/config`, `kinds` (checks), `registry`, `planner`, plan and check in the CLI | 30–40, 48–50, 58 |
| M3 | `storage` (layout, journal), `worker`, `executors/inline`, `kinds/task`, `engine/controller`, `testing` | 11, 23, 43, 52 |
| M4 | `kinds/scenario`, `engine/frames`, `engine/decide` | 2–10 |
| M5 | `kinds/attempts`, failure half of `decide` | 13–15, 18–20, 22, 51, 57 |
| M6 | `executors/local`, `env` (resolve, masking), `storage/logs`, `cli` run | 16, 17, 41, 42, 44, 45, 59 |
| M7 | `kinds/start`, `kinds/watch`, `kinds/wait`, `engine/events`, pause | 1, 12, 21, 24–26, 53, 54 |
| M8 | `storage/journal` replay, `engine/resume`, dry run, `registry/catalog`, `planner/lock` | 27–29, 46, 47, 55, 56 |

The step-by-step build plan for these milestones is in [`tasks/`](../tasks/README.md): one stage file per milestone, plus setup and finish.

After M4 the readiness-score feature already runs end to end on fakes; after M6 it runs from the real command line.

## Deliberately out of phase 1

- Running the passes of `Each` in parallel.
- Any real driver.
- A server, a queue, webhooks.
- Sandboxing step code.
- New kinds or executors from packages.
- Windows.
