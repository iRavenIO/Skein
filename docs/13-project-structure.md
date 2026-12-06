# 13 · Project structure

## The Skein repository

```text
skein/
├── README.md
├── LICENSE                          # Apache License 2.0
├── NOTICE
├── CONTRIBUTING.md
├── AGENTS.md                        # how a coding agent works in this repository
├── CLAUDE.md                        # points to AGENTS.md
├── Makefile                         # make check
├── .github/workflows/ci.yml
├── tasks/                           # the build plan for V1: README, STATUS, one file per stage
├── pyproject.toml                   # package metadata, entry points, import-linter contract
├── docs/                            # these documents
│
├── src/skein/
│   ├── __init__.py                  # public names: Skein, When, Then, Wait, Watch, when, then, wait, watch, Result, Retry, File, Driver, capability
│   ├── api.py                       # class Skein
│   ├── cli.py                       # argument parsing only
│   │
│   ├── model/                       # layer 0: data and protocols, no I/O
│   │   ├── feature.py               # Feature, Scenario, Line, SubLine, Route
│   │   ├── definitions.py           # StepDef, DriverDef, CapabilityDef
│   │   ├── plan.py                  # Plan, BoundLine, Binding, Problem
│   │   ├── result.py                # Result, Outcome, Failure
│   │   ├── job.py                   # StepJob
│   │   ├── context.py               # RunContext
│   │   ├── events.py                # Event names and payloads
│   │   └── protocols.py             # Kind, Executor, Runtime
│   │
│   ├── language/                    # layer 1: text to model
│   │   ├── lexer.py
│   │   ├── parser.py
│   │   ├── keywords.py              # applies the keyword table it is given; And and But
│   │   ├── references.py            # parse {…} into Binding
│   │   └── errors.py                # SyntaxProblem with file, line, column
│   │
│   ├── env/                         # layer 1
│   │   ├── config.py                # load skein.toml
│   │   ├── resolve.py               # shell > --env file > [env]
│   │   └── masking.py               # the secret set, mask(text)
│   │
│   ├── storage/                     # layer 1
│   │   ├── store.py                 # the RunStore interface and the directory store
│   │   ├── layout.py                # paths inside a run's folder
│   │   ├── journal.py               # append, replay
│   │   ├── lock.py                  # one engine per run
│   │   ├── snapshots.py             # context/<frame>.json
│   │   └── logs.py                  # skein.log, step.log, console prefixing
│   │
│   ├── sdk/                         # layer 2: what authors import
│   │   ├── step.py                  # the decorators when, then, wait, watch and their base classes; Retry, File
│   │   ├── result.py                # Result helpers
│   │   ├── driver.py                # Driver, capability, the driver store
│   │   ├── patterns.py              # compile a pattern, parameter types
│   │   ├── fakes.py                 # fake(Contract, …): the generic fake builder
│   │   └── loading.py               # import the step files of a folder; used by registry and worker
│   │
│   ├── kinds/                       # layer 4
│   │   ├── base.py
│   │   ├── attempts.py              # the shared attempt loop and hook jobs
│   │   ├── start.py
│   │   ├── task.py
│   │   ├── scenario.py              # Go to, Run, Each, Return, Fail with
│   │   ├── wait.py
│   │   └── watch.py
│   │
│   ├── executors/                   # layer 4
│   │   ├── base.py
│   │   ├── local.py                 # subprocess per job
│   │   └── inline.py                # in-process, for tests
│   │
│   ├── worker/                      # layer 3: the second entry point
│   │   ├── __main__.py              # python -m skein.worker job.json
│   │   ├── execute.py               # execute(job) -> Result
│   │   └── context.py               # the ctx object given to a step
│   │
│   ├── registry/                    # layer 5
│   │   ├── discover.py              # project folders and entry points
│   │   ├── sources.py               # [use] steps, precedence
│   │   ├── bindings.py              # [drivers.*]
│   │   └── catalog.py               # the data behind list, describe, catalog
│   │
│   ├── planner/                     # layer 6
│   │   ├── match.py                 # line to step
│   │   ├── bind.py                  # parameters: literals and references
│   │   ├── graph.py                 # the scenario graph: lines, jumps, calls
│   │   ├── dataflow.py              # is every reference produced on every path
│   │   ├── checks.py                # names, loops, handlers, drivers, env, tags, retry, dry run
│   │   ├── lock.py                  # skein.lock
│   │   └── plan.py                  # plan(feature, registry, inputs, env) -> Plan
│   │
│   ├── engine/                      # layer 6
│   │   ├── controller.py            # the run loop
│   │   ├── frames.py                # the frame stack and its actions
│   │   ├── decide.py                # routes, loop caps, handlers: the only place
│   │   ├── runtime.py               # implements the Runtime protocol
│   │   ├── events.py                # the bus, gates, async watchers
│   │   └── resume.py                # rebuild state from the journal
│   │
│   └── testing/                     # layer 8
│       ├── run.py                   # run_feature, plan_feature
│       ├── fakes.py                 # re-exports fake from skein.sdk
│       ├── contract.py              # contract_suite
│       └── plugin.py                # the pytest plugin
│
├── examples/
│   └── skein_sample/                # an installable sample package, used by docs and tests
│       ├── pyproject.toml
│       ├── skein_sample/
│       │   ├── drivers.py           # contracts: GitLab, Model, Chat
│       │   └── steps/               # one file per step
│       ├── features/                # route-new-mr, readiness, fix-loop, wait-demo, failure-demo
│       ├── fixtures/                # mr42.yaml and other fake scripts
│       └── skein.toml
│
└── tests/
    ├── unit/                        # mirrors src/skein: tests/unit/<module>/
    ├── features/                    # the test matrix, inline executor
    ├── smoke/                       # the real CLI, local executor
    └── contract/                    # contract_suite for the sample drivers
```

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

A step package registers its modules under `skein.steps`; a driver package registers its contracts under `skein.drivers`.

## A project that uses Skein

```text
pet-shop/
├── skein.toml
├── skein.lock                       # written by `skein plan --lock`
├── .env                             # local only, not committed
├── features/
│   └── route-new-mr.feature
├── steps/                           # optional: the project's own steps, one file each
│   └── classify.py
├── drivers/                         # optional: the project's own driver subclasses
│   └── model.py
├── fixtures/                        # optional: fake scripts for tests and dry demos
└── .runs/                           # written by Skein, not committed
```

## A step or driver package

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
