# 13 · Project structure

## The Skein repository

```text
skein/
├── README.md
├── LICENSE                          # Apache License 2.0
├── CONTRIBUTING.md
├── AGENTS.md                        # how a coding agent works in this repository
├── CLAUDE.md                        # points to AGENTS.md
├── Makefile                         # make check
├── .github/workflows/ci.yml
├── tasks/                           # the build plan for V1: README, STATUS, one file per stage
├── pyproject.toml                   # package metadata, entry points, import-linter contract
├── uv.lock                          # dependencies from public PyPI
├── skein.toml                       # selects the sample steps and fake drivers
├── .gitignore
├── docs/                            # these documents
│
├── src/skein/
│   ├── __init__.py                  # public names: Skein, Start, Given, When, Then, Wait, Watch, start, given, when, then, wait, watch, Result, Retry, File, Driver, capability, Settings, setting, StepLog, Rows, Slice, Chunk, INTERFACE
│   ├── api/                         # the Python API
│   │   ├── __init__.py              # Skein: plan, run, resume, check, describe, step
│   │   ├── results.py               # PlanResult, Run, ConfigReport, Description
│   │   └── controls.py              # rerun, show, last_run, resolve_stop (Skein's methods call them)
│   ├── cli/                         # the command line
│   │   ├── __init__.py              # main: argument parsing, command packages (skein.commands)
│   │   ├── common.py                # helpers of every command
│   │   └── controls.py              # the --pause prompt, stop messages, resume, rerun, show
│   │
│   ├── model/                       # layer 0: data and protocols, no I/O
│   │   ├── __init__.py
│   │   ├── feature.py               # Feature, Scenario, Per, Line, SubLines, Route, Condition, ROOT
│   │   ├── binding.py               # Reference, Literal, Template, Table, Binding
│   │   ├── definitions.py           # StepDef, DriverDef, CapabilityDef
│   │   ├── plan.py                  # Plan, BoundLine (line_hash), Binding, Problem, executes
│   │   ├── controls.py              # Stop: --to and --pause (docs/21)
│   │   ├── result.py                # Result, Outcome, Failure, WaitState, FrameRequest
│   │   ├── job.py                   # StepJob, RunInfo
│   │   ├── context.py               # RunContext
│   │   ├── events.py                # Event names and payloads
│   │   ├── interface.py             # INTERFACE, the interface number
│   │   ├── settings.py              # SettingDef, LogSink
│   │   ├── protocols.py             # Kind, Executor, Runtime
│   │   └── serialize.py             # to_json, from_json
│   │
│   ├── language/                    # layer 1: text to model
│   │   ├── __init__.py
│   │   ├── lexer.py
│   │   ├── parser.py
│   │   ├── keywords.py              # keyword matching; controls, conditions, literals, durations
│   │   ├── references.py            # parse {…} into Reference
│   │   └── errors.py                # SyntaxProblem with file, line, column
│   │
│   ├── env/                         # layer 1
│   │   ├── __init__.py
│   │   ├── config.py                # load skein.toml
│   │   ├── resolve.py               # shell > --env file > [env]
│   │   ├── settings.py              # resolve(defs, address, …): YAML file > environment > default
│   │   └── masking.py               # Masker.mask(text), Masker.mask_json(value)
│   │
│   ├── storage/                     # layer 1
│   │   ├── __init__.py
│   │   ├── store.py                 # the RunStore interface and the directory store
│   │   ├── layout.py                # paths inside a run's folder
│   │   ├── journal.py               # append, replay
│   │   ├── lock.py                  # one engine per run
│   │   ├── snapshots.py             # context/<frame>.json
│   │   ├── prefix.py                # copy the start of a run for rerun --from
│   │   ├── show.py                  # skein show: read a run, Shown
│   │   ├── runlog.py                # JsonlSink, RunLog: the run log
│   │   └── logs.py                  # skein.log, step.log, console prefixing
│   │
│   ├── sdk/                         # layer 2: what authors import
│   │   ├── __init__.py
│   │   ├── step.py                  # the decorators start, given, when, then, wait, watch and their base classes; Retry, File
│   │   ├── result.py                # Result helpers
│   │   ├── driver.py                # Driver, capability, the driver store
│   │   ├── command.py               # Command: the protocol of skein.commands
│   │   ├── patterns.py              # compile a pattern, parameter types
│   │   ├── fakes.py                 # fake(Contract, …): the generic fake builder
│   │   ├── contract.py              # shared step contract hash
│   │   ├── routes.py                # route matching and validation
│   │   ├── settings.py              # Settings, setting, settings_defs (docs/17)
│   │   ├── rules.py                 # validation rules of parameters and outputs (docs/05)
│   │   ├── values.py                # Rows, Slice, Chunk (docs/19)
│   │   └── loading.py               # import the step files of a folder; used by registry and worker
│   │
│   ├── kinds/                       # layer 4
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── attempts.py              # the shared attempt loop and hook jobs
│   │   ├── start.py
│   │   ├── task.py
│   │   ├── scenario.py              # RUN, GO, RETURN, FAIL; an outline's source, its index job and its rejected job
│   │   ├── wait.py
│   │   └── watch.py
│   │
│   ├── executors/                   # layer 4
│   │   ├── __init__.py
│   │   ├── base.py
│   │   ├── local.py                 # subprocess per job
│   │   └── inline.py                # in-process, for tests
│   │
│   ├── worker/                      # layer 3: the second entry point
│   │   ├── __init__.py
│   │   ├── __main__.py              # python -m skein.worker <job-id> --project <dir> --store <url>
│   │   ├── log.py                   # StepLog, step.jsonl
│   │   ├── execute.py               # execute(job, project_root, store, …) -> Result
│   │   ├── values.py                # parameter conversion and output validation; `$row`
│   │   ├── cache.py                 # the result cache of safe steps

│   │   └── context.py               # the ctx object given to a step
│   │
│   ├── registry/                    # layer 5
│   │   ├── __init__.py              # Registry
│   │   ├── discover.py              # project folders and entry points
│   │   ├── sources.py               # [use] steps, precedence
│   │   ├── bindings.py              # [drivers.*]
│   │   ├── interface.py             # SKEIN_INTERFACE of a package: R008
│   │   ├── package.py               # load a package from its folder (lint, docs)
│   │   ├── settings.py              # the settings of the bindings a plan uses; the log service
│   │   └── catalog.py               # the data behind list, describe, catalog
│   │
│   ├── planner/                     # layer 6
│   │   ├── __init__.py
│   │   ├── match.py                 # line to step
│   │   ├── bind.py                  # parameters: literals and references
│   │   ├── graph.py                 # the scenario graph: lines, jumps, calls
│   │   ├── dataflow.py              # is every reference produced on every path
│   │   ├── scopes.py                # scopes, keys and the resolution of references (D001, D006, D011, D012)
│   │   ├── outline.py               # a PER line against its source (S038, S039), slice and chunk parameters, row fields (D013, D014)
│   │   ├── checks.py                # names, loops, handlers, drivers, env, tags, retry, dry run
│   │   ├── validation.py            # strict import scanning and root-aware file checks
│   │   ├── lock.py                  # skein.lock
│   │   ├── stops.py                 # stops (P033, P034) and line hashes
│   │   └── plan.py                  # plan(feature, registry, inputs, env, …) -> (Plan | None, problems)
│   │
│   ├── engine/                      # layer 6
│   │   ├── __init__.py
│   │   ├── controller.py            # the run loop
│   │   ├── frames.py                # the frame stack and its actions
│   │   ├── each.py                  # sources of a PER line: list, rows, bytes, sampled; snapshots
│   │   ├── decide.py                # routes, loop caps, handlers: the only place
│   │   ├── runtime.py               # implements the Runtime protocol
│   │   ├── events.py                # the bus, gates, async watchers
│   │   ├── controls.py              # stops in the run loop (--to, --pause)
│   │   ├── rerun.py                 # rerun --from: the cut and P035
│   │   └── resume.py                # rebuild state from the journal
│   │
│   ├── rows/                        # reads list files: `index`, `read`, `FORMATS`, `format_of`; above sdk/
│   │   ├── __init__.py
│   │   ├── formats.py
│   │   ├── index.py                 # one read: a copy and an offsets file
│   │   └── read.py                  # rows `start` to `stop - 1`, by seeking
│   │
│   ├── builtin/                     # layer 3, beside worker/: the steps the engine runs as jobs
│   │   ├── __init__.py
│   │   └── rows.py                  # IndexRows and WriteRejected; never matched by a feature line
│   │
│   ├── services/                    # layer 3, beside worker/
│   │   ├── __init__.py
│   │   └── log.py                   # LogSettings: services.log
│   │
│   ├── testing/                     # layer 8
│   │   ├── __init__.py
│   │   ├── run.py                   # run_feature, plan_feature
│   │   ├── driver.py                # driver_for_test
│   │   ├── fakes.py                 # re-exports fake from skein.sdk
│   │   ├── contract.py              # contract_suite
│   │   └── plugin.py                # the pytest plugin
│   │
│   ├── lint/                        # layer 9: skein lint (docs/18)
│   │   ├── __init__.py              # lint(folders)
│   │   ├── package.py               # L001-L005
│   │   ├── steps.py                 # L010-L016
│   │   ├── drivers.py               # L020-L027
│   │   └── worker.py                # the process that imports the package
│   │
│   └── wiki/                        # layer 9: skein docs (docs/18)
│       ├── __init__.py              # build_pages, write_pages, check_pages
│       ├── pages.py                 # driver pages, step pages
│       └── worker.py                # the process that imports the package
│
├── examples/
│   ├── quickstart/                  # standalone project for the quickstart
│   │   ├── skein.toml
│   │   ├── features/hello.feature
│   │   └── steps/hello.py
│   └── skein_sample/                # an installable sample package, used by docs and tests
│       ├── README.md
│       ├── pyproject.toml
│       ├── skein_sample/
│       │   ├── __init__.py
│       │   ├── drivers.py           # contracts: GitLab, Model, Chat
│       │   └── steps/               # one file per step
│       ├── features/                # route-new-mr.feature, readiness.feature, fix-loop.feature, wait-demo.feature, failure-demo.feature
│       ├── fixtures/                # gitlab.yaml, model.yaml, chat.yaml
│       ├── checks.yaml
│       └── skein.toml
│
└── tests/
    ├── __init__.py
    ├── conftest.py                  # sample project setup and recorded retry sleeps
    ├── test_docs_examples.py        # feature examples and docs/11 TOML
    ├── test_matrix_complete.py      # one test_row_NN function for each matrix row
    ├── unit/                        # mirrors src/skein: tests/unit/<module>/
    ├── features/                    # the test matrix, inline executor
    ├── smoke/                       # the real CLI, local executor
    └── contract/                    # contract_suite for the sample drivers
```

