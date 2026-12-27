# 13 · Project structure

## The Skein repository

```text
skein/
├── README.md
├── LICENSE                          # Apache License 2.0
├── CONTRIBUTING.md
├── Makefile                         # make check
├── .github/workflows/ci.yml
├── pyproject.toml                   # package metadata, entry points, import-linter contract
├── uv.lock                          # dependencies from public PyPI
├── skein.toml                       # selects the sample steps and fake drivers
├── .gitignore
├── docs/                            # these documents
│
├── src/skein/
│   ├── __init__.py                  # public names: Skein, ModelRefusal, Start, Given, When, Then, Wait, Watch, start, given, when, then, wait, watch, Result, Retry, File, Driver, capability, Settings, setting, StepLog, Rows, Slice, Chunk, INTERFACE
│   ├── api/                         # the Python API
│   │   ├── __init__.py              # the public names; no logic
│   │   ├── skein.py                 # the class Skein: the parts below together, and the run store
│   │   ├── project.py               # Project: configuration, registry, environment, settings
│   │   ├── stores.py                # the run store of a project: its address and the files of a run
│   │   ├── placing.py               # settings, secrets and store of the lines where they run
│   │   ├── earlier.py               # run:// inputs: what an earlier run returned
│   │   ├── naming.py                # .skein; runs recorded under an old name or folder
│   │   ├── notes.py                 # what the run summary says besides the totals
│   │   ├── configuring.py           # Configuring(Project): skein config
│   │   ├── last.py                  # {last.started}: the last run of a flow that passed
│   │   ├── tracing.py               # starts the exporter of a run's spans
│   │   ├── triggers.py              # Skein.triggers: the files of the installed trigger writers
│   │   ├── flow_secrets.py          # the names of the secrets of a flow, for a trigger writer
│   │   ├── planning.py              # Planning(Configuring): plan, check, catalog, describe, lock
│   │   ├── starting.py              # what a run needs before its first line: names of secrets, hashes of inputs
│   │   ├── running.py               # Running(Planning): run, step
│   │   ├── resuming.py              # Resuming(Running): resume
│   │   ├── probing.py              # skein config --probe: try the ways a driver can be used (docs/17)
│   │   ├── cache.py                 # the result cache of the run store
│   │   ├── once.py                  # the records of ONCE: list and forget
│   │   ├── results.py               # PlanResult, Run, ConfigReport, Description
│   │   ├── stopping.py              # resolve_stop and the lines a stopped run can still execute
│   │   └── controls.py              # rerun, show, last_run (Skein's methods call them)
│   ├── cli/                         # the command line
│   │   ├── __init__.py              # main: finds the command; run; command packages (skein.commands)
│   │   ├── arguments.py             # the arguments and options of every command
│   │   ├── listing.py               # runs, once, plan, list, config, lint, docs
│   │   ├── views.py                 # what a person sees of the commands that show something
│   │   ├── config_view.py           # what a person sees of `skein config`
│   │   ├── results.py               # run --json, runs summary
│   │   ├── reasons.py               # why an error stops a command, and what to do now
│   │   ├── migrate.py               # migrate: a project of an older skein to the forms of today
│   │   ├── migrate_sublines.py      # migrate with, migrate requires
│   │   ├── check.py                 # check --json, plan --json, scope
│   │   ├── ci.py                    # run --ci-sections: a console that folds each line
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
│   │   ├── spans.py                 # Span: what a tracer gets
│   │   ├── protocols.py             # Kind, Executor, Runtime
│   │   ├── stores.py                # RemoteStore, RemoteRoot, StoreError
│   │   ├── serialize.py             # to_json, from_json
│   │   └── work.py                  # what a line asks the engine for: a job, a delay, a next check
│   │
│   ├── language/                    # layer 1: text to model
│   │   ├── __init__.py
│   │   ├── lexer.py
│   │   ├── parser.py
│   │   ├── keywords.py              # keyword matching; controls, conditions, literals, durations
│   │   ├── marks.py                 # the marks of ONCE, REQUIRES, NEEDS and SERVE
│   │   ├── references.py            # parse {…} into Reference
│   │   └── errors.py                # SyntaxProblem with file, line, column
│   │
│   ├── env/                         # layer 1
│   │   ├── __init__.py
│   │   ├── config.py                # load skein.toml
│   │   ├── places.py                # the tables [executors] and [store] of skein.toml
│   │   ├── services.py              # the tables [services.<name>] of skein.toml
│   │   ├── tracing.py               # the table [tracing] of skein.toml
│   │   ├── resolve.py               # shell > --env file > [env]
│   │   ├── settings.py              # resolve(defs, address, …): YAML file > environment > default
│   │   └── masking.py               # Masker.mask(text), Masker.mask_json(value)
│   │
│   ├── look/                        # layer ½: the look of what a command writes
│   │   ├── __init__.py              # what command packages use
│   │   ├── screen.py                # terminal, colour, width; the only escape codes
│   │   ├── table.py                 # lined-up columns, the ellipsis
│   │   ├── failures.py              # a failure in three lines
│   │   ├── say.py                   # one sentence with its state
│   │   ├── parser.py                # the argument parser, with --color
│   │   ├── run.py                   # the view of a run for a person
│   │   └── codes.py                 # why, and what to do, for each problem code
│   │
│   ├── storage/                     # layer 1
│   │   ├── __init__.py
│   │   ├── store.py                 # the RunStore interface and the directory store
│   │   ├── mirror.py                # a run store with a local folder and a remote side
│   │   ├── paths.py                 # file values: the project, run and abs roots
│   │   ├── project_archive.py       # the project as one archive in the store
│   │   ├── services.py              # services/<name>/service.json: how each service is
│   │   ├── fingerprints.py          # the remembered hashes of input files
│   │   ├── ignore.py                # which files .gitignore leaves out
│   │   ├── layout.py                # paths inside a run's folder
│   │   ├── journal.py               # append, replay
│   │   ├── segments.py              # the journal on the remote side, in segments
│   │   ├── once.py                  # the records of ONCE: once/<hash>.json
│   │   ├── once_remote.py           # the records of ONCE in a remote store
│   │   ├── lock.py                  # lock files: one engine per run, slots
│   │   ├── engine_lock.py           # one engine per run in a remote store: engine.lock
│   │   ├── snapshots.py             # context/<frame>.json
│   │   ├── prefix.py                # copy the start of a run for rerun --from
│   │   ├── usage.py                 # Usage: the driver calls of a line or a run
│   │   ├── branches.py              # when each branch of a run ran, from the journal
│   │   ├── spans.py                 # the spans of a run, from its journal and calls.jsonl
│   │   ├── settled.py               # the failures that an OTHERWISE settled
│   │   ├── show.py                  # skein show: read a run, Shown
│   │   ├── export.py                # skein export: copy a run into a folder or an archive
│   │   ├── runlog.py                # JsonlSink, RunLog: the run log
│   │   └── logs.py                  # skein.log, step.log, console prefixing
│   │
│   ├── sdk/                         # layer 2: what authors import
│   │   ├── __init__.py
│   │   ├── step.py                  # the decorators start, given, when, then, wait, watch and their base classes; Retry, File
│   │   ├── result.py                # Result helpers
│   │   ├── calls.py                 # OpenCall: a driver call while it runs
│   │   ├── driver.py                # Driver, capability, the driver store
│   │   ├── retry.py                # retries of a driver call (docs/08)
│   │   ├── schema_check.py         # a JSON value against a part of JSON Schema: the answers of fakes
│   │   ├── command.py               # Command: the protocol of skein.commands
│   │   ├── patterns.py              # compile a pattern, parameter types
│   │   ├── fakes.py                 # fake(Contract, …): the generic fake builder
│   │   ├── contract.py              # shared step contract hash
│   │   ├── routes.py                # route matching and validation
│   │   ├── settings.py              # Settings, setting, settings_defs (docs/17)
│   │   ├── services.py              # Service: something that runs beside a run
│   │   ├── sources.py               # Source: the plugin of a URI scheme (skein.sources)
│   │   ├── stores.py                # the plugin of a store scheme (skein.stores)
│   │   ├── tracers.py               # Tracer, Span, load_tracer (skein.tracers)
│   │   ├── triggers.py              # Trigger, StartLine, ProjectInfo, cron_of (skein.triggers)
│   │   ├── rules.py                 # validation rules of parameters and outputs (docs/05)
│   │   ├── values.py                # Rows, Slice, Chunk (docs/19)
│   │   ├── loading.py               # import the step files of a folder (the planner) or one step file (a worker)
│   │   └── compiling.py             # the code of a project is compiled from its source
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
│   │   ├── __main__.py              # python -m skein.worker <job-id> --project <dir> --store <url> --job <path>
│   │   ├── calls.py                 # CallRecord, CallLog: calls.jsonl
│   │   ├── capture.py               # the request and the answer of a call, kept for a tracer
│   │   ├── slots.py                 # max_concurrent: at most so many calls of a binding at a time
│   │   ├── log.py                   # StepLog, step.jsonl
│   │   ├── execute.py               # execute(job, project_root, store, …) -> Result
│   │   ├── values.py                # parameter conversion and output validation; `$row`
│   │   ├── cache.py                 # the result cache of safe steps
│   │   ├── once.py                  # ONCE: the job of a line, or of a call, and its record
│   │   ├── serve.py                 # the job of a service
│   │   ├── remote.py                # the worker without a shared folder: fetch, run, push
│   │   ├── snapshot.py              # the job that makes the project archive; the check of uv.lock
│   │   ├── identity.py              # what code a step runs, for the cache key

│   │   └── context.py               # the ctx object given to a step
│   │
│   ├── registry/                    # layer 5
│   │   ├── __init__.py              # Registry
│   │   ├── discover.py              # project folders and entry points
│   │   ├── sources.py               # [use] steps, precedence
│   │   ├── bindings.py              # [drivers.*]
│   │   ├── interface.py             # SKEIN_INTERFACE of a package: R008
│   │   ├── package.py               # load a package from its folder (lint, docs)
│   │   ├── project.py               # config/schema.py: the typed settings of a project
│   │   ├── remote.py                # the URIs of one run: source plugins, fingerprints (docs/19)
│   │   ├── stores.py                # the run store of the project: its plugin and settings (docs/18)
│   │   ├── schemas.py               # the schemas steps declare: P039, R010
│   │   ├── secrets.py               # which lines read a secret project setting: C008
│   │   ├── services.py              # the classes of the services and their settings
│   │   ├── variables.py             # the variables that the settings of a binding or a service name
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
│   │   ├── serve.py                 # the services of a flow: SERVE, their contracts and places
│   │   ├── secrets.py               # which secrets the executors do not have (P048, P049)
│   │   ├── outline.py               # a PER line against its source (S038, S039), slice and chunk parameters, row fields (D013, D014)
│   │   ├── otherwise.py             # the checks of `OTHERWISE`
│   │   ├── parallel.py              # P041 to P044: `IN PARALLEL` and `AFTER`
│   │   ├── checks.py                # names, loops, handlers, drivers, env, tags, retry, dry run
│   │   ├── inputs.py                # the paths a flow reads: P037
│   │   ├── validation.py            # strict import scanning and root-aware file checks
│   │   ├── lock.py                  # skein.lock
│   │   ├── scope.py                 # the names at one position, for editors (docs/11)
│   │   ├── reach.py                # the lines a run can execute: settings are resolved for these only (docs/17)
│   │   ├── stops.py                 # stops (P033, P034) and line hashes
│   │   └── plan.py                  # plan(flow, registry, inputs, env, …) -> (Plan | None, problems)
│   │
│   ├── engine/                      # layer 6
│   │   ├── __init__.py
│   │   ├── controller.py            # the run loop
│   │   ├── branches.py              # the branches of a run, and the pool of running jobs
│   │   ├── frames.py                # the frame stack and its actions
│   │   ├── inputs.py                # inputs.json: whether an input changed during the run
│   │   ├── snapshot.py              # the project archive of a run, made before its first line
│   │   ├── each.py                  # sources of a PER line: list, rows, bytes, sampled; snapshots
│   │   ├── forks.py                 # the runs of parallel scenarios, and `AFTER`
│   │   ├── passes.py                # the passes of an outline that run at the same time
│   │   ├── decide.py                # routes, loop caps, handlers: the only place
│   │   ├── otherwise.py             # the step under `OTHERWISE`, when its line has failed
│   │   ├── runtime.py               # implements the Runtime protocol
│   │   ├── events.py                # the bus, gates, async watchers
│   │   ├── services.py              # the services of a run: start, look after, stop
│   │   ├── exporter.py              # the process that sends the spans: its start and its end
│   │   ├── controls.py              # stops in the run loop (--to, --pause)
│   │   ├── progress.py              # tells the console which line starts, waits and ends
│   │   ├── rerun.py                 # rerun --from: the cut and P035
│   │   └── resume.py                # rebuild state from the journal
│   │
│   ├── rows/                        # reads list files: `index`, `read`, `csv_records`, `FORMATS`, `format_of`; above sdk/
│   │   ├── __init__.py
│   │   ├── formats.py
│   │   ├── index.py                 # one read: a copy and an offsets file
│   │   ├── records.py               # csv_records: CSV and TSV, one dict per record
│   │   └── read.py                  # rows `start` to `stop - 1`, by seeking
│   │
│   ├── builtin/                     # layer 3, beside worker/: the steps of the core, run as jobs
│   │   ├── __init__.py
│   │   ├── pick.py                  # WHEN pick {value}
│   │   ├── otherwise.py             # OTHERWISE the line is skipped, … is done again
│   │   ├── start.py                 # START every …
│   │   ├── crontab.py               # the trigger writer crontab
│   │   ├── file_tracer.py           # the tracer file: spans.jsonl
│   │   ├── project.py               # ArchiveProject; never matched by a flow line
│   │   └── rows.py                  # IndexRows, WriteRejected and RecordOnce; never matched by a flow line
│   │
│   ├── services/                    # layer 3, beside worker/
│   │   ├── __init__.py
│   │   ├── log.py                   # LogSettings: services.log
│   │   └── tracing.py               # the tracer and its settings: services.tracing
│   │
│   ├── tracing.py                   # python -m skein.tracing: follows a run and sends its spans
│   │
│   ├── testing/                     # layer 8
│   │   ├── __init__.py
│   │   ├── run.py                   # run_flow, plan_flow
│   │   ├── step.py                  # run_step
│   │   ├── driver.py                # driver_for_test
│   │   ├── fakes.py                 # re-exports fake from skein.sdk
│   │   ├── contract.py              # contract_suite
│   │   ├── stores.py                # memory://: a run store in the memory of the process
│   │   ├── remote_executor.py       # remote-test: jobs that share only the store with the engine
│   │   ├── store_suite.py           # store_contract
│   │   ├── executor_suite.py        # executor_contract
│   │   ├── jobs.py                  # the steps of its small jobs
│   │   ├── service_suite.py         # service_contract
│   │   ├── tracer_suite.py          # tracer_contract
│   │   ├── trigger_suite.py         # trigger_contract
│   │   ├── services.py              # EchoService, a service for tests
│   │   ├── switches.py              # SKEIN_TEST_STORE: a whole suite with another store
│   │   └── plugin.py                # the pytest plugin
│   │
│   ├── lint/                        # layer 9: skein lint (docs/18)
│   │   ├── __init__.py              # lint(folders)
│   │   ├── package.py               # L001-L005
│   │   ├── steps.py                 # L010-L016
│   │   ├── drivers.py               # L020-L028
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
│   │   ├── flows/hello.skein
│   │   └── steps/hello.py
│   ├── tickets/                     # a help desk on stand-in drivers: WITH, NEEDS, REQUIRES, ONCE
│   │   ├── skein.toml
│   │   ├── desk.py                  # the drivers Model and Post
│   │   ├── data/                    # tickets.csv, customers.csv, help.md
│   │   ├── flows/                   # answer-tickets.skein, welcome.skein
│   │   └── steps/desk_steps.py
│   ├── remote_store/                # a run in a store, with a worker elsewhere
│   │   ├── skein.toml
│   │   ├── data/poem.txt
│   │   ├── flows/count-words.skein
│   │   └── steps/words.py
│   ├── service/                     # a model server beside the run: SERVE, [tracing]
│   │   ├── skein.toml
│   │   ├── trend.py                 # the service, its contract and its driver
│   │   ├── data/                    # north.txt, south.txt
│   │   ├── flows/predict-sales.skein
│   │   └── steps/trend_steps.py
│   ├── schedule/                    # a daily flow: START every day, {last.started}, crontab
│   │   ├── skein.toml
│   │   ├── data/orders.csv
│   │   ├── flows/new-orders.skein
│   │   └── steps/orders.py
│   └── skein_sample/                # an installable sample package, used by docs and tests
│       ├── README.md
│       ├── pyproject.toml
│       ├── skein_sample/
│       │   ├── __init__.py
│       │   ├── drivers.py           # contracts: GitLab, Model, Chat
│       │   └── steps/               # one file per step
│       ├── flows/                # route-new-mr.skein, readiness.skein, fix-loop.skein, wait-demo.skein, failure-demo.skein
│       ├── fixtures/                # gitlab.yaml, model.yaml, chat.yaml
│       ├── checks.yaml
│       └── skein.toml
│
└── tests/
    ├── __init__.py
    ├── conftest.py                  # sample project setup and recorded retry sleeps
    ├── test_docs_examples.py        # flow examples and docs/11 TOML
    ├── test_matrix_complete.py      # one test_row_NN function for each matrix row
    ├── unit/                        # mirrors src/skein: tests/unit/<module>/
    ├── flows/                    # the test matrix, inline executor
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

[project.entry-points."skein.stores"]
memory = "skein.testing.stores:MemoryStore"

[project.entry-points."skein.triggers"]
crontab = "skein.builtin.crontab:Crontab"

[project.entry-points."skein.tracers"]
file = "skein.builtin.file_tracer:FileTracer"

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
├── flows/
│   └── route-new-mr.skein
├── steps/                           # optional: the project's own steps, one file each
│   └── _shared.py                   # code that step files share: a name that starts with `_`
│   └── classify.py
├── drivers/                         # optional: the project's own driver subclasses
│   └── model.py
├── fixtures/                        # optional: fake scripts for tests and dry demos
├── logs/                            # run logs: <flow>/<run-id>.jsonl, written by Skein (docs/17)
└── .runs/                           # written by Skein, not committed
    └── .steps/                      # one-line flows written by `skein step`
```

## A step or driver package

These are suggested layouts for external packages. The core ships only the sample package and no real driver implementations.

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