Every Python package has `__init__.py`, including the sample's `steps/` and the test packages. Generated run folders and tool caches are not shown.

### Entry points in `pyproject.toml`

```toml
[project.scripts]
skein = "skein.cli:main"

[project.entry-points."skein.kinds"]
start = "skein.kinds.start:StartKind"
task = "skein.kinds.task:TaskKind"
scenario = "skein.kinds.scenario:ScenarioKind"
wait = "skein.kinds.wait:WaitKind"
watch = "skein.kinds.watch:WatchKind"

[project.entry-points."skein.executors"]
local = "skein.executors.local:LocalExecutor"
inline = "skein.executors.inline:InlineExecutor"

[project.entry-points.pytest11]
skein = "skein.testing.plugin"
```

A step package registers its modules under `skein.steps`; a driver package registers its contracts under `skein.drivers`. A command package (such as `skein-tools`) registers commands under `skein.commands`; the entry point's name is the command's name and its object follows `skein.sdk.Command` ([21](21-run-controls.md#command-packages-skeincommands)):

```toml
[project.entry-points."skein.commands"]
init = "skein_tools.init:command"
```

## A project that uses Skein

This is a suggested project layout, not another package in this repository.

```text
pet-shop/
├── skein.toml
├── skein.lock                       # written by `skein plan --lock`
├── .env                             # local only, not committed
├── config/                          # settings: drivers/<binding>.yaml, services/log.yaml (docs/17)
├── features/
│   └── route-new-mr.feature
├── steps/                           # optional: the project's own steps, one file each
│   └── classify.py
├── drivers/                         # optional: the project's own driver subclasses
│   └── model.py
├── fixtures/                        # optional: fake scripts for tests and dry demos
├── logs/                            # run logs: <feature>/<run-id>.jsonl, written by Skein (docs/17)
└── .runs/                           # written by Skein, not committed
    └── .steps/                      # one-line features written by `skein step`
```

## A step or driver package

These are suggested layouts for external packages. V1 ships only the sample package and no real driver implementations.

```text
skein-steps-review/
├── pyproject.toml                   # entry point group skein.steps
└── skein_steps_review/
    ├── classify.py                  # one step per file: a decorated function, or a class
    ├── judge.py
    └── comment.py

skein-drivers-gitlab/
├── pyproject.toml                   # entry point group skein.drivers
└── skein_drivers_gitlab/
    ├── contract.py                  # class GitLab(Driver): capabilities only
    ├── http.py                      # class GitLabHTTP(GitLab)
    └── fixtures/                    # sample fake scripts
```

Adding a step means adding one file. Connecting to a new system means adding one contract and one implementation.
